"""Regras de decisão do buyer (CLAUDE.md §2.2), em código determinístico.

Usadas no modo ``regras`` da CLI, nos testes de cenário e como referência do comparativo de
KPI. O agente Strands recebe as mesmas regras no prompt; as barreiras de gasto (WalletGuard e
ledger) valem igualmente para os dois modos.

1. Lê o catálogo grátis. Se ele já resolve (rota sem cobertura, nenhuma rede chega a tempo, ou
   uma única transportadora possível), responde sem gastar.
2. Prazo flexível (a econômica chega a tempo pelo catálogo) -> econômica (0,01).
   Senão, expressa (0,03).
3. Pontualidade (0,02 por transportadora) só quando 2+ ofertas cumprem o prazo e a diferença de
   preço está dentro da tolerância. Compra no máximo para as duas mais baratas.
4. Encerra assim que houver uma única opção que cumpre o prazo.
5. A resposta traz escolha, motivo, dado pago decisivo e o total gasto (lido do ledger).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from decimal import Decimal
from typing import Any, Literal, Protocol

from buyer.pedido import FUSO_BRT, Pedido
from buyer.sessao import ResultadoConsulta

MAX_CONSULTAS_PONTUALIDADE = 2
FIM_PRIMEIRA_JANELA_EXPRESSA = time(12, 0)

Rede = Literal["rede-economica", "rede-expressa"]


class FonteDeInformacao(Protocol):
    """O que a estratégia usa da sessão: catálogo grátis e compra por nome de oferta.

    ``Sessao`` (x402 real, com WalletGuard e ledger) implementa; o simulador de KPI (``econ``)
    também, para rodar exatamente estas regras em N casos sem gastar USDC.
    """

    async def ler_catalogo(self) -> dict[str, Any]: ...

    async def comprar_informacao(
        self, id_oferta: str, parametros: Mapping[str, Any]
    ) -> ResultadoConsulta: ...


@dataclass(frozen=True, slots=True)
class Opcao:
    transportadora: str
    rede: Rede
    preco_brl: Decimal | None
    entrega: datetime | None
    pct_no_prazo: Decimal | None = None


@dataclass(frozen=True, slots=True)
class Decisao:
    escolha: Opcao | None
    motivo: str
    dado_decisivo: str | None
    observacoes: tuple[str, ...] = ()


def _cobertura(catalogo: dict[str, Any], id_oferta: str, rota: str) -> dict[str, Any] | None:
    for o in catalogo.get("ofertas", []):
        if o.get("id") == id_oferta:
            for c in o.get("cobertura", []):
                if c.get("rota") == rota:
                    return dict(c)
    return None


def _fmt_brl(v: Decimal | None) -> str:
    return "preço a confirmar" if v is None else f"R$ {v:.2f}".replace(".", ",")


def _fmt_data(d: datetime | None) -> str:
    return "data a confirmar" if d is None else d.astimezone(FUSO_BRT).strftime("%d/%m %Hh%M")


def descrever(o: Opcao) -> str:
    return f"{o.transportadora} ({o.rede}, {_fmt_brl(o.preco_brl)}, entrega {_fmt_data(o.entrega)})"


def _opcoes(pedido: Pedido, r: ResultadoConsulta) -> list[Opcao]:
    saida: list[Opcao] = []
    for c in r.dados or []:
        if r.oferta == "rede-economica":
            entrega = pedido.entrega_economica(int(c["prazo_dias"]))
            rede: Rede = "rede-economica"
        else:
            entrega = datetime.fromisoformat(str(c["entrega_prevista"]))
            rede = "rede-expressa"
        saida.append(Opcao(str(c["transportadora"]), rede, Decimal(str(c["preco_brl"])), entrega))
    return [o for o in saida if o.entrega is not None and o.entrega <= pedido.prazo_limite]


async def decidir(pedido: Pedido, sessao: FonteDeInformacao) -> Decisao:
    obs: list[str] = []
    catalogo = await sessao.ler_catalogo()
    econ = _cobertura(catalogo, "rede-economica", pedido.rota)
    expr = _cobertura(catalogo, "rede-expressa", pedido.rota)
    if econ is None and expr is None:
        return Decisao(None, f"rota {pedido.rota} fora da cobertura do catálogo", None)

    econ_viavel = econ is not None and (
        pedido.entrega_economica(int(econ["prazo_dias_min"])) <= pedido.prazo_limite
    )
    econ_folgada = econ is not None and (
        pedido.entrega_economica(int(econ["prazo_dias_max"])) <= pedido.prazo_limite
    )
    expr_viavel = expr is not None and (
        datetime.combine(pedido.data_coleta, FIM_PRIMEIRA_JANELA_EXPRESSA, tzinfo=FUSO_BRT)
        + timedelta(hours=int(expr["transito_horas_min"]))
        <= pedido.prazo_limite
    )
    possiveis: list[tuple[str, Rede]] = []
    if econ_viavel and econ is not None:
        possiveis += [(t, "rede-economica") for t in econ["transportadoras"]]
    if expr_viavel and expr is not None:
        possiveis += [(t, "rede-expressa") for t in expr["transportadoras"]]
    if not possiveis:
        return Decisao(
            None, "pelo catálogo nenhuma transportadora entrega até o prazo pedido", None
        )
    if len(possiveis) == 1 and (econ_folgada or not econ_viavel):
        nome, rede = possiveis[0]
        return Decisao(
            Opcao(nome, rede, None, None),
            "única transportadora que o catálogo indica capaz de cumprir o prazo",
            None,
        )

    # Regra 2: rede mais barata que pode cumprir o prazo primeiro.
    ordem: list[tuple[str, Any]] = []
    if econ_viavel:
        ordem.append(("rede-economica", pedido.parametros_cotacao()))
    if expr_viavel:
        ordem.append(
            (
                "rede-expressa",
                pedido.parametros_cotacao() | {"data_coleta": pedido.data_coleta.isoformat()},
            )
        )
    opcoes: list[Opcao] = []
    for id_oferta, params in ordem:
        r = await sessao.comprar_informacao(id_oferta, params)
        if r.status != "ok":
            obs.append(f"{id_oferta}: {r.status} ({r.motivo})")
            continue
        opcoes = _opcoes(pedido, r)
        if opcoes:
            break  # Regra 4: já há opção que cumpre o prazo; não compra a outra rede.
    if not opcoes:
        return Decisao(None, "nenhuma cotação comprada cumpre o prazo", None, tuple(obs))

    opcoes.sort(key=lambda o: (o.preco_brl or Decimal(0), o.entrega or pedido.prazo_limite))
    mais_barata = opcoes[0]
    if len(opcoes) == 1:
        return Decisao(mais_barata, "única cotação que cumpre o prazo", None, tuple(obs))

    rivais = [
        o
        for o in opcoes[1:]
        if (o.preco_brl or Decimal(0)) - (mais_barata.preco_brl or Decimal(0))
        <= pedido.tolerancia_brl
    ]
    if not rivais:
        return Decisao(
            mais_barata,
            "mais barata entre as que cumprem o prazo; nenhuma outra dentro da tolerância "
            f"de {_fmt_brl(pedido.tolerancia_brl)}",
            None,
            tuple(obs),
        )

    # Regra 3: pontualidade só para as mais baratas dentro da tolerância.
    avaliadas: list[Opcao] = []
    for o in [mais_barata, *rivais][:MAX_CONSULTAS_PONTUALIDADE]:
        r = await sessao.comprar_informacao(
            "historico-pontualidade", {"transportadora": o.transportadora, "rota": pedido.rota}
        )
        if r.status != "ok":
            obs.append(f"pontualidade de {o.transportadora}: {r.status} ({r.motivo})")
            break
        avaliadas.append(
            Opcao(
                o.transportadora,
                o.rede,
                o.preco_brl,
                o.entrega,
                Decimal(str(r.dados["pct_no_prazo"])),
            )
        )

    if len(avaliadas) < 2:
        return Decisao(
            mais_barata,
            "mais barata entre as que cumprem o prazo; sem histórico suficiente para comparar "
            "pontualidade",
            None,
            tuple(obs),
        )
    melhor = max(avaliadas, key=lambda o: (o.pct_no_prazo, -(o.preco_brl or Decimal(0))))
    comparativo = " vs ".join(f"{o.transportadora} {o.pct_no_prazo}%" for o in avaliadas)
    if melhor.transportadora == mais_barata.transportadora:
        return Decisao(
            melhor,
            "mais barata e também a mais pontual entre as comparadas",
            f"pontualidade confirmou a escolha ({comparativo})",
            tuple(obs),
        )
    extra = (melhor.preco_brl or Decimal(0)) - (mais_barata.preco_brl or Decimal(0))
    return Decisao(
        melhor,
        f"mais pontual, custa {_fmt_brl(extra)} a mais (dentro da tolerância de "
        f"{_fmt_brl(pedido.tolerancia_brl)})",
        f"pontualidade mudou a escolha ({comparativo})",
        tuple(obs),
    )
