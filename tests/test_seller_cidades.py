"""Cidades e rotas acrescentadas (Fortaleza e outras), sem mexer nos dados já registrados.

Os dados novos são de exemplo e fictícios. As 7 rotas originais sustentam os testes, os cenários na
AWS, o KPI e as evidências do README: o primeiro bloco trava os seus valores.
"""

import asyncio
from datetime import date, datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from buyer.estrategia import decidir
from buyer.orcamento import LedgerMemoria
from buyer.pedido import FUSO_BRT, Pedido
from logistica_core.x402_rede import atomico_para_usdc, usdc_para_atomico
from seller import dados
from tests.conftest import FacilitadorFalso, Pagar
from tests.fonte_simulada import COLETA, FonteSimulada

ROTAS_NOVAS = {
    "SAO-FOR",
    "SAO-SSA",
    "SAO-BSB",
    "SAO-FLN",
    "RIO-FOR",
    "RIO-SSA",
    "REC-FOR",
    "FOR-REC",
    "BHZ-BSB",
    "CWB-POA",
    "CWB-FLN",
}

# --- Dados originais intactos --------------------------------------------------------------

DISTANCIAS_ORIGINAIS = {
    "SAO-RIO": 430,
    "SAO-BHZ": 590,
    "SAO-CWB": 410,
    "SAO-POA": 1120,
    "SAO-REC": 2660,
    "SAO-MAO": 3880,
    "RIO-BHZ": 440,
}

COBERTURA_ORIGINAL = {
    "Transportadora Ipê": set(DISTANCIAS_ORIGINAIS),
    "Rodoviário Araucária": {"SAO-RIO", "SAO-BHZ", "SAO-CWB", "SAO-POA", "RIO-BHZ"},
    "Cargas Jequitibá": {"SAO-RIO", "SAO-BHZ", "SAO-REC", "SAO-MAO", "RIO-BHZ"},
    "Expresso Colibri": {"SAO-RIO", "SAO-BHZ", "SAO-CWB", "SAO-POA", "RIO-BHZ"},
    "Expresso Gavião": {"SAO-RIO", "SAO-BHZ", "SAO-CWB"},
}

PONTUALIDADE_ORIGINAL = {
    ("Transportadora Ipê", "SAO-RIO"): ("91.2", 1240),
    ("Transportadora Ipê", "SAO-BHZ"): ("88.5", 860),
    ("Transportadora Ipê", "SAO-CWB"): ("90.1", 702),
    ("Transportadora Ipê", "SAO-POA"): ("84.7", 455),
    ("Transportadora Ipê", "SAO-REC"): ("79.3", 318),
    ("Transportadora Ipê", "SAO-MAO"): ("71.8", 142),
    ("Transportadora Ipê", "RIO-BHZ"): ("89.9", 377),
    ("Rodoviário Araucária", "SAO-RIO"): ("82.4", 990),
    ("Rodoviário Araucária", "SAO-BHZ"): ("85.0", 640),
    ("Rodoviário Araucária", "SAO-CWB"): ("93.6", 1105),
    ("Rodoviário Araucária", "SAO-POA"): ("92.2", 820),
    ("Rodoviário Araucária", "RIO-BHZ"): ("80.8", 298),
    ("Cargas Jequitibá", "SAO-RIO"): ("76.5", 1530),
    ("Cargas Jequitibá", "SAO-BHZ"): ("78.9", 1010),
    ("Cargas Jequitibá", "SAO-REC"): ("83.1", 540),
    ("Cargas Jequitibá", "SAO-MAO"): ("81.4", 260),
    ("Cargas Jequitibá", "RIO-BHZ"): ("77.2", 415),
    ("Expresso Colibri", "SAO-RIO"): ("96.8", 2210),
    ("Expresso Colibri", "SAO-BHZ"): ("95.1", 1320),
    ("Expresso Colibri", "SAO-CWB"): ("97.4", 1180),
    ("Expresso Colibri", "SAO-POA"): ("93.9", 610),
    ("Expresso Colibri", "RIO-BHZ"): ("94.6", 480),
    ("Expresso Gavião", "SAO-RIO"): ("89.7", 1870),
    ("Expresso Gavião", "SAO-BHZ"): ("91.8", 940),
    ("Expresso Gavião", "SAO-CWB"): ("90.5", 1015),
}


