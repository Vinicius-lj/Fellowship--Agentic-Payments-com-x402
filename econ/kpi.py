"""Comparativo de KPI: estratégia de partida vs agente, nos mesmos N casos simulados.

KPI da trilha: **custo médio do frete por envio que atende ao prazo solicitado**
    = soma do frete pago (R$) / envios esperados no prazo.

Um envio conta como "no prazo" com a probabilidade do histórico de pontualidade da
transportadora na rota (``pct_no_prazo``), e só se a entrega cotada já cabe no prazo; entrega
cotada depois do prazo conta zero. Os casos e os dados de frete são FICTÍCIOS e determinísticos
(``seller.dados``). O gasto com consultas (USDC de teste) é informado à parte.

O agente aqui é ``buyer.estrategia.decidir``, o mesmo código que o worker roda na AWS, ligado
a uma fonte simulada que responde como o seller e cobra do mesmo ledger (``LedgerMemoria``),
então o teto bloqueia igual. Nada é assinado nem pago: é uma simulação.
"""

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Final, Literal

from buyer.estrategia import decidir
from buyer.orcamento import LedgerMemoria, SaldoInsuficienteError, nova_reserva_id
from buyer.pedido import FUSO_BRT, Pedido
from buyer.sessao import ResultadoConsulta
from econ.viabilidade import numero_br
from logistica_core.catalogo import oferta
from logistica_core.x402_rede import atomico_para_usdc, usdc_para_atomico
from seller import dados
from seller.app import catalogo
from seller.config import ConfigSeller
from seller.modelos import CotacaoEconomicaOut, CotacaoExpressaOut, JanelaColeta, PontualidadeOut

PAY_TO_SIMULADO: Final = "0x" + "2" * 40
COLETA: Final = date(2026, 12, 14)
"""Segunda-feira: os prazos dos casos são contados a partir da coleta."""
PESO_KG: Final = Decimal(10)
VOLUME_M3: Final = Decimal("0.05")
TETO_PADRAO: Final = Decimal("0.05")

# (dias após a coleta, hora-limite): de "amanhã 18h" (só expressa) a "próxima segunda" (folgado).
PRAZOS: Final[tuple[tuple[int, time], ...]] = (
    (1, time(18, 0)),
    (2, time(12, 0)),
    (3, time(18, 0)),
    (4, time(12, 0)),
    (7, time(18, 0)),
)
TOLERANCIAS_BRL: Final[tuple[Decimal, ...]] = (Decimal(0), Decimal(10))

Rede = Literal["rede-economica", "rede-expressa"]


def casos() -> list[Pedido]:
    """Todas as rotas do catálogo x 5 prazos x 2 tolerâncias (70 pedidos)."""
    saida: list[Pedido] = []
    for r in dados.ROTAS.values():
        for dias, hora in PRAZOS:
            limite = datetime.combine(COLETA + timedelta(days=dias), hora, tzinfo=FUSO_BRT)
            for tol in TOLERANCIAS_BRL:
                saida.append(Pedido(r.origem, r.destino, PESO_KG, VOLUME_M3, limite, COLETA, tol))
    return saida


# ---------------------------------------------------------------- fonte simulada (seller)


def _dados_oferta(id_oferta: str, parametros: Mapping[str, Any]) -> Any:
    """Mesma resposta JSON das rotas pagas do seller (mesmos modelos Pydantic)."""
    if id_oferta == "historico-pontualidade":
        pt = dados.pontualidade(str(parametros["transportadora"]), str(parametros["rota"]))
        return PontualidadeOut(**_campos(pt)).model_dump(mode="json")
    peso = Decimal(str(parametros["peso_kg"]))
    volume = Decimal(str(parametros["volume_m3"]))
    origem, destino = str(parametros["origem"]), str(parametros["destino"])
    if id_oferta == "rede-economica":
        return [
            CotacaoEconomicaOut(**_campos(c)).model_dump(mode="json")
            for c in dados.cotar_economica(origem, destino, peso, volume)
        ]
    coleta = date.fromisoformat(str(parametros.get("data_coleta", COLETA.isoformat())))
    return [
        CotacaoExpressaOut(
            transportadora=c.transportadora,
            rota=c.rota,
            preco_brl=c.preco_brl,
            janela_coleta=JanelaColeta(inicio=c.janela_coleta_inicio, fim=c.janela_coleta_fim),
            entrega_prevista=c.entrega_prevista,
        ).model_dump(mode="json")
        for c in dados.cotar_expressa(origem, destino, peso, volume, coleta)
    ]


def _campos(obj: Any) -> dict[str, Any]:
    return {k: getattr(obj, k) for k in obj.__slots__}


