"""CLI e configuração do buyer: teto só pelo backend, erros traduzidos, saída com o total."""

import asyncio
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from buyer import __main__ as cli
from buyer import agente
from buyer.config import ConfigBuyer, ConfigBuyerInvalidaError, teto_atomico
from buyer.orcamento import LedgerDynamo, LedgerMemoria
from tests.conftest import PAY_TO_TESTE, TX_FALSA
from tests.kms_falso import KmsFalso, signer_falso

OUTRO = "0x2222222222222222222222222222222222222222"
BASE = ["pedir", "--seller", "http://seller", "--origem", "SAO", "--destino", "CWB"]
BASE += ["--prazo", "2026-12-18T12:00", "--data-coleta", "2026-12-14", "--tolerancia-brl", "10"]


def rodar(app: FastAPI, argv: list[str], env: dict[str, str] | None = None) -> int:
    args = cli.parser().parse_args(argv)
    config = ConfigBuyer.do_ambiente(
        env if env is not None else {"SELLER_PAY_TO_ADDRESS": PAY_TO_TESTE}
    )
    return asyncio.run(cli.cmd_pedir(args, config, signer_falso(), httpx.ASGITransport(app=app)))


def test_pedir_modo_regras(
    app: FastAPI, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    evid = tmp_path / "e.jsonl"
    assert rodar(app, [*BASE, "--teto", "0.05", "--evidencias", str(evid)]) == 0
    saida = capsys.readouterr().out
    assert "Escolha: Rodoviário Araucária" in saida
    assert "Total gasto: 0.05 USDC de teste (teto da tarefa 0.05)" in saida
    assert TX_FALSA in saida


def test_pedir_teto_003_mostra_bloqueio(
    app: FastAPI, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = [*BASE, "--teto", "0.03", "--evidencias", str(tmp_path / "e.jsonl")]
    assert rodar(app, argv) == 0
    saida = capsys.readouterr().out
    assert "Total gasto: 0.03" in saida
    assert "BLOQUEADO historico-pontualidade: teto insuficiente" in saida


def test_teto_padrao_vem_do_ambiente(
    app: FastAPI, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = {"SELLER_PAY_TO_ADDRESS": PAY_TO_TESTE, "BUDGET_DEFAULT_USDC": "0"}
    assert rodar(app, [*BASE, "--evidencias", str(tmp_path / "e.jsonl")], env) == 0
    assert "compras desativadas" in capsys.readouterr().out


def test_modo_agente_usa_o_texto(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    recebido: list[str] = []

    async def falso(_ag: Any, texto: str) -> str:
        recebido.append(texto)
        return "Escolha do agente"

    monkeypatch.setattr(agente, "executar_agente", falso)
    monkeypatch.setattr(agente, "criar_agente", lambda s: object())
    argv = ["pedir", "--seller", "http://seller", "--modo", "agente", "SAO", "para", "CWB"]
    assert rodar(app, argv) == 0
    assert "Escolha do agente" in capsys.readouterr().out
    assert recebido[0].startswith("Pedido: SAO para CWB")
    assert "data_coleta=" in recebido[0]


def test_modo_regras_exige_dados(app: FastAPI) -> None:
    with pytest.raises(ConfigBuyerInvalidaError, match="--origem"):
        rodar(app, ["pedir", "--seller", "http://seller"])


def test_sem_allowlist_nao_roda(app: FastAPI) -> None:
    with pytest.raises(ConfigBuyerInvalidaError, match="BUYER_PAY_TO_PERMITIDOS"):
        rodar(app, BASE, env={})


@pytest.mark.parametrize("valor", ["-0.01", "1.01", "abc", "0.0000001", "NaN"])
def test_teto_invalido(valor: str) -> None:
    with pytest.raises(ConfigBuyerInvalidaError):
        teto_atomico(valor)


def test_config_do_ambiente() -> None:
    c = ConfigBuyer.do_ambiente(
        {
            "BUYER_PAY_TO_PERMITIDOS": f"{PAY_TO_TESTE}, {OUTRO}",
            "SELLER_PAY_TO_ADDRESS": "0x3333333333333333333333333333333333333333",
            "BUDGET_DEFAULT_USDC": "0.10",
            "BUYER_KMS_KEY_ARN": "arn:aws:kms:us-east-1:123456789012:key/x",
            "BUYER_LEDGER_TABLE": "ledger",
        }
    )
    assert c.pay_to_permitidos == (PAY_TO_TESTE, OUTRO)
    assert c.teto_padrao_usdc == Decimal("0.10")
    assert c.kms_key_id is not None
    assert c.tabela_ledger == "ledger"
    with pytest.raises(ConfigBuyerInvalidaError):
        ConfigBuyer.do_ambiente({"BUDGET_DEFAULT_USDC": "5"})


def test_criar_ledger(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    config = ConfigBuyer.do_ambiente({"BUYER_LEDGER_TABLE": "ledger"})
    args = cli.parser().parse_args(["pedir"])
    assert isinstance(cli.criar_ledger(args, config), LedgerMemoria)
    args = cli.parser().parse_args(["pedir", "--ledger", "dynamodb"])
    assert isinstance(cli.criar_ledger(args, config), LedgerDynamo)
    with pytest.raises(ConfigBuyerInvalidaError, match="BUYER_LEDGER_TABLE"):
        cli.criar_ledger(args, ConfigBuyer.do_ambiente({}))


def test_main_endereco_e_erros(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    falso = KmsFalso()
    monkeypatch.setattr("buyer.__main__.boto3.client", lambda _svc: falso)
    monkeypatch.delenv("BUYER_KMS_KEY_ARN", raising=False)
    assert cli.main(["endereco", "--kms-key-id", "alias/buyer"]) == 0
    assert falso.endereco in capsys.readouterr().out

    assert cli.main(["endereco"]) == 2
    assert "BUYER_KMS_KEY_ARN" in capsys.readouterr().err


def test_main_pedir_traduz_falhas(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "signer_kms", lambda _k: signer_falso())

    async def cai(*_: Any) -> int:
        raise httpx.ConnectError("seller fora")

    monkeypatch.setattr(cli, "cmd_pedir", cai)
    assert cli.main(["pedir"]) == 1
    assert "Falha ao falar com o seller" in capsys.readouterr().err


def test_signer_efemero(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("builtins.input", lambda *_: "")
    signer = cli.signer_efemero()
    assert signer.address in capsys.readouterr().out
