"""Viabilidade econômica de UM endpoint vendido na Base Mainnet, em dois volumes mensais.

Seller: receita (preço x vendas) menos liquidação (facilitador CDP), AWS e dados.
Buyer: o que custa consumir o mesmo volume (preço pago, inferência, custódia KMS, AWS).
Preço de equilíbrio do seller = custo total do mês / vendas (o custo não depende do preço).

Tudo determinístico a partir de ``econ.premissas``; ``uv run python -m econ viabilidade``
imprime as tabelas e grava CSV/Markdown em ``econ/resultados/``.
"""

import json
from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal
from typing import Any, Final

from econ.premissas import PADRAO, Premissas
from logistica_core.catalogo import Oferta, oferta
from seller import dados
from seller.app import catalogo
from seller.config import ConfigSeller

PAY_TO_ILUSTRATIVO: Final = "0x" + "1" * 40
TOKENS_FERRAMENTAS: Final = 400
"""Hipótese: definição JSON das duas ferramentas enviada a cada chamada ao modelo."""
PEDIDO_EXEMPLO: Final = (
    "Pedido: entregar até sexta 12h, aceito pagar até R$ 10 a mais por melhor pontualidade\n"
    "Dados estruturados: origem=SAO; destino=CWB; peso_kg=10; volume_m3=0.05; "
    "prazo_limite=2026-12-18T12:00; data_coleta=2026-12-14; tolerancia_brl=10"
)
SEIS: Final = Decimal("0.000001")


def _tokens(texto: str, p: Premissas) -> int:
    return int((Decimal(len(texto)) / p.chars_por_token.valor).to_integral_value(ROUND_CEILING))


def catalogo_de_referencia() -> dict[str, Any]:
    """``/catalogo`` restrito às rotas das evidências registradas (``dados.ROTAS_ORIGINAIS``).

    A estimativa de tokens fica estável quando o seller ganha cidades novas. Um catálogo com mais
    rotas aumenta a entrada do modelo em cada tarefa; para medir isso, troque por ``catalogo``.
    """
    cat = catalogo(ConfigSeller(pay_to=PAY_TO_ILUSTRATIVO))
    rotas = [r for r in cat["rotas"] if r["id"] in dados.ROTAS_ORIGINAIS]
    cidades = {c for r in rotas for c in (r["origem"], r["destino"])}
    cat["cidades"] = {k: v for k, v in cat["cidades"].items() if k in cidades}
    cat["rotas"] = rotas
    for o in cat["ofertas"]:
        o["cobertura"] = [c for c in o["cobertura"] if c["rota"] in dados.ROTAS_ORIGINAIS]
    return cat


def resposta_exemplo(o: Oferta) -> str:
    """JSON que o modelo lê depois de comprar a oferta (para estimar tokens)."""
    peso, volume = Decimal(10), Decimal("0.05")
    match o.id:
        case "rede-economica":
            itens: object = [
                {
                    "transportadora": c.transportadora,
                    "rota": c.rota,
                    "preco_brl": float(c.preco_brl),
                    "prazo_dias": c.prazo_dias,
                }
                for c in dados.cotar_economica("SAO", "CWB", peso, volume)
            ]
        case "rede-expressa":
            itens = [
                {
                    "transportadora": c.transportadora,
                    "rota": c.rota,
                    "preco_brl": float(c.preco_brl),
                    "janela_coleta": {
                        "inicio": c.janela_coleta_inicio.isoformat(),
                        "fim": c.janela_coleta_fim.isoformat(),
                    },
                    "entrega_prevista": c.entrega_prevista.isoformat(),
                }
                for c in dados.cotar_expressa(
                    "SAO", "CWB", peso, volume, dados.DADOS_ATUALIZADOS_EM
                )
            ]
        case "historico-pontualidade":
            pt = dados.pontualidade("Transportadora Ipê", "SAO-CWB")
            itens = {
                "transportadora": pt.transportadora,
                "rota": pt.rota,
                "pct_no_prazo": float(pt.pct_no_prazo),
                "periodo": pt.periodo,
                "amostra": pt.amostra,
            }
    envelope = {"status": "ok", "oferta": o.id, "dados": itens, "valor_usdc": str(o.preco_usdc)}
    return json.dumps(envelope, ensure_ascii=False)


@dataclass(frozen=True, slots=True)
class TokensTarefa:
    entrada: int
    saida: int

    def custo(self, p: Premissas) -> Decimal:
        milhao = Decimal(1_000_000)
        return (
            Decimal(self.entrada) * p.bedrock_entrada_mtok.valor / milhao
            + Decimal(self.saida) * p.bedrock_saida_mtok.valor / milhao
        )


