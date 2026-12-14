"""Dados de negócio FICTÍCIOS do seller: cidades, rotas, transportadoras e pontualidade.

Nenhuma transportadora aqui existe. Os números são determinísticos (sem aleatoriedade) para
que testes, cenários da Fase 5 e o comparativo de KPI sejam reproduzíveis. Preços de frete
em R$ (``Decimal`` com 2 casas); nada aqui fala de USDC.
"""

import math
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Final

DADOS_ATUALIZADOS_EM: Final = date(2026, 12, 1)
PERIODO_PONTUALIDADE: Final = "2026-06-01/2026-11-30"

# Horário de Brasília sem horário de verão desde 2019: offset fixo evita depender de tzdata
# (ausente no Python do Windows).
FUSO_BRT: Final = timezone(timedelta(hours=-3), "BRT")

FATOR_CUBAGEM_KG_M3: Final = 300
"""Fator de cubagem rodoviário: 1 m³ é cobrado como 300 kg quando isso supera o peso real."""

CENTAVO: Final = Decimal("0.01")

CIDADES: Final[dict[str, str]] = {
    "SAO": "São Paulo/SP",
    "RIO": "Rio de Janeiro/RJ",
    "BHZ": "Belo Horizonte/MG",
    "CWB": "Curitiba/PR",
    "POA": "Porto Alegre/RS",
    "REC": "Recife/PE",
    "MAO": "Manaus/AM",
    # Cidades acrescentadas depois das evidências registradas (dados de exemplo, fictícios).
    "FOR": "Fortaleza/CE",
    "SSA": "Salvador/BA",
    "BSB": "Brasília/DF",
    "FLN": "Florianópolis/SC",
}


@dataclass(frozen=True, slots=True)
class Rota:
    origem: str
    destino: str
    distancia_km: int

    @property
    def id(self) -> str:
        return f"{self.origem}-{self.destino}"


ROTAS: Final[dict[str, Rota]] = {
    r.id: r
    for r in (
        Rota("SAO", "RIO", 430),
        Rota("SAO", "BHZ", 590),
        Rota("SAO", "CWB", 410),
        Rota("SAO", "POA", 1120),
        Rota("SAO", "REC", 2660),
        Rota("SAO", "MAO", 3880),
        Rota("RIO", "BHZ", 440),
        # Rotas acrescentadas depois das evidências registradas (dados de exemplo, fictícios).
        # As 7 de cima ficam intactas: testes, cenários e KPI dependem delas.
        Rota("SAO", "FOR", 3010),
        Rota("SAO", "SSA", 1960),
        Rota("SAO", "BSB", 1015),
        Rota("SAO", "FLN", 700),
        Rota("RIO", "FOR", 2800),
        Rota("RIO", "SSA", 1650),
        Rota("REC", "FOR", 800),
        Rota("FOR", "REC", 800),
        Rota("BHZ", "BSB", 740),
        Rota("CWB", "POA", 710),
        Rota("CWB", "FLN", 300),
    )
}

ROTAS_ORIGINAIS: Final = frozenset(
    {"SAO-RIO", "SAO-BHZ", "SAO-CWB", "SAO-POA", "SAO-REC", "SAO-MAO", "RIO-BHZ"}
)
"""Rotas das evidências registradas (cenários, KPI, README). Não mudar seus dados."""


@dataclass(frozen=True, slots=True)
class TransportadoraEconomica:
    nome: str
    tarifa_base_brl: Decimal
    brl_por_km: Decimal
    brl_por_kg: Decimal
    km_por_dia: int
    dias_manuseio: int
    rotas: frozenset[str]


@dataclass(frozen=True, slots=True)
class TransportadoraExpressa:
    nome: str
    tarifa_base_brl: Decimal
    brl_por_km: Decimal
    brl_por_kg: Decimal
    km_por_hora: int
    horas_manuseio: int
    coleta: tuple[time, time]
    rotas: frozenset[str]