def test_rotas_originais_intactas() -> None:
    assert set(DISTANCIAS_ORIGINAIS) == dados.ROTAS_ORIGINAIS
    assert {r: dados.ROTAS[r].distancia_km for r in dados.ROTAS_ORIGINAIS} == DISTANCIAS_ORIGINAIS
    # As originais continuam as primeiras do catálogo, na mesma ordem.
    assert list(dados.ROTAS)[:7] == list(DISTANCIAS_ORIGINAIS)
    assert "RIO-SAO" not in dados.ROTAS  # cenário "fora da cobertura" dos testes do buyer


def test_cobertura_original_intacta() -> None:
    atual = {t.nome: set(t.rotas) & dados.ROTAS_ORIGINAIS for t in dados.ECONOMICAS}
    atual |= {t.nome: set(t.rotas) & dados.ROTAS_ORIGINAIS for t in dados.EXPRESSAS}
    assert atual == COBERTURA_ORIGINAL


def test_pontualidade_original_intacta() -> None:
    originais = {k: v for k, v in dados.PONTUALIDADE.items() if k[1] in dados.ROTAS_ORIGINAIS}
    assert originais == {k: (Decimal(p), a) for k, (p, a) in PONTUALIDADE_ORIGINAL.items()}


def test_cotacoes_das_evidencias_nao_mudam() -> None:
    """SAO → CWB, 10 kg, 0,05 m³: valores do README e dos cenários na AWS."""
    econ = dados.cotar_economica("SAO", "CWB", Decimal(10), Decimal("0.05"))
    assert [(c.transportadora, c.preco_brl) for c in econ] == [
        ("Transportadora Ipê", Decimal("49.95")),
        ("Rodoviário Araucária", Decimal("52.40")),
    ]
    expr = dados.cotar_expressa("SAO", "CWB", Decimal(10), Decimal("0.05"), date(2026, 12, 14))
    assert expr[0].transportadora == "Expresso Colibri"
    assert expr[0].preco_brl == Decimal("105.90")


# --- Cidades e rotas novas -----------------------------------------------------------------


def test_fortaleza_e_novas_cidades_no_catalogo(cliente: TestClient) -> None:
    assert dados.CIDADES["FOR"] == "Fortaleza/CE"
    assert {"SSA", "BSB", "FLN"} <= set(dados.CIDADES)
    cat = cliente.get("/catalogo").json()
    assert cat["cidades"]["FOR"] == "Fortaleza/CE"
    ids = {r["id"] for r in cat["rotas"]}
    assert ids >= ROTAS_NOVAS
    assert set(dados.ROTAS) == dados.ROTAS_ORIGINAIS | ROTAS_NOVAS


def test_toda_rota_liga_cidades_cadastradas_e_toda_cidade_tem_rota() -> None:
    usadas = set()
    for r in dados.ROTAS.values():
        assert r.origem in dados.CIDADES
        assert r.destino in dados.CIDADES
        assert r.origem != r.destino
        assert r.distancia_km > 0
        usadas |= {r.origem, r.destino}
    assert usadas == set(dados.CIDADES)


@pytest.mark.parametrize("rota_id", sorted(ROTAS_NOVAS))
def test_rota_nova_tem_economica_e_pontualidade(rota_id: str) -> None:
    origem, destino = rota_id.split("-")
    cot = dados.cotar_economica(origem, destino, Decimal(10), Decimal("0.05"))
    assert len(cot) >= 2  # sempre há com quem comparar
    for c in cot:
        assert c.rota == rota_id
        assert c.preco_brl > 0
        assert c.prazo_dias > 0
        p = dados.pontualidade(c.transportadora, rota_id)
        assert Decimal(60) < p.pct_no_prazo < Decimal(100)
        assert p.amostra > 0


def test_sao_para_fortaleza() -> None:
    cot = dados.cotar_economica("SAO", "FOR", Decimal(10), Decimal("0.05"))
    assert [(c.transportadora, c.preco_brl, c.prazo_dias) for c in cot] == [
        ("Transportadora Ipê", Decimal("166.95"), 9),
        ("Cargas Jequitibá", Decimal("181.25"), 10),
    ]
    with pytest.raises(dados.ForaDaCoberturaError):  # longa distância: só Rede Econômica
        dados.cotar_expressa("SAO", "FOR", Decimal(10), Decimal("0.05"), date(2026, 12, 14))


@pytest.mark.parametrize(("origem", "destino"), [("REC", "FOR"), ("FOR", "REC")])
def test_recife_fortaleza_tem_expressa_nos_dois_sentidos(origem: str, destino: str) -> None:
    cot = dados.cotar_expressa(origem, destino, Decimal(10), Decimal("0.05"), date(2026, 12, 14))
    assert [c.transportadora for c in cot] == ["Expresso Colibri"]
    assert cot[0].preco_brl == Decimal("141.00")
    assert cot[0].entrega_prevista == datetime(2026, 12, 15, 10, tzinfo=dados.FUSO_BRT)


