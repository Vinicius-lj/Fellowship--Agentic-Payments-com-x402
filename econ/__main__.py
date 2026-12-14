"""Fase 5: viabilidade econômica (Base Mainnet simulada) e comparativo de KPI.

uv run python -m econ                       # imprime tudo e grava econ/resultados/
uv run python -m econ --oferta rede-expressa --volumes 100 10000
uv run python -m econ --saida /tmp/econ     # grava em outra pasta
"""

import argparse
import csv
import sys
from decimal import Decimal
from pathlib import Path

from econ import kpi, viabilidade
from econ.premissas import CONSULTADO_EM, PADRAO, REDE_SIMULADA, REGIAO
from logistica_core.catalogo import OFERTAS, oferta
from logistica_core.terminal import saida_utf8

SAIDA_PADRAO = Path(__file__).parent / "resultados"
PARTIDA = "Partida: menor preço da Rede Econômica"
AGENTE = "Agente (teto 0,05)"


def relatorio_viabilidade(id_oferta: str, volumes: list[int]) -> str:
    o = oferta(id_oferta)
    tokens = viabilidade.tokens_por_tarefa(o)
    return "\n\n".join(
        [
            f"# Viabilidade econômica · {o.padrao_rota} na {REDE_SIMULADA}",
            f"Região AWS `{REGIAO}`, preços consultados em {CONSULTADO_EM}, 1 USDC = US$ 1, "
            "franquias gratuitas da AWS ignoradas (conservador).",
            viabilidade.tabela_seller(o, volumes),
            viabilidade.tabela_buyer(o, volumes),
            "Inferência estimada por tarefa (modo agente): "
            f"{viabilidade.numero_br(Decimal(tokens.entrada), 0)} tokens de entrada e "
            f"{viabilidade.numero_br(Decimal(tokens.saida), 0)} de saída = "
            f"{viabilidade.usd(tokens.custo(PADRAO), 4)}. O modo regras não chama modelo.",
            "## Premissas e fontes",
            viabilidade.tabela_premissas(),
        ]
    )


def relatorio_kpi(c: kpi.Comparativo) -> str:
    delta, pct = kpi.variacao(c, PARTIDA, AGENTE)
    ag = next(k for k in c.kpis if k.estrategia == AGENTE)
    return "\n\n".join(
        [
            "# KPI · custo médio do frete por envio que atende ao prazo",
            f"{c.total_casos} pedidos simulados (7 rotas x 5 prazos x 2 tolerâncias, coleta "
            f"{kpi.COLETA:%d/%m/%Y}, {kpi.PESO_KG} kg, {kpi.VOLUME_M3} m³); "
            f"{ag.casos} têm ao menos uma transportadora capaz de cumprir o prazo e entram no KPI. "
            "Dados de frete e pontualidade fictícios.",
            kpi.tabela_kpi(c),
            f"Agente vs partida: {kpi.brl(abs(delta))} {'a menos' if delta < 0 else 'a mais'} "
            f"por envio no prazo ({'-' if pct < 0 else '+'}{viabilidade.numero_br(abs(pct), 1)}%). "
            "Casos com gasto zero (catálogo bastou): "
            f"{ag.consultas_com_gasto_zero}. Pontualidade mudou a escolha em "
            f"{ag.decisoes_pela_pontualidade} casos.",
        ]
    )


def gravar_casos_csv(c: kpi.Comparativo, destino: Path) -> None:
    with destino.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(
            [
                "estrategia", "rota", "prazo", "tolerancia_brl", "transportadora", "rede",
                "frete_brl", "entrega", "prob_no_prazo", "gasto_usdc", "bloqueios",
            ]
        )  # fmt: skip
        for nome, resultados in c.por_caso.items():
            for r in resultados:
                e = r.envio
                w.writerow(
                    [
                        nome,
                        r.pedido.rota,
                        r.pedido.prazo_limite.isoformat(),
                        r.pedido.tolerancia_brl,
                        e.transportadora if e else "",
                        e.rede if e else "",
                        r.frete_brl,
                        e.entrega.isoformat() if e else "",
                        r.no_prazo,
                        r.gasto_usdc,
                        r.bloqueios,
                    ]
                )


def gravar_viabilidade_csv(id_oferta: str, volumes: list[int], destino: Path) -> None:
    o = oferta(id_oferta)
    with destino.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["lado", "item", *(f"{v}/mes" for v in volumes)])
        sellers = [viabilidade.simular_seller(o, v) for v in volumes]
        buyers = [viabilidade.simular_buyer(o, v) for v in volumes]
        campos_s = ["receita", "liquidacao", "aws", "dados_fixo", "dados_variavel", "custo_total",
                    "resultado", "preco_equilibrio"]  # fmt: skip
        for campo in campos_s:
            w.writerow(["seller", campo, *(_q(getattr(s, campo)) for s in sellers)])
        campos_b = ["consultas_usd", "inferencia", "custodia", "aws", "total_agente",
                    "total_regras", "por_consulta_agente", "por_consulta_regras"]  # fmt: skip
        for campo in campos_b:
            w.writerow(["buyer", campo, *(_q(getattr(b, campo)) for b in buyers)])


def _q(v: Decimal) -> str:
    return str(v.quantize(Decimal("0.000001")))


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="econ", description=__doc__.splitlines()[0])
    p.add_argument("--oferta", choices=[o.id for o in OFERTAS], default="rede-economica")
    p.add_argument("--volumes", type=int, nargs=2, default=[100, 10_000], metavar="N")
    p.add_argument("--saida", type=Path, default=SAIDA_PADRAO)
    return p


def main(argv: list[str] | None = None) -> int:
    saida_utf8()
    args = parser().parse_args(argv)
    if min(args.volumes) <= 0:
        print("Erro: volumes precisam ser positivos", file=sys.stderr)
        return 2
    comparativo = kpi.comparar()
    textos = {
        "viabilidade.md": relatorio_viabilidade(args.oferta, args.volumes),
        "kpi.md": relatorio_kpi(comparativo),
    }
    args.saida.mkdir(parents=True, exist_ok=True)
    for nome, texto in textos.items():
        (args.saida / nome).write_text(texto + "\n", encoding="utf-8")
        print(texto, end="\n\n")
    gravar_viabilidade_csv(args.oferta, args.volumes, args.saida / "viabilidade.csv")
    gravar_casos_csv(comparativo, args.saida / "kpi-casos.csv")
    print(f"Arquivos em {args.saida}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