TODAS_AS_ROTAS: Final = frozenset(ROTAS)

ECONOMICAS: Final[tuple[TransportadoraEconomica, ...]] = (
    TransportadoraEconomica(
        nome="Transportadora Ipê",
        tarifa_base_brl=Decimal("18.00"),
        brl_por_km=Decimal("0.045"),
        brl_por_kg=Decimal("0.90"),
        km_por_dia=450,
        dias_manuseio=2,
        rotas=TODAS_AS_ROTAS,
    ),
    TransportadoraEconomica(
        nome="Rodoviário Araucária",
        tarifa_base_brl=Decimal("24.00"),
        brl_por_km=Decimal("0.040"),
        brl_por_kg=Decimal("0.80"),
        km_por_dia=600,
        dias_manuseio=1,
        rotas=frozenset(
            {"SAO-RIO", "SAO-BHZ", "SAO-CWB", "SAO-POA", "RIO-BHZ"}
            | {"SAO-BSB", "SAO-FLN", "BHZ-BSB", "CWB-POA", "CWB-FLN"}
        ),
    ),
    TransportadoraEconomica(
        nome="Cargas Jequitibá",
        tarifa_base_brl=Decimal("15.00"),
        brl_por_km=Decimal("0.050"),
        brl_por_kg=Decimal("1.05"),
        km_por_dia=400,
        dias_manuseio=2,
        rotas=frozenset(
            {"SAO-RIO", "SAO-BHZ", "SAO-REC", "SAO-MAO", "RIO-BHZ"}
            | {"SAO-FOR", "SAO-SSA", "SAO-BSB", "RIO-FOR", "RIO-SSA", "REC-FOR", "FOR-REC"}
        ),
    ),
)

EXPRESSAS: Final[tuple[TransportadoraExpressa, ...]] = (
    TransportadoraExpressa(
        nome="Expresso Colibri",
        tarifa_base_brl=Decimal("45.00"),
        brl_por_km=Decimal("0.090"),
        brl_por_kg=Decimal("1.60"),
        km_por_hora=70,
        horas_manuseio=4,
        coleta=(time(8, 0), time(12, 0)),
        rotas=frozenset(
            {"SAO-RIO", "SAO-BHZ", "SAO-CWB", "SAO-POA", "RIO-BHZ"}
            | {"SAO-BSB", "SAO-FLN", "BHZ-BSB", "CWB-POA", "CWB-FLN", "REC-FOR", "FOR-REC"}
        ),
    ),
    TransportadoraExpressa(
        nome="Expresso Gavião",
        tarifa_base_brl=Decimal("39.00"),
        brl_por_km=Decimal("0.100"),
        brl_por_kg=Decimal("1.75"),
        km_por_hora=60,
        horas_manuseio=6,
        coleta=(time(13, 0), time(17, 0)),
        rotas=frozenset({"SAO-RIO", "SAO-BHZ", "SAO-CWB"} | {"SAO-BSB", "SAO-FLN", "CWB-FLN"}),
    ),
)

