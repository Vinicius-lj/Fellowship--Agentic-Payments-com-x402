"""Regras do domínio fictício e respostas pagas (com pagamento aceito pelo facilitador falso)."""

from datetime import date, datetime, time
from decimal import Decimal

import pytest

from seller import dados
from tests.conftest import FacilitadorFalso, Pagar


def test_peso_taxavel_usa_cubagem_quando_maior() -> None:
    assert dados.peso_taxavel_kg(Decimal(10), Decimal("0.01")) == Decimal(10)
    assert dados.peso_taxavel_kg(Decimal(10), Decimal("0.1")) == Decimal("30.0")


def test_economica_ordena_por_preco_e_respeita_cobertura() -> None:
    cot = dados.cotar_economica("SAO", "RIO", Decimal(10), Decimal("0.05"))
    assert [c.transportadora for c in cot] == [
        "Transportadora Ipê",
        "Cargas Jequitibá",
        "Rodoviário Araucária",
    ]
    assert [c.preco_brl for c in cot] == sorted(c.preco_brl for c in cot)
    assert cot[0].preco_brl == Decimal("50.85")  # 18 + 0,045*430 + 0,90*15 kg cubados
    assert cot[0].prazo_dias == 3
    # Araucária não atende Manaus.
    mao = dados.cotar_economica("SAO", "MAO", Decimal(1), Decimal("0.001"))
    assert {c.transportadora for c in mao} == {"Transportadora Ipê", "Cargas Jequitibá"}


def test_expressa_tem_janela_e_entrega_em_horario_comercial() -> None:
    cot = dados.cotar_expressa("SAO", "RIO", Decimal(10), Decimal("0.05"), date(2026, 12, 14))
    assert [c.transportadora for c in cot] == ["Expresso Colibri", "Expresso Gavião"]
    colibri = cot[0]
    assert colibri.janela_coleta_inicio == datetime(2026, 12, 14, 8, tzinfo=dados.FUSO_BRT)
    assert colibri.janela_coleta_fim == datetime(2026, 12, 14, 12, tzinfo=dados.FUSO_BRT)
    for c in cot:
        assert time(8) <= c.entrega_prevista.time() <= time(18)
    # Colibri: 12h + 11h de trânsito = 23h -> 10h do dia seguinte.
    # Gavião: 17h + 14h = 7h do dia seguinte, antes da abertura -> 10h do mesmo dia.
    # Empate na entrega: é o caso em que o histórico de pontualidade decide.
    assert colibri.entrega_prevista == datetime(2026, 12, 15, 10, tzinfo=dados.FUSO_BRT)
    assert cot[1].entrega_prevista == colibri.entrega_prevista


def test_horario_comercial_noite_vai_para_dia_seguinte() -> None:
    noite = datetime(2026, 12, 14, 21, tzinfo=dados.FUSO_BRT)
    assert dados._horario_comercial(noite) == datetime(2026, 12, 15, 10, tzinfo=dados.FUSO_BRT)


@pytest.mark.parametrize(("origem", "destino"), [("SAO", "MAO"), ("SAO", "REC"), ("RIO", "SAO")])
def test_expressa_fora_da_cobertura(origem: str, destino: str) -> None:
    with pytest.raises(dados.ForaDaCoberturaError):
        dados.cotar_expressa(origem, destino, Decimal(1), Decimal("0.01"), date(2026, 12, 14))


def test_pontualidade_conhecida_e_desconhecida() -> None:
    p = dados.pontualidade("Expresso Colibri", "SAO-RIO")
    assert (p.pct_no_prazo, p.amostra, p.periodo) == (
        Decimal("96.8"),
        2210,
        dados.PERIODO_PONTUALIDADE,
    )
    with pytest.raises(dados.ForaDaCoberturaError):
        dados.pontualidade("Expresso Gavião", "SAO-MAO")


def test_pontualidade_cobre_exatamente_quem_atende_cada_rota() -> None:
    pares_atendidos = {(t.nome, r) for t in dados.ECONOMICAS for r in t.rotas}
    pares_atendidos |= {(t.nome, r) for t in dados.EXPRESSAS for r in t.rotas}
    assert set(dados.PONTUALIDADE) == pares_atendidos


