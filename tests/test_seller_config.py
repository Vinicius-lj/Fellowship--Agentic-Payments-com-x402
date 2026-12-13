import pytest
from fastapi import FastAPI

from logistica_core.x402_rede import FACILITADOR_PADRAO
from seller import __main__ as seller_main
from seller.app import criar_app_do_ambiente
from seller.config import ConfigInvalidaError, ConfigSeller

ENDERECO = "0x2222222222222222222222222222222222222222"


def test_le_ambiente_com_padroes() -> None:
    cfg = ConfigSeller.do_ambiente({"SELLER_PAY_TO_ADDRESS": ENDERECO.lower()})
    assert cfg.pay_to == ENDERECO
    assert cfg.facilitador_url == FACILITADOR_PADRAO
    assert cfg.rede == "eip155:84532"


@pytest.mark.parametrize(
    ("env", "mensagem"),
    [
        ({}, "defina SELLER_PAY_TO_ADDRESS"),
        ({"SELLER_PAY_TO_ADDRESS": "0x123"}, "endereço EVM"),
        ({"SELLER_PAY_TO_ADDRESS": "0x" + "0" * 40}, "endereço EVM"),
        ({"SELLER_PAY_TO_ADDRESS": ENDERECO, "X402_NETWORK": "eip155:8453"}, "só opera"),
        (
            {"SELLER_PAY_TO_ADDRESS": ENDERECO, "X402_FACILITATOR_URL": "http://x402.org"},
            "https",
        ),
    ],
)
def test_recusa_config_invalida(env: dict[str, str], mensagem: str) -> None:
    with pytest.raises(ConfigInvalidaError, match=mensagem):
        ConfigSeller.do_ambiente(env)


def test_fabrica_do_ambiente_nao_chama_rede_ao_montar(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SELLER_PAY_TO_ADDRESS", ENDERECO)
    assert isinstance(criar_app_do_ambiente(), FastAPI)


def test_main_sobe_uvicorn_so_em_localhost(monkeypatch: pytest.MonkeyPatch) -> None:
    chamadas: list[tuple[str, int]] = []
    monkeypatch.setenv("SELLER_PAY_TO_ADDRESS", ENDERECO)
    monkeypatch.setattr("uvicorn.run", lambda _app, host, port: chamadas.append((host, port)))
    seller_main.main(["--porta", "8123"])
    assert chamadas == [("127.0.0.1", 8123)]