@dataclass
class FonteSimulada:
    """Implementa ``FonteDeInformacao``: catálogo grátis e compra cobrada do ledger."""

    tarefa_id: str
    ledger: LedgerMemoria
    compras: list[str] = field(default_factory=list)
    bloqueios: int = 0

    async def ler_catalogo(self) -> dict[str, Any]:
        return catalogo(ConfigSeller(pay_to=PAY_TO_SIMULADO))

    async def comprar_informacao(
        self, id_oferta: str, parametros: Mapping[str, Any]
    ) -> ResultadoConsulta:
        o = oferta(id_oferta)
        reserva = nova_reserva_id()
        try:
            self.ledger.reservar(self.tarefa_id, reserva, o.id, o.preco_atomico)
        except SaldoInsuficienteError:
            self.bloqueios += 1
            self.ledger.registrar_bloqueio(self.tarefa_id, o.id, "teto insuficiente (simulado)")
            return ResultadoConsulta("bloqueado", o.id, motivo="teto insuficiente")
        try:
            resposta = _dados_oferta(o.id, parametros)
        except dados.ForaDaCoberturaError as e:
            self.ledger.liberar(self.tarefa_id, reserva)  # seller responde 404 e não liquida
            return ResultadoConsulta("erro", o.id, motivo=str(e))
        self.ledger.confirmar(self.tarefa_id, reserva, "simulada")
        self.compras.append(o.id)
        return ResultadoConsulta("ok", o.id, dados=resposta, valor_usdc=str(o.preco_usdc))


# ---------------------------------------------------------------- avaliação de uma escolha


@dataclass(frozen=True, slots=True)
class Envio:
    transportadora: str
    rede: Rede
    preco_brl: Decimal
    entrega: datetime
    pct_no_prazo: Decimal

    def no_prazo_esperado(self, pedido: Pedido) -> Decimal:
        if self.entrega > pedido.prazo_limite:
            return Decimal(0)
        return self.pct_no_prazo / 100


def cotacoes_reais(pedido: Pedido) -> list[Envio]:
    """Todas as cotações verdadeiras do pedido (as duas redes), para avaliar qualquer escolha."""
    envios: list[Envio] = []
    for ce in dados.cotar_economica(
        pedido.origem, pedido.destino, pedido.peso_kg, pedido.volume_m3
    ):
        envios.append(
            Envio(
                ce.transportadora,
                "rede-economica",
                ce.preco_brl,
                pedido.entrega_economica(ce.prazo_dias),
                dados.pontualidade(ce.transportadora, ce.rota).pct_no_prazo,
            )
        )
    try:
        expressas = dados.cotar_expressa(
            pedido.origem, pedido.destino, pedido.peso_kg, pedido.volume_m3, pedido.data_coleta
        )
    except dados.ForaDaCoberturaError:
        expressas = []
    for cx in expressas:
        envios.append(
            Envio(
                cx.transportadora,
                "rede-expressa",
                cx.preco_brl,
                cx.entrega_prevista,
                dados.pontualidade(cx.transportadora, cx.rota).pct_no_prazo,
            )
        )
    return envios


def atendivel(pedido: Pedido) -> bool:
    """Existe alguma cotação que cabe no prazo? Casos impossíveis saem do KPI."""
    return any(e.entrega <= pedido.prazo_limite for e in cotacoes_reais(pedido))


@dataclass(frozen=True, slots=True)
class Resultado:
    pedido: Pedido
    envio: Envio | None
    gasto_usdc: Decimal
    bloqueios: int = 0
    dado_decisivo: str | None = None

    @property
    def frete_brl(self) -> Decimal:
        return Decimal(0) if self.envio is None else self.envio.preco_brl

    @property
    def no_prazo(self) -> Decimal:
        return Decimal(0) if self.envio is None else self.envio.no_prazo_esperado(self.pedido)


def _envio(pedido: Pedido, transportadora: str, rede: str) -> Envio:
    for e in cotacoes_reais(pedido):
        if e.transportadora == transportadora and e.rede == rede:
            return e
    raise LookupError(f"{transportadora} ({rede}) não cota {pedido.rota}")  # pragma: no cover


# ---------------------------------------------------------------- estratégias


def partida_menor_preco_economica(pedido: Pedido) -> Resultado:
    """Como é feito hoje: cota só na Rede Econômica (0,01) e fecha a mais barata."""
    econ = [e for e in cotacoes_reais(pedido) if e.rede == "rede-economica"]
    escolha = min(econ, key=lambda e: e.preco_brl)
    return Resultado(pedido, escolha, oferta("rede-economica").preco_usdc)


def partida_expressa_mais_rapida(pedido: Pedido) -> Resultado:
    """Alternativa "na dúvida, expressa": cota a Rede Expressa (0,03) e fecha a entrega mais cedo.

    Rotas sem expressa caem para a econômica mais barata (com a consulta paga dela também).
    """
    expr = [e for e in cotacoes_reais(pedido) if e.rede == "rede-expressa"]
    if not expr:
        r = partida_menor_preco_economica(pedido)
        return Resultado(pedido, r.envio, r.gasto_usdc + oferta("rede-expressa").preco_usdc)
    escolha = min(expr, key=lambda e: (e.entrega, e.preco_brl))
    return Resultado(pedido, escolha, oferta("rede-expressa").preco_usdc)


