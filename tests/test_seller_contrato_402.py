"""Contrato x402 das três rotas pagas: 402 com os campos certos e nada entregue sem pagar."""

import base64
import json
from typing import Any
from urllib.parse import urlparse

import pytest
from fastapi.testclient import TestClient

from logistica_core.catalogo import OFERTAS, Oferta
from logistica_core.x402_rede import REDE, USDC_BASE_SEPOLIA
from tests.conftest import PAY_TO_TESTE, FacilitadorFalso

CORPO_COTACAO = {"origem": "SAO", "destino": "RIO", "peso_kg": 10, "volume_m3": 0.05}
PARAMS_PONTUALIDADE = {"transportadora": "Expresso Colibri", "rota": "SAO-RIO"}


def chamar(cliente: TestClient, o: Oferta, headers: dict[str, str] | None = None) -> Any:
    if o.metodo == "POST":
        return cliente.post(o.caminho, json=CORPO_COTACAO, headers=headers)
    return cliente.get(o.caminho, params=PARAMS_PONTUALIDADE, headers=headers)


def decodificar(cabecalho: str) -> dict[str, Any]:
    dados: dict[str, Any] = json.loads(base64.b64decode(cabecalho))
    return dados


@pytest.mark.parametrize("o", OFERTAS, ids=lambda o: o.id)
def test_rota_paga_sem_pagamento_responde_402_com_oferta_do_catalogo(
    cliente: TestClient, facilitador: FacilitadorFalso, o: Oferta
) -> None:
    resp = chamar(cliente, o)

    assert resp.status_code == 402
    assert resp.headers["cache-control"] == "no-store"
    oferta = decodificar(resp.headers["payment-required"])
    assert oferta["x402Version"] == 2
    assert urlparse(oferta["resource"]["url"]).path == o.caminho
    assert oferta["resource"]["description"] == o.descricao
    (req,) = oferta["accepts"]
    assert req["scheme"] == "exact"
    assert req["network"] == REDE == "eip155:84532"
    assert req["asset"] == USDC_BASE_SEPOLIA
    assert req["payTo"] == PAY_TO_TESTE
    assert req["amount"] == str(o.preco_atomico)
    assert req["maxTimeoutSeconds"] > 0
    assert req["extra"] == {"name": "USDC", "version": "2"}
    # Nenhum dado pago vaza no corpo do 402 e o facilitador nem é chamado.
    assert "transportadora" not in resp.text
    assert facilitador.verificados == []


def test_precos_fixados_pelo_desafio() -> None:
    precos = {o.padrao_rota: o.preco_atomico for o in OFERTAS}
    assert precos == {
        "POST /rede-economica/cotacoes": 10_000,
        "POST /rede-expressa/cotacoes": 30_000,
        "GET /historico/pontualidade": 20_000,
    }


@pytest.mark.parametrize("o", OFERTAS, ids=lambda o: o.id)
def test_pagamento_invalido_nao_entrega_recurso(
    cliente: TestClient, facilitador: FacilitadorFalso, o: Oferta
) -> None:
    resp = chamar(cliente, o, headers={"PAYMENT-SIGNATURE": "nao-e-base64-valido"})
    assert resp.status_code == 402
    assert facilitador.liquidados == []


@pytest.mark.parametrize("rota", ["/health", "/catalogo"])
def test_rotas_gratis_nao_pedem_pagamento(cliente: TestClient, rota: str) -> None:
    resp = cliente.get(rota)
    assert resp.status_code == 200
    assert "payment-required" not in resp.headers


def test_catalogo_lista_preco_cobertura_e_atualizacao(cliente: TestClient) -> None:
    cat = cliente.get("/catalogo").json()
    assert cat["rede"] == REDE
    assert cat["ativo"] == USDC_BASE_SEPOLIA
    assert cat["pay_to"] == PAY_TO_TESTE
    por_id = {o["id"]: o for o in cat["ofertas"]}
    assert set(por_id) == {o.id for o in OFERTAS}
    for o in OFERTAS:
        item = por_id[o.id]
        assert item["preco_usdc"] == str(o.preco_usdc)
        assert item["preco_atomico"] == str(o.preco_atomico)
        assert item["caminho"] == o.caminho
        assert item["atualizado_em"] == "2026-12-01"
        assert item["cobertura"]
    rotas_expressa = {c["rota"] for c in por_id["rede-expressa"]["cobertura"]}
    assert "SAO-MAO" not in rotas_expressa  # catálogo grátis já mostra o que a expressa não atende
    # Catálogo não vende o dado pago: nenhum preço de frete nem % de pontualidade.
    assert "preco_brl" not in json.dumps(cat)
    assert "pct_no_prazo" not in json.dumps(cat)
