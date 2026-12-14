"""Cliente de desenvolvimento: compra ponta a ponta (assinatura real, facilitador falso)
e bloqueio ANTES da assinatura quando o 402 não bate com o catálogo."""

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from eth_account.signers.local import LocalAccount
from fastapi import FastAPI
from x402.schemas import PaymentRequired, PaymentRequirements

from compra_dev import __main__ as cli
from compra_dev import compra
from logistica_core.catalogo import oferta
from logistica_core.x402_rede import REDE, USDC_BASE_SEPOLIA
from tests.conftest import PAY_TO_TESTE, TX_FALSA, FacilitadorFalso

ECONOMICA = oferta("rede-economica")
REQ_ECONOMICA = compra.Requisicao(
    "POST",
    ECONOMICA.caminho,
    json={"origem": "SAO", "destino": "RIO", "peso_kg": 10, "volume_m3": 0.05},
)


def http_para(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://seller")


def test_compra_ponta_a_ponta(
    app: FastAPI, facilitador: FacilitadorFalso, conta: LocalAccount
) -> None:
    async def rodar() -> tuple[compra.ResultadoCompra, Any]:
        async with http_para(app) as http:
            return await compra.comprar(http, ECONOMICA, REQ_ECONOMICA, conta, PAY_TO_TESTE)

    resultado, corpo = asyncio.run(rodar())

    assert resultado.transacao == TX_FALSA
    assert resultado.explorador.endswith(TX_FALSA)
    assert resultado.valor_usdc == "0.01"
    assert resultado.rede == REDE
    assert resultado.pagador == conta.address
    assert corpo[0]["transportadora"] == "Transportadora Ipê"
    # O que foi assinado é exatamente o que o catálogo diz: destinatário e valor.
    ((payload, _),) = facilitador.liquidados
    autorizacao = payload.payload["authorization"]
    assert autorizacao["to"].lower() == PAY_TO_TESTE.lower()
    assert autorizacao["value"] == "10000"
    assert autorizacao["from"] == conta.address


def requisito(**mudancas: str) -> PaymentRequirements:
    base = PaymentRequirements(
        scheme="exact",
        network=REDE,
        asset=USDC_BASE_SEPOLIA,
        amount="10000",
        pay_to=PAY_TO_TESTE,
        max_timeout_seconds=120,
    )
    return base.model_copy(update=mudancas)


def test_validar_aceita_oferta_do_catalogo() -> None:
    pr = PaymentRequired(accepts=[requisito()])
    assert compra.validar_oferta(pr, ECONOMICA, PAY_TO_TESTE).amount == "10000"


@pytest.mark.parametrize(
    ("mudanca", "motivo"),
    [
        ({"network": "eip155:8453"}, "rede"),
        ({"asset": "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"}, "ativo"),
        ({"pay_to": "0x9999999999999999999999999999999999999999"}, "destinatário"),
        ({"amount": "30000"}, "valor"),
        ({"scheme": "upto"}, "esquema"),
    ],
)
def test_validar_recusa_divergencia(mudanca: dict[str, str], motivo: str) -> None:
    pr = PaymentRequired(accepts=[requisito(**mudanca)])
    with pytest.raises(compra.CompraRecusadaError, match=motivo):
        compra.validar_oferta(pr, ECONOMICA, PAY_TO_TESTE)


def test_bloqueia_antes_de_assinar_quando_destinatario_diverge(
    app: FastAPI,
    facilitador: FacilitadorFalso,
    conta: LocalAccount,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def nao_assine(_: LocalAccount) -> None:
        raise AssertionError("não poderia chegar à assinatura")

    monkeypatch.setattr(compra, "cliente_x402", nao_assine)
    outro = "0x9999999999999999999999999999999999999999"

    async def rodar() -> None:
        async with http_para(app) as http:
            await compra.comprar(http, ECONOMICA, REQ_ECONOMICA, conta, outro)

    with pytest.raises(compra.CompraRecusadaError):
        asyncio.run(rodar())
    assert facilitador.verificados == []


def test_rota_gratis_nao_e_tratada_como_oferta(app: FastAPI) -> None:
    async def rodar() -> None:
        async with http_para(app) as http:
            await compra.oferta_402(http, compra.Requisicao("GET", "/health"))

    with pytest.raises(compra.CompraFalhouError, match="esperava HTTP 402"):
        asyncio.run(rodar())


def test_pagamento_recusado_pelo_facilitador(
    app: FastAPI, facilitador: FacilitadorFalso, conta: LocalAccount
) -> None:
    facilitador.valido = False

    async def rodar() -> None:
        async with http_para(app) as http:
            await compra.comprar(http, ECONOMICA, REQ_ECONOMICA, conta, PAY_TO_TESTE)

    with pytest.raises(compra.CompraFalhouError, match=r"pagamento não aceito.*invalid_signature"):
        asyncio.run(rodar())
    assert facilitador.liquidados == []


def test_registrar_evidencia_acrescenta_jsonl(tmp_path: Path) -> None:
    arquivo = tmp_path / "evid" / "compras.jsonl"
    r = compra.ResultadoCompra("t", "rede-economica", "/x", "0.01", REDE, "0xa", "0xb", "0xc", "u")
    compra.registrar_evidencia(r, arquivo)
    compra.registrar_evidencia(r, arquivo)
    linhas = arquivo.read_text(encoding="utf-8").splitlines()
    assert len(linhas) == 2
    assert json.loads(linhas[0])["transacao"] == "0xc"


# --- CLI ---------------------------------------------------------------------------------


def rodar_cli(app: FastAPI, argv: list[str]) -> int:
    args = cli.parser().parse_args(argv)
    return asyncio.run(cli.executar(args, httpx.ASGITransport(app=app)))


def test_cli_ofertas_mostra_402_das_tres_rotas(
    app: FastAPI, capsys: pytest.CaptureFixture[str]
) -> None:
    assert rodar_cli(app, ["--seller", "http://seller", "ofertas"]) == 0
    linhas = [json.loads(linha) for linha in capsys.readouterr().out.splitlines()]
    assert {(x["rota"], x["amount"]) for x in linhas} == {
        ("POST /rede-economica/cotacoes", "10000"),
        ("POST /rede-expressa/cotacoes", "30000"),
        ("GET /historico/pontualidade", "20000"),
    }
    assert all(x["status"] == 402 and x["network"] == REDE for x in linhas)


@pytest.mark.parametrize("id_oferta", ["rede-economica", "rede-expressa", "historico-pontualidade"])
def test_cli_compra_com_carteira_efemera(
    app: FastAPI,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    id_oferta: str,
) -> None:
    monkeypatch.setattr("builtins.input", lambda _prompt: "")
    evid = tmp_path / "compras.jsonl"
    argv = ["--seller", "http://seller", "comprar", id_oferta, "--evidencias", str(evid)]
    argv += ["--data-coleta", "2026-12-14"]
    assert rodar_cli(app, argv) == 0
    saida = capsys.readouterr().out
    assert "Carteira efêmera" in saida
    assert TX_FALSA in saida
    assert json.loads(evid.read_text(encoding="utf-8"))["oferta"] == id_oferta


def test_cli_main_traduz_bloqueio_e_falha(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def recusa(*_: Any) -> int:
        raise compra.CompraRecusadaError("valor diverge")

    async def falha(*_: Any) -> int:
        raise compra.CompraFalhouError("seller fora")

    monkeypatch.setattr(cli, "executar", recusa)
    assert cli.main(["ofertas"]) == 2
    assert "BLOQUEADO antes de assinar" in capsys.readouterr().err
    monkeypatch.setattr(cli, "executar", falha)
    assert cli.main(["ofertas"]) == 1
