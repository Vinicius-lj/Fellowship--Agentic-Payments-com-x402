"""Fase 5: viabilidade econômica (Base Mainnet simulada) e comparativo de KPI."""

from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest
from econ import kpi, viabilidade
from econ.__main__ import main
from econ.premissas import PADRAO, Premissa

from logistica_core.catalogo import OFERTAS, oferta

ECON = oferta("rede-economica")


def test_exemplo_do_enunciado_bate() -> None:
    """Enunciado: 0,01, US$ 5 fixos, US$ 0,002 por venda + CDP: -4,20 em 100 e +66 em 10.000."""
    p = replace(
        PADRAO,
        dados_fixo_mes=replace(PADRAO.dados_fixo_mes, valor=Decimal(5)),
        dados_por_consulta=replace(PADRAO.dados_por_consulta, valor=Decimal("0.002")),
        seller_req_por_venda=replace(PADRAO.seller_req_por_venda, valor=Decimal(0)),
        seller_gb_s_por_venda=replace(PADRAO.seller_gb_s_por_venda, valor=Decimal(0)),
        seller_log_kb_por_venda=replace(PADRAO.seller_log_kb_por_venda, valor=Decimal(0)),
    )
    assert viabilidade.simular_seller(ECON, 100, p).resultado == Decimal("-4.20")
    assert viabilidade.simular_seller(ECON, 10_000, p).resultado == Decimal("66.000")


def test_franquia_do_facilitador_cdp() -> None:
    assert viabilidade.liquidacao_cdp(1000) == 0
    assert viabilidade.liquidacao_cdp(1001) == Decimal("0.001")
    assert viabilidade.liquidacao_cdp(10_000) == Decimal("9.000")


def test_preco_de_equilibrio_zera_o_resultado() -> None:
    for volume in (100, 10_000):
        s = viabilidade.simular_seller(ECON, volume)
        receita_no_equilibrio = s.preco_equilibrio * volume
        assert abs(receita_no_equilibrio - s.custo_total) < Decimal("0.000001")
    pequeno = viabilidade.simular_seller(ECON, 100)
    grande = viabilidade.simular_seller(ECON, 10_000)
    assert pequeno.resultado < 0 < grande.resultado
    assert grande.preco_equilibrio < ECON.preco_usdc < pequeno.preco_equilibrio


def test_liquidacao_propria_e_sensibilidade() -> None:
    s = viabilidade.simular_seller(ECON, 10_000)
    assert s.liquidacao_propria == Decimal("20.000")
    assert s.resultado_liquidacao_propria == s.resultado + s.liquidacao - s.liquidacao_propria


def test_buyer_separa_inferencia_e_custodia() -> None:
    b = viabilidade.simular_buyer(ECON, 100)
    assert b.consultas_usd == Decimal("1.00")
    assert b.custodia == Decimal(1) + 100 * Decimal("0.000015")
    assert b.inferencia > 0
    assert b.total_agente - b.total_regras == b.inferencia
    assert b.por_consulta_regras < b.por_consulta_agente


def test_tokens_crescem_com_a_resposta() -> None:
    tokens = {o.id: viabilidade.tokens_por_tarefa(o) for o in OFERTAS}
    assert all(t.entrada > 1000 for t in tokens.values())
    assert tokens["rede-expressa"].entrada > tokens["historico-pontualidade"].entrada


@pytest.mark.parametrize("volume", [0, -1])
def test_volume_invalido(volume: int) -> None:
    with pytest.raises(ValueError, match="positivo"):
        viabilidade.simular_seller(ECON, volume)
    with pytest.raises(ValueError, match="positivo"):
        viabilidade.simular_buyer(ECON, volume)


def test_formatacao() -> None:
    assert viabilidade.usd(Decimal("-4.2")) == "-US$ 4,20"
    assert viabilidade.usd(Decimal("1234.5")) == "US$ 1.234,50"
    assert viabilidade.usd(Decimal("-0.0014")) == "-< US$ 0,01"
    assert kpi.brl(Decimal("91.27")) == "R$ 91,27"
    assert Premissa("x", Decimal(1), "u", "hipótese").hipotese