def test_cobertura_economica_tem_faixa_de_prazo() -> None:
    mao = next(c for c in dados.cobertura_economica() if c["rota"] == "SAO-MAO")
    assert mao["transportadoras"] == ["Transportadora Ipê", "Cargas Jequitibá"]
    assert (mao["prazo_dias_min"], mao["prazo_dias_max"]) == (11, 12)


# --- Rotas pagas com o facilitador falso aceitando o pagamento -----------------------------


def test_economica_paga_entrega_contrato(facilitador: FacilitadorFalso, pagar: Pagar) -> None:
    corpo = {"origem": "SAO", "destino": "RIO", "peso_kg": 10, "volume_m3": 0.05}
    resp = pagar("POST", "/rede-economica/cotacoes", json=corpo)
    assert resp.status_code == 200, resp.text
    assert "payment-response" in resp.headers
    primeira = resp.json()[0]
    assert primeira == {
        "transportadora": "Transportadora Ipê",
        "rota": "SAO-RIO",
        "preco_brl": 50.85,
        "prazo_dias": 3,
    }
    assert len(facilitador.liquidados) == 1


def test_expressa_paga_entrega_janela_e_previsao(pagar: Pagar) -> None:
    corpo = {
        "origem": "SAO",
        "destino": "BHZ",
        "peso_kg": 5,
        "volume_m3": 0.02,
        "data_coleta": "2026-12-14",
    }
    resp = pagar("POST", "/rede-expressa/cotacoes", json=corpo)
    assert resp.status_code == 200, resp.text
    item = resp.json()[0]
    assert set(item) == {"transportadora", "rota", "preco_brl", "janela_coleta", "entrega_prevista"}
    assert item["janela_coleta"] == {
        "inicio": "2026-12-14T13:00:00-03:00",
        "fim": "2026-12-14T17:00:00-03:00",
    }
    assert item["transportadora"] == "Expresso Gavião"  # entrega às 9h, antes da Colibri
    assert item["entrega_prevista"] == "2026-12-15T09:00:00-03:00"


def test_expressa_sem_data_usa_hoje(pagar: Pagar) -> None:
    corpo = {"origem": "SAO", "destino": "RIO", "peso_kg": 1, "volume_m3": 0.01}
    resp = pagar("POST", "/rede-expressa/cotacoes", json=corpo)
    assert resp.status_code == 200
    hoje = datetime.now(dados.FUSO_BRT).date().isoformat()
    assert resp.json()[0]["janela_coleta"]["inicio"].startswith(hoje)


def test_pontualidade_paga(pagar: Pagar) -> None:
    resp = pagar(
        "GET",
        "/historico/pontualidade",
        params={"transportadora": "Expresso Colibri", "rota": "SAO-RIO"},
    )
    assert resp.status_code == 200
    assert resp.json() == {
        "transportadora": "Expresso Colibri",
        "rota": "SAO-RIO",
        "pct_no_prazo": 96.8,
        "periodo": "2026-06-01/2026-11-30",
        "amostra": 2210,
    }


def test_fora_da_cobertura_nao_liquida_pagamento(
    facilitador: FacilitadorFalso, pagar: Pagar
) -> None:
    corpo = {"origem": "SAO", "destino": "MAO", "peso_kg": 1, "volume_m3": 0.01}
    resp = pagar("POST", "/rede-expressa/cotacoes", json=corpo)
    assert resp.status_code == 404
    assert resp.json()["erro"] == "fora_da_cobertura"
    assert facilitador.liquidados == []  # buyer não paga por resposta vazia


def test_pedido_invalido_nao_liquida(facilitador: FacilitadorFalso, pagar: Pagar) -> None:
    corpo = {"origem": "SAO", "destino": "RIO", "peso_kg": -1, "volume_m3": 0.01}
    resp = pagar("POST", "/rede-economica/cotacoes", json=corpo)
    assert resp.status_code == 422
    assert facilitador.liquidados == []