def agente(pedido: Pedido, teto_usdc: Decimal = TETO_PADRAO) -> Resultado:
    """``buyer.estrategia.decidir`` com teto do backend, contra a fonte simulada."""
    ledger = LedgerMemoria()
    ledger.abrir_tarefa("simulada", usdc_para_atomico(teto_usdc))
    fonte = FonteSimulada("simulada", ledger)
    decisao = asyncio.run(decidir(pedido, fonte))
    gasto = atomico_para_usdc(ledger.saldo("simulada").confirmado)
    envio = None
    if decisao.escolha is not None:
        envio = _envio(pedido, decisao.escolha.transportadora, decisao.escolha.rede)
    return Resultado(pedido, envio, gasto, fonte.bloqueios, decisao.dado_decisivo)


# ---------------------------------------------------------------- agregação


@dataclass(frozen=True, slots=True)
class Kpi:
    estrategia: str
    casos: int
    frete_total_brl: Decimal
    envios_no_prazo: Decimal
    gasto_usdc: Decimal
    consultas_com_gasto_zero: int
    decisoes_pela_pontualidade: int

    @property
    def custo_por_envio_no_prazo(self) -> Decimal:
        return (self.frete_total_brl / self.envios_no_prazo).quantize(
            Decimal("0.01"), ROUND_HALF_UP
        )

    @property
    def pct_no_prazo(self) -> Decimal:
        return (self.envios_no_prazo / self.casos * 100).quantize(Decimal("0.1"), ROUND_HALF_UP)

    @property
    def gasto_medio_usdc(self) -> Decimal:
        return (self.gasto_usdc / self.casos).quantize(Decimal("0.0001"), ROUND_HALF_UP)


def agregar(nome: str, resultados: list[Resultado]) -> Kpi:
    return Kpi(
        estrategia=nome,
        casos=len(resultados),
        frete_total_brl=sum((r.frete_brl for r in resultados), Decimal(0)),
        envios_no_prazo=sum((r.no_prazo for r in resultados), Decimal(0)),
        gasto_usdc=sum((r.gasto_usdc for r in resultados), Decimal(0)),
        consultas_com_gasto_zero=sum(1 for r in resultados if r.gasto_usdc == 0),
        decisoes_pela_pontualidade=sum(
            1 for r in resultados if r.dado_decisivo and "mudou" in r.dado_decisivo
        ),
    )


Estrategia = Callable[[Pedido], Resultado]
ESTRATEGIAS: Final[dict[str, Estrategia]] = {
    "Partida: menor preço da Rede Econômica": partida_menor_preco_economica,
    "Alternativa: expressa mais rápida": partida_expressa_mais_rapida,
    "Agente (teto 0,05)": agente,
}


@dataclass(frozen=True, slots=True)
class Comparativo:
    total_casos: int
    kpis: list[Kpi]
    por_caso: dict[str, list[Resultado]]


def comparar(pedidos: list[Pedido] | None = None) -> Comparativo:
    todos = casos() if pedidos is None else pedidos
    validos = [p for p in todos if atendivel(p)]
    por_caso = {nome: [f(p) for p in validos] for nome, f in ESTRATEGIAS.items()}
    return Comparativo(
        total_casos=len(todos),
        kpis=[agregar(nome, rs) for nome, rs in por_caso.items()],
        por_caso=por_caso,
    )


def brl(v: Decimal) -> str:
    return "R$ " + numero_br(v, 2)


def tabela_kpi(c: Comparativo) -> str:
    linhas = [
        "| Estratégia | Custo médio do frete por envio no prazo | Envios no prazo | "
        "Frete total | Gasto com consultas (USDC de teste) | Média por caso |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for k in c.kpis:
        linhas.append(
            f"| {k.estrategia} | **{brl(k.custo_por_envio_no_prazo)}** | "
            f"{numero_br(k.pct_no_prazo, 1)}% | {brl(k.frete_total_brl)} | "
            f"{numero_br(k.gasto_usdc, 2)} | {numero_br(k.gasto_medio_usdc, 4)} |"
        )
    return "\n".join(linhas)


def variacao(c: Comparativo, base: str, novo: str) -> tuple[Decimal, Decimal]:
    """Diferença em R$ e em % do KPI entre duas estratégias (negativo = melhorou)."""
    kb = next(k for k in c.kpis if k.estrategia == base)
    kn = next(k for k in c.kpis if k.estrategia == novo)
    delta = kn.custo_por_envio_no_prazo - kb.custo_por_envio_no_prazo
    pct = (delta / kb.custo_por_envio_no_prazo * 100).quantize(Decimal("0.1"), ROUND_HALF_UP)
    return delta, pct