# (transportadora, rota) -> (% no prazo, amostra). Só existem pares que a transportadora atende.
PONTUALIDADE: Final[dict[tuple[str, str], tuple[Decimal, int]]] = {
    ("Transportadora Ipê", "SAO-RIO"): (Decimal("91.2"), 1240),
    ("Transportadora Ipê", "SAO-BHZ"): (Decimal("88.5"), 860),
    ("Transportadora Ipê", "SAO-CWB"): (Decimal("90.1"), 702),
    ("Transportadora Ipê", "SAO-POA"): (Decimal("84.7"), 455),
    ("Transportadora Ipê", "SAO-REC"): (Decimal("79.3"), 318),
    ("Transportadora Ipê", "SAO-MAO"): (Decimal("71.8"), 142),
    ("Transportadora Ipê", "RIO-BHZ"): (Decimal("89.9"), 377),
    ("Rodoviário Araucária", "SAO-RIO"): (Decimal("82.4"), 990),
    ("Rodoviário Araucária", "SAO-BHZ"): (Decimal("85.0"), 640),
    ("Rodoviário Araucária", "SAO-CWB"): (Decimal("93.6"), 1105),
    ("Rodoviário Araucária", "SAO-POA"): (Decimal("92.2"), 820),
    ("Rodoviário Araucária", "RIO-BHZ"): (Decimal("80.8"), 298),
    ("Cargas Jequitibá", "SAO-RIO"): (Decimal("76.5"), 1530),
    ("Cargas Jequitibá", "SAO-BHZ"): (Decimal("78.9"), 1010),
    ("Cargas Jequitibá", "SAO-REC"): (Decimal("83.1"), 540),
    ("Cargas Jequitibá", "SAO-MAO"): (Decimal("81.4"), 260),
    ("Cargas Jequitibá", "RIO-BHZ"): (Decimal("77.2"), 415),
    ("Expresso Colibri", "SAO-RIO"): (Decimal("96.8"), 2210),
    ("Expresso Colibri", "SAO-BHZ"): (Decimal("95.1"), 1320),
    ("Expresso Colibri", "SAO-CWB"): (Decimal("97.4"), 1180),
    ("Expresso Colibri", "SAO-POA"): (Decimal("93.9"), 610),
    ("Expresso Colibri", "RIO-BHZ"): (Decimal("94.6"), 480),
    ("Expresso Gavião", "SAO-RIO"): (Decimal("89.7"), 1870),
    ("Expresso Gavião", "SAO-BHZ"): (Decimal("91.8"), 940),
    ("Expresso Gavião", "SAO-CWB"): (Decimal("90.5"), 1015),
    # Rotas acrescentadas depois das evidências registradas (dados de exemplo, fictícios).
    ("Transportadora Ipê", "SAO-FOR"): (Decimal("74.6"), 188),
    ("Transportadora Ipê", "SAO-SSA"): (Decimal("80.2"), 296),
    ("Transportadora Ipê", "SAO-BSB"): (Decimal("86.4"), 512),
    ("Transportadora Ipê", "SAO-FLN"): (Decimal("89.3"), 433),
    ("Transportadora Ipê", "RIO-FOR"): (Decimal("73.9"), 121),
    ("Transportadora Ipê", "RIO-SSA"): (Decimal("78.8"), 204),
    ("Transportadora Ipê", "REC-FOR"): (Decimal("87.5"), 167),
    ("Transportadora Ipê", "FOR-REC"): (Decimal("86.8"), 154),
    ("Transportadora Ipê", "BHZ-BSB"): (Decimal("88.1"), 279),
    ("Transportadora Ipê", "CWB-POA"): (Decimal("90.6"), 341),
    ("Transportadora Ipê", "CWB-FLN"): (Decimal("92.0"), 305),
    ("Rodoviário Araucária", "SAO-BSB"): (Decimal("87.9"), 466),
    ("Rodoviário Araucária", "SAO-FLN"): (Decimal("94.1"), 618),
    ("Rodoviário Araucária", "BHZ-BSB"): (Decimal("84.3"), 233),
    ("Rodoviário Araucária", "CWB-POA"): (Decimal("93.0"), 529),
    ("Rodoviário Araucária", "CWB-FLN"): (Decimal("95.2"), 487),
    ("Cargas Jequitibá", "SAO-FOR"): (Decimal("82.7"), 236),
    ("Cargas Jequitibá", "SAO-SSA"): (Decimal("84.0"), 402),
    ("Cargas Jequitibá", "SAO-BSB"): (Decimal("79.6"), 358),
    ("Cargas Jequitibá", "RIO-FOR"): (Decimal("81.9"), 174),
    ("Cargas Jequitibá", "RIO-SSA"): (Decimal("83.4"), 269),
    ("Cargas Jequitibá", "REC-FOR"): (Decimal("85.6"), 311),
    ("Cargas Jequitibá", "FOR-REC"): (Decimal("84.9"), 288),
    ("Expresso Colibri", "SAO-BSB"): (Decimal("95.7"), 742),
    ("Expresso Colibri", "SAO-FLN"): (Decimal("96.2"), 655),
    ("Expresso Colibri", "BHZ-BSB"): (Decimal("94.8"), 318),
    ("Expresso Colibri", "CWB-POA"): (Decimal("95.0"), 402),
    ("Expresso Colibri", "CWB-FLN"): (Decimal("97.1"), 377),
    ("Expresso Colibri", "REC-FOR"): (Decimal("93.4"), 205),
    ("Expresso Colibri", "FOR-REC"): (Decimal("92.8"), 197),
    ("Expresso Gavião", "SAO-BSB"): (Decimal("90.9"), 581),
    ("Expresso Gavião", "SAO-FLN"): (Decimal("91.4"), 536),
    ("Expresso Gavião", "CWB-FLN"): (Decimal("92.6"), 344),
}


