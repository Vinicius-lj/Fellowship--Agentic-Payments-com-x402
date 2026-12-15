from decimal import Decimal

import pytest

from logistica_core.catalogo import oferta
from logistica_core.x402_rede import atomico_para_usdc, usdc_para_atomico


def test_conversao_usdc_ida_e_volta() -> None:
    assert usdc_para_atomico(Decimal("0.03")) == 30_000
    assert atomico_para_usdc(20_000) == Decimal("0.02")


def test_conversao_recusa_mais_de_seis_casas() -> None:
    with pytest.raises(ValueError, match="casas decimais"):
        usdc_para_atomico(Decimal("0.0000001"))


def test_oferta_por_id() -> None:
    assert oferta("rede-expressa").caminho == "/rede-expressa/cotacoes"
    with pytest.raises(KeyError):
        oferta("risco-de-carga")


def test_saida_utf8_reconfigura_fluxos_de_texto(monkeypatch: pytest.MonkeyPatch) -> None:
    import io
    import sys

    from logistica_core.terminal import saida_utf8

    falso = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", falso)
    saida_utf8()
    assert falso.encoding == "utf-8"


def test_motivo_recusa_sem_cabecalho_ou_invalido() -> None:
    import httpx

    from logistica_core.cliente_x402 import motivo_recusa

    assert motivo_recusa(httpx.Response(500)) == "HTTP 500"
    assert motivo_recusa(httpx.Response(402)) == "HTTP 402"
    ruim = httpx.Response(402, headers={"payment-required": "nao-e-base64"})
    assert motivo_recusa(ruim) == "HTTP 402"


def test_motivo_recusa_le_a_falha_de_liquidacao() -> None:
    import httpx
    from x402.http import encode_payment_response_header
    from x402.schemas import SettleResponse

    from logistica_core.cliente_x402 import motivo_recusa

    falha = SettleResponse(
        success=False,
        error_reason="transaction_failed",
        error_message="x" * 500,
        transaction="",
        network="eip155:84532",
    )
    resp = httpx.Response(402, headers={"payment-response": encode_payment_response_header(falha)})
    motivo = motivo_recusa(resp)
    assert motivo.startswith("HTTP 402, liquidação falhou no facilitador: transaction_failed, ")
    assert len(motivo) < 300
    ok = SettleResponse(success=True, transaction="0xabc", network="eip155:84532")
    sucesso = httpx.Response(402, headers={"payment-response": encode_payment_response_header(ok)})
    assert motivo_recusa(sucesso) == "HTTP 402"
    assert motivo_recusa(httpx.Response(402, headers={"payment-response": "ruim"})) == "HTTP 402"