def test_cobertura_do_catalogo_inclui_rotas_novas() -> None:
    econ = {c["rota"] for c in dados.cobertura_economica()}
    expr = {c["rota"] for c in dados.cobertura_expressa()}
    assert econ >= ROTAS_NOVAS
    assert {"REC-FOR", "FOR-REC", "SAO-BSB", "SAO-FLN", "CWB-FLN"} <= expr
    assert not {"SAO-FOR", "RIO-FOR", "SAO-SSA", "RIO-SSA"} & expr


# --- Rotas pagas e buyer nas rotas novas ---------------------------------------------------


def test_economica_paga_sao_fortaleza(facilitador: FacilitadorFalso, pagar: Pagar) -> None:
    corpo = {"origem": "SAO", "destino": "FOR", "peso_kg": 10, "volume_m3": 0.05}
    resp = pagar("POST", "/rede-economica/cotacoes", json=corpo)
    assert resp.status_code == 200, resp.text
    assert resp.json()[0] == {
        "transportadora": "Transportadora Ipê",
        "rota": "SAO-FOR",
        "preco_brl": 166.95,
        "prazo_dias": 9,
    }
    assert len(facilitador.liquidados) == 1


def test_expressa_fora_da_cobertura_em_fortaleza_nao_liquida(
    facilitador: FacilitadorFalso, pagar: Pagar
) -> None:
    corpo = {"origem": "SAO", "destino": "FOR", "peso_kg": 10, "volume_m3": 0.05}
    resp = pagar("POST", "/rede-expressa/cotacoes", json=corpo)
    assert resp.status_code == 404
    assert facilitador.liquidados == []


def test_pontualidade_paga_rota_nova(pagar: Pagar) -> None:
    resp = pagar(
        "GET",
        "/historico/pontualidade",
        params={"transportadora": "Cargas Jequitibá", "rota": "SAO-FOR"},
    )
    assert resp.status_code == 200
    assert resp.json()["pct_no_prazo"] == 82.7


def _decidir(
    origem: str, destino: str, prazo: str, tolerancia: str
) -> tuple[str | None, Decimal, list[str]]:
    ledger = LedgerMemoria()
    ledger.abrir_tarefa("t", usdc_para_atomico(Decimal("0.05")))
    fonte = FonteSimulada("t", ledger)
    pedido = Pedido(
        origem,
        destino,
        Decimal(10),
        Decimal("0.05"),
        datetime.fromisoformat(prazo).replace(tzinfo=FUSO_BRT),
        COLETA,
        Decimal(tolerancia),
    )
    d = asyncio.run(decidir(pedido, fonte))
    gasto = atomico_para_usdc(ledger.saldo("t").confirmado)
    return (d.escolha.transportadora if d.escolha else None), gasto, fonte.compras


def test_buyer_sao_fortaleza_fora_da_tolerancia_fica_com_a_mais_barata() -> None:
    # Diferença R$ 14,30 > tolerância R$ 10: não compra pontualidade.
    assert _decidir("SAO", "FOR", "2026-12-28T18:00", "10") == (
        "Transportadora Ipê",
        Decimal("0.01"),
        ["rede-economica"],
    )


def test_buyer_sao_fortaleza_pontualidade_muda_a_escolha() -> None:
    escolha, gasto, compras = _decidir("SAO", "FOR", "2026-12-28T18:00", "20")
    assert escolha == "Cargas Jequitibá"  # 82,7% vs 74,6% da Ipê, R$ 14,30 a mais
    assert gasto == Decimal("0.05")
    assert compras.count("historico-pontualidade") == 2


def test_buyer_recife_fortaleza_amanha_catalogo_basta() -> None:
    assert _decidir("REC", "FOR", "2026-12-15T18:00", "0") == ("Expresso Colibri", Decimal(0), [])


def test_buyer_sao_fortaleza_prazo_curto_ninguem_atende() -> None:
    assert _decidir("SAO", "FOR", "2026-12-17T18:00", "20") == (None, Decimal(0), [])


def test_viabilidade_usa_catalogo_das_rotas_originais() -> None:
    from econ.viabilidade import catalogo_de_referencia

    cat = catalogo_de_referencia()
    assert {r["id"] for r in cat["rotas"]} == dados.ROTAS_ORIGINAIS
    assert "FOR" not in cat["cidades"]
    for o in cat["ofertas"]:
        assert {c["rota"] for c in o["cobertura"]} <= dados.ROTAS_ORIGINAIS