class ForaDaCoberturaError(LookupError):
    """Rota ou par transportadora/rota que a oferta não atende."""


@dataclass(frozen=True, slots=True)
class CotacaoEconomica:
    transportadora: str
    rota: str
    preco_brl: Decimal
    prazo_dias: int


@dataclass(frozen=True, slots=True)
class CotacaoExpressa:
    transportadora: str
    rota: str
    preco_brl: Decimal
    janela_coleta_inicio: datetime
    janela_coleta_fim: datetime
    entrega_prevista: datetime


@dataclass(frozen=True, slots=True)
class Pontualidade:
    transportadora: str
    rota: str
    pct_no_prazo: Decimal
    periodo: str
    amostra: int


def rota(origem: str, destino: str) -> Rota:
    """Rota cadastrada para o par origem/destino (sentido importa)."""
    try:
        return ROTAS[f"{origem}-{destino}"]
    except KeyError:
        raise ForaDaCoberturaError(f"rota {origem}-{destino} não cadastrada") from None


def peso_taxavel_kg(peso_kg: Decimal, volume_m3: Decimal) -> Decimal:
    """Maior entre peso real e peso cubado."""
    return max(peso_kg, volume_m3 * FATOR_CUBAGEM_KG_M3)


def _preco(base: Decimal, por_km: Decimal, por_kg: Decimal, km: int, kg: Decimal) -> Decimal:
    return (base + por_km * km + por_kg * kg).quantize(CENTAVO, rounding=ROUND_HALF_UP)


def prazo_economica_dias(t: TransportadoraEconomica, r: Rota) -> int:
    return math.ceil(r.distancia_km / t.km_por_dia) + t.dias_manuseio


def transito_expressa_horas(t: TransportadoraExpressa, r: Rota) -> int:
    return math.ceil(r.distancia_km / t.km_por_hora) + t.horas_manuseio


def cotar_economica(
    origem: str, destino: str, peso_kg: Decimal, volume_m3: Decimal
) -> list[CotacaoEconomica]:
    """Cotações da Rede Econômica, da mais barata para a mais cara."""
    r = rota(origem, destino)
    kg = peso_taxavel_kg(peso_kg, volume_m3)
    cotacoes = [
        CotacaoEconomica(
            transportadora=t.nome,
            rota=r.id,
            preco_brl=_preco(t.tarifa_base_brl, t.brl_por_km, t.brl_por_kg, r.distancia_km, kg),
            prazo_dias=prazo_economica_dias(t, r),
        )
        for t in ECONOMICAS
        if r.id in t.rotas
    ]
    return sorted(cotacoes, key=lambda c: c.preco_brl)