def tokens_por_tarefa(o: Oferta, p: Premissas = PADRAO) -> TokensTarefa:
    """Entrada cresce a cada chamada: cada turno reenvia prompt, pedido e resultados anteriores.

    Com 3 chamadas (catálogo, compra, resposta): 3 x base + 2 x catálogo + 1 x resposta paga.
    """
    from buyer.agente import PROMPT_SISTEMA  # import tardio: carrega o Strands

    base = _tokens(PROMPT_SISTEMA, p) + TOKENS_FERRAMENTAS + _tokens(PEDIDO_EXEMPLO, p)
    resultados = [
        _tokens(json.dumps(catalogo_de_referencia(), ensure_ascii=False), p),
        _tokens(resposta_exemplo(o), p),
    ]
    turnos = int(p.turnos_agente.valor)
    entrada = turnos * base + sum(
        max(turnos - 1 - i, 0) * tokens for i, tokens in enumerate(resultados)
    )
    return TokensTarefa(entrada=entrada, saida=int(p.tokens_saida_tarefa.valor))


@dataclass(frozen=True, slots=True)
class Seller:
    vendas: int
    preco_usdc: Decimal
    receita: Decimal
    liquidacao: Decimal
    aws: Decimal
    dados_fixo: Decimal
    dados_variavel: Decimal
    liquidacao_propria: Decimal = Decimal(0)
    """Sensibilidade: gás pago pelo próprio seller em vez do facilitador CDP."""

    @property
    def resultado_liquidacao_propria(self) -> Decimal:
        return self.resultado + self.liquidacao - self.liquidacao_propria

    @property
    def custo_total(self) -> Decimal:
        return self.liquidacao + self.aws + self.dados_fixo + self.dados_variavel

    @property
    def resultado(self) -> Decimal:
        return self.receita - self.custo_total

    @property
    def custo_por_consulta(self) -> Decimal:
        return self.custo_total / self.vendas

    @property
    def preco_equilibrio(self) -> Decimal:
        """Preço por consulta que zera o resultado: receita = preço x vendas = custo total."""
        return self.custo_por_consulta / self.usd_por_usdc

    usd_por_usdc: Decimal = Decimal(1)


def aws_seller_por_venda(p: Premissas = PADRAO) -> Decimal:
    req = p.seller_req_por_venda.valor
    return (
        req * (p.apigw_req.valor + p.lambda_req.valor)
        + p.seller_gb_s_por_venda.valor * p.lambda_gb_s.valor
        + p.seller_log_kb_por_venda.valor / Decimal(1024 * 1024) * p.logs_gb.valor
    )


def liquidacao_cdp(vendas: int, p: Premissas = PADRAO) -> Decimal:
    excedente = max(Decimal(vendas) - p.cdp_franquia.valor, Decimal(0))
    return excedente * p.cdp_excedente.valor


def simular_seller(o: Oferta, vendas: int, p: Premissas = PADRAO) -> Seller:
    if vendas <= 0:
        raise ValueError("volume mensal precisa ser positivo")
    n = Decimal(vendas)
    preco_usd = o.preco_usdc * p.usd_por_usdc.valor
    return Seller(
        vendas=vendas,
        preco_usdc=o.preco_usdc,
        receita=n * preco_usd,
        liquidacao=liquidacao_cdp(vendas, p),
        aws=n * aws_seller_por_venda(p),
        dados_fixo=p.dados_fixo_mes.valor,
        dados_variavel=n * p.dados_por_consulta.valor,
        liquidacao_propria=n * p.gas_liquidacao_propria.valor,
        usd_por_usdc=p.usd_por_usdc.valor,
    )


@dataclass(frozen=True, slots=True)
class Buyer:
    consultas: int
    consultas_usd: Decimal
    inferencia: Decimal
    """Modo agente (Bedrock). O modo regras não chama modelo: inferência zero."""
    custodia: Decimal
    aws: Decimal

    @property
    def total_agente(self) -> Decimal:
        return self.consultas_usd + self.inferencia + self.custodia + self.aws

    @property
    def total_regras(self) -> Decimal:
        return self.consultas_usd + self.custodia + self.aws

    @property
    def por_consulta_agente(self) -> Decimal:
        return self.total_agente / self.consultas

    @property
    def por_consulta_regras(self) -> Decimal:
        return self.total_regras / self.consultas


def aws_buyer_por_tarefa(p: Premissas = PADRAO) -> Decimal:
    return (
        p.buyer_req_api_por_tarefa.valor * (p.apigw_req.valor + p.lambda_req.valor)
        + p.lambda_req.valor  # invocação do worker
        + p.buyer_gb_s_por_tarefa.valor * p.lambda_gb_s.valor
        + p.dynamo_escritas_por_tarefa.valor * p.dynamo_wru.valor
        + p.dynamo_leituras_por_tarefa.valor * p.dynamo_rru.valor
    )