def test_casos_e_atendiveis() -> None:
    casos = kpi.casos()
    assert len(casos) == 70
    atendiveis = [p for p in casos if kpi.atendivel(p)]
    assert len(atendiveis) == 50
    assert all(p.rota in {"SAO-REC", "SAO-MAO"} for p in casos if p not in atendiveis)


def test_agente_bate_a_partida_no_kpi() -> None:
    c = kpi.comparar()
    k = {x.estrategia: x for x in c.kpis}
    partida = k["Partida: menor preço da Rede Econômica"]
    agente = k["Agente (teto 0,05)"]
    expressa = k["Alternativa: expressa mais rápida"]
    assert agente.casos == partida.casos == 50
    assert agente.custo_por_envio_no_prazo < partida.custo_por_envio_no_prazo
    assert agente.custo_por_envio_no_prazo < expressa.custo_por_envio_no_prazo
    assert agente.pct_no_prazo > partida.pct_no_prazo
    assert agente.gasto_usdc <= Decimal("0.05") * agente.casos  # teto por tarefa respeitado
    assert agente.consultas_com_gasto_zero > 0
    assert agente.decisoes_pela_pontualidade > 0
    delta, pct = kpi.variacao(c, partida.estrategia, agente.estrategia)
    assert delta < 0
    assert pct < 0


def test_agente_usa_teto_do_backend() -> None:
    pedido = next(
        p
        for p in kpi.casos()
        if p.rota == "SAO-CWB" and p.tolerancia_brl == 10 and p.prazo_limite.day == 18
    )
    com_005 = kpi.agente(pedido, Decimal("0.05"))
    com_003 = kpi.agente(pedido, Decimal("0.03"))
    sem = kpi.agente(pedido, Decimal(0))
    assert com_005.gasto_usdc == Decimal("0.05")
    assert com_005.envio is not None
    assert com_005.envio.transportadora == "Rodoviário Araucária"
    assert com_003.gasto_usdc == Decimal("0.03")
    assert com_003.bloqueios == 1
    assert com_003.envio is not None
    assert com_003.envio.transportadora == "Transportadora Ipê"
    assert sem.gasto_usdc == 0
    assert sem.envio is None  # teto 0: nada comprado, e o catálogo sozinho não decide


def test_fonte_simulada_fora_de_cobertura_nao_cobra() -> None:
    import asyncio

    from buyer.orcamento import LedgerMemoria

    ledger = LedgerMemoria()
    ledger.abrir_tarefa("t", 50_000)
    fonte = kpi.FonteSimulada("t", ledger)
    r = asyncio.run(
        fonte.comprar_informacao(
            "rede-expressa", {"origem": "SAO", "destino": "REC", "peso_kg": 10, "volume_m3": 0.05}
        )
    )
    assert r.status == "erro"
    assert ledger.saldo("t").confirmado == 0
    assert ledger.saldo("t").reservado == 0


def test_partida_expressa_sem_cobertura_cai_para_economica() -> None:
    pedido = next(p for p in kpi.casos() if p.rota == "SAO-REC")
    r = kpi.partida_expressa_mais_rapida(pedido)
    assert r.envio is not None
    assert r.envio.rede == "rede-economica"
    assert r.gasto_usdc == Decimal("0.04")


def test_cli_grava_relatorios(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--saida", str(tmp_path)]) == 0
    saida = capsys.readouterr().out
    assert "Preço de equilíbrio" in saida
    assert "Agente vs partida" in saida
    for nome in ("viabilidade.md", "kpi.md", "viabilidade.csv", "kpi-casos.csv"):
        assert (tmp_path / nome).stat().st_size > 0
    assert len((tmp_path / "kpi-casos.csv").read_text(encoding="utf-8").splitlines()) == 151


def test_cli_recusa_volume_invalido(tmp_path: Path) -> None:
    assert main(["--volumes", "0", "10", "--saida", str(tmp_path)]) == 2