def _horario_comercial(momento: datetime) -> datetime:
    """Entregas só das 8h às 18h: chegou fora disso, entrega às 10h da próxima manhã."""
    if time(8, 0) <= momento.time() <= time(18, 0):
        return momento
    dia = momento.date() if momento.time() < time(8, 0) else momento.date() + timedelta(days=1)
    return datetime.combine(dia, time(10, 0), tzinfo=momento.tzinfo)


def cotar_expressa(
    origem: str, destino: str, peso_kg: Decimal, volume_m3: Decimal, data_coleta: date
) -> list[CotacaoExpressa]:
    """Cotações da Rede Expressa, da entrega mais cedo para a mais tarde."""
    r = rota(origem, destino)
    atendem = [t for t in EXPRESSAS if r.id in t.rotas]
    if not atendem:
        raise ForaDaCoberturaError(f"Rede Expressa não atende a rota {r.id}")
    kg = peso_taxavel_kg(peso_kg, volume_m3)
    cotacoes = []
    for t in atendem:
        inicio = datetime.combine(data_coleta, t.coleta[0], tzinfo=FUSO_BRT)
        fim = datetime.combine(data_coleta, t.coleta[1], tzinfo=FUSO_BRT)
        entrega = _horario_comercial(fim + timedelta(hours=transito_expressa_horas(t, r)))
        cotacoes.append(
            CotacaoExpressa(
                transportadora=t.nome,
                rota=r.id,
                preco_brl=_preco(t.tarifa_base_brl, t.brl_por_km, t.brl_por_kg, r.distancia_km, kg),
                janela_coleta_inicio=inicio,
                janela_coleta_fim=fim,
                entrega_prevista=entrega,
            )
        )
    return sorted(cotacoes, key=lambda c: c.entrega_prevista)


def pontualidade(transportadora: str, rota_id: str) -> Pontualidade:
    """Histórico de pontualidade de um par transportadora/rota."""
    try:
        pct, amostra = PONTUALIDADE[(transportadora, rota_id)]
    except KeyError:
        raise ForaDaCoberturaError(
            f"sem histórico para {transportadora!r} na rota {rota_id!r}"
        ) from None
    return Pontualidade(
        transportadora=transportadora,
        rota=rota_id,
        pct_no_prazo=pct,
        periodo=PERIODO_PONTUALIDADE,
        amostra=amostra,
    )


def cobertura_economica() -> list[dict[str, object]]:
    """Por rota: quem atende e a faixa de prazo (dados de cobertura, não de preço)."""
    saida: list[dict[str, object]] = []
    for r in ROTAS.values():
        ts = [t for t in ECONOMICAS if r.id in t.rotas]
        prazos = [prazo_economica_dias(t, r) for t in ts]
        saida.append(
            {
                "rota": r.id,
                "transportadoras": [t.nome for t in ts],
                "prazo_dias_min": min(prazos),
                "prazo_dias_max": max(prazos),
            }
        )
    return saida


def cobertura_expressa() -> list[dict[str, object]]:
    """Por rota atendida: quem atende e a faixa de horas de trânsito após a coleta."""
    saida: list[dict[str, object]] = []
    for r in ROTAS.values():
        ts = [t for t in EXPRESSAS if r.id in t.rotas]
        if not ts:
            continue
        horas = [transito_expressa_horas(t, r) for t in ts]
        saida.append(
            {
                "rota": r.id,
                "transportadoras": [t.nome for t in ts],
                "transito_horas_min": min(horas),
                "transito_horas_max": max(horas),
            }
        )
    return saida


def cobertura_pontualidade() -> list[dict[str, object]]:
    """Pares transportadora/rota com histórico disponível, agrupados por rota."""
    por_rota: dict[str, list[str]] = {}
    for transportadora, rota_id in PONTUALIDADE:
        por_rota.setdefault(rota_id, []).append(transportadora)
    return [{"rota": k, "transportadoras": v} for k, v in por_rota.items()]