def simular_buyer(o: Oferta, consultas: int, p: Premissas = PADRAO) -> Buyer:
    """Hipótese conservadora: cada consulta é uma tarefa (inferência inteira atribuída a ela)."""
    if consultas <= 0:
        raise ValueError("volume mensal precisa ser positivo")
    n = Decimal(consultas)
    return Buyer(
        consultas=consultas,
        consultas_usd=n * o.preco_usdc * p.usd_por_usdc.valor,
        inferencia=n * tokens_por_tarefa(o, p).custo(p),
        custodia=p.kms_chave_mes.valor + n * p.kms_sign.valor,
        aws=n * aws_buyer_por_tarefa(p),
    )


def numero_br(v: Decimal, casas: int) -> str:
    """``1234.5`` -> ``1.234,50`` (separadores do português)."""
    return f"{v:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def usd(v: Decimal, casas: int = 2) -> str:
    q = Decimal(1).scaleb(-casas)
    sinal = "-" if v < 0 else ""
    if v != 0 and abs(v).quantize(q) == 0:
        return f"{sinal}< US$ {numero_br(q, casas)}"
    return f"{sinal}US$ {numero_br(abs(v).quantize(q), casas)}"


def tabela_seller(o: Oferta, volumes: list[int], p: Premissas = PADRAO) -> str:
    cenarios = [simular_seller(o, v, p) for v in volumes]
    cab = (
        "| Seller · "
        + o.padrao_rota
        + " | "
        + " | ".join(f"{v:,} vendas/mês".replace(",", ".") for v in volumes)
        + " |"
    )
    linhas = [cab, "|---|" + "---:|" * len(volumes)]

    def linha(rotulo: str, valores: list[str]) -> None:
        linhas.append(f"| {rotulo} | " + " | ".join(valores) + " |")

    linha(f"Receita (preço {numero_br(o.preco_usdc, 2)} USDC)", [usd(s.receita) for s in cenarios])
    linha("Liquidação (facilitador CDP)", [usd(-s.liquidacao) for s in cenarios])
    linha("AWS (HTTP API, Lambda, logs)", [usd(-s.aws) for s in cenarios])
    linha("Dados: licença fixa", [usd(-s.dados_fixo) for s in cenarios])
    linha("Dados: repasse por consulta", [usd(-s.dados_variavel) for s in cenarios])
    linha("**Resultado do mês**", [f"**{usd(s.resultado)}**" for s in cenarios])
    linha("Custo por consulta", [usd(s.custo_por_consulta, 4) for s in cenarios])
    linha(
        "**Preço de equilíbrio por consulta**",
        [f"**{usd(s.preco_equilibrio, 4)}**" for s in cenarios],
    )
    linha(
        "Sensibilidade: resultado com liquidação própria (gás)",
        [usd(s.resultado_liquidacao_propria) for s in cenarios],
    )
    return "\n".join(linhas)


def tabela_buyer(o: Oferta, volumes: list[int], p: Premissas = PADRAO) -> str:
    cenarios = [simular_buyer(o, v, p) for v in volumes]
    cab = (
        "| Buyer · consome "
        + o.padrao_rota
        + " | "
        + " | ".join(f"{v:,} consultas/mês".replace(",", ".") for v in volumes)
        + " |"
    )
    linhas = [cab, "|---|" + "---:|" * len(volumes)]

    def linha(rotulo: str, valores: list[str]) -> None:
        linhas.append(f"| {rotulo} | " + " | ".join(valores) + " |")

    linha("Consultas pagas ao seller", [usd(b.consultas_usd) for b in cenarios])
    linha("Inferência Bedrock (modo agente)", [usd(b.inferencia) for b in cenarios])
    linha("Custódia KMS (chave + Sign)", [usd(b.custodia) for b in cenarios])
    linha("AWS (API, worker, DynamoDB)", [usd(b.aws) for b in cenarios])
    linha("**Total modo agente**", [f"**{usd(b.total_agente)}**" for b in cenarios])
    linha("Total modo regras (sem modelo)", [usd(b.total_regras) for b in cenarios])
    linha(
        "**Custo por consulta, agente**", [f"**{usd(b.por_consulta_agente, 4)}**" for b in cenarios]
    )
    linha("Custo por consulta, regras", [usd(b.por_consulta_regras, 4) for b in cenarios])
    return "\n".join(linhas)


def tabela_premissas(p: Premissas = PADRAO) -> str:
    linhas = ["| Premissa | Valor | Unidade | Fonte |", "|---|---:|---|---|"]
    for x in p.todas():
        fonte = "hipótese" if x.hipotese else f"[link]({x.fonte})"
        nota = f" ({x.nota})" if x.nota else ""
        linhas.append(f"| {x.nome}{nota} | {x.valor:f} | {x.unidade} | {fonte} |")
    return "\n".join(linhas)


def oferta_padrao() -> Oferta:
    return oferta("rede-economica")
