"""Escolha do facilitador do seller: público por URL ou CDP com a chave do Secrets Manager."""

import base64
import json

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from x402 import FacilitatorClient
from x402.http import HTTPFacilitatorClient

from seller.config import ConfigInvalidaError, ConfigSeller
from seller.facilitador import (
    FACILITADOR_CDP,
    credenciais_cdp,
    criar_cliente_cdp,
    criar_facilitador,
)
from tests.conftest import PAY_TO_TESTE

SEGREDO = "logistica-x402/cdp-facilitador"


def _chave_ed25519(k: ed25519.Ed25519PrivateKey | None = None) -> str:
    k = k or ed25519.Ed25519PrivateKey.generate()
    privada = k.private_bytes(
        serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()
    )
    publica = k.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    return base64.b64encode(privada + publica).decode()


def test_sem_segredo_usa_o_facilitador_por_url() -> None:
    def nunca(_: str) -> str:
        raise AssertionError("não deveria ler segredo")

    f = criar_facilitador(ConfigSeller(pay_to=PAY_TO_TESTE), ler_segredo=nunca)
    assert isinstance(f, HTTPFacilitatorClient)
    assert f.url == "https://x402.org/facilitator"


def test_com_segredo_le_a_chave_e_cria_o_cliente_cdp() -> None:
    lidos: list[str] = []
    criados: list[tuple[str, str]] = []

    def ler(segredo_id: str) -> str:
        lidos.append(segredo_id)
        return json.dumps({"api_key_id": " id-1 ", "api_key_secret": "segredo-1"})

    def criar(chave_id: str, chave_secreta: str) -> FacilitatorClient:
        criados.append((chave_id, chave_secreta))
        return HTTPFacilitatorClient({"url": FACILITADOR_CDP})

    config = ConfigSeller(pay_to=PAY_TO_TESTE, cdp_segredo_id=SEGREDO)
    criar_facilitador(config, ler_segredo=ler, criar_cdp=criar)
    assert lidos == [SEGREDO]
    assert criados == [("id-1", "segredo-1")]


@pytest.mark.parametrize(
    "conteudo",
    [
        "não é json",
        "[1, 2]",
        json.dumps({"api_key_secret": "x"}),
        json.dumps({"api_key_id": "id", "api_key_secret": "  "}),
        '{"api_key_id": 1, "api_key_secret": "segredo-real"}',
    ],
)
def test_segredo_invalido_derruba_sem_ecoar_o_conteudo(conteudo: str) -> None:
    with pytest.raises(ConfigInvalidaError) as erro:
        credenciais_cdp(conteudo)
    assert "segredo da CDP" in str(erro.value)
    assert "segredo-real" not in str(erro.value)


def _decodificar(autorizacao: str, publica: object) -> tuple[dict[str, object], dict[str, object]]:
    token = autorizacao.removeprefix("Bearer ")
    cabecalho = jwt.get_unverified_header(token)
    claims = jwt.decode(token, publica, algorithms=[cabecalho["alg"]])  # type: ignore[arg-type]
    return cabecalho, claims


def test_cliente_cdp_assina_um_jwt_por_rota_no_formato_da_cdp() -> None:
    k = ed25519.Ed25519PrivateKey.generate()
    cliente = criar_cliente_cdp("id-teste", _chave_ed25519(k))
    assert isinstance(cliente, HTTPFacilitatorClient)
    assert cliente.url == FACILITADOR_CDP == "https://api.cdp.coinbase.com/platform/v2/x402"
    provedor = cliente._auth_provider
    assert provedor is not None
    h = provedor.get_auth_headers()
    for rota, metodo, cab in [("verify", "POST", h.verify), ("settle", "POST", h.settle)]:
        cabecalho, claims = _decodificar(cab["Authorization"], k.public_key())
        assert cabecalho["alg"] == "EdDSA"
        assert cabecalho["kid"] == "id-teste"
        assert claims["sub"] == "id-teste"
        assert claims["iss"] == "cdp"
        assert claims["uris"] == [f"{metodo} api.cdp.coinbase.com/platform/v2/x402/{rota}"]
        assert claims["exp"] == claims["iat"] + 120  # type: ignore[operator]
    _, claims = _decodificar(h.supported["Authorization"], k.public_key())
    assert claims["uris"] == ["GET api.cdp.coinbase.com/platform/v2/x402/supported"]


def test_cliente_cdp_aceita_chave_ec_em_pem() -> None:
    k = ec.generate_private_key(ec.SECP256R1())
    pem = k.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption(),
    ).decode()
    # O portal entrega o PEM com "\n" literais quando copiado de JSON.
    cliente = criar_cliente_cdp("id-ec", pem.replace("\n", "\\n"))
    provedor = cliente._auth_provider  # type: ignore[attr-defined]
    cabecalho, _ = _decodificar(provedor.get_auth_headers().settle["Authorization"], k.public_key())
    assert cabecalho["alg"] == "ES256"


@pytest.mark.parametrize(
    "chave",
    [
        "não-é-base64!",
        base64.b64encode(b"curta").decode(),
        "-----BEGIN LIXO-----\nnao-e-chave\n-----END LIXO-----",
    ],
)
def test_chave_cdp_ilegivel_derruba_sem_ecoar(chave: str) -> None:
    with pytest.raises(ConfigInvalidaError, match="API key") as erro:
        criar_cliente_cdp("id", chave)
    assert chave not in str(erro.value)


def test_pem_que_nao_e_ec_e_recusado() -> None:
    k = ed25519.Ed25519PrivateKey.generate()
    pem = k.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    with pytest.raises(ConfigInvalidaError, match="precisa ser EC"):
        criar_cliente_cdp("id", pem)


def test_config_le_o_segredo_do_ambiente() -> None:
    env = {"SELLER_PAY_TO_ADDRESS": PAY_TO_TESTE, "X402_CDP_SECRET_ID": f" {SEGREDO} "}
    assert ConfigSeller.do_ambiente(env).cdp_segredo_id == SEGREDO
    vazio = {"SELLER_PAY_TO_ADDRESS": PAY_TO_TESTE, "X402_CDP_SECRET_ID": ""}
    sem = ConfigSeller.do_ambiente(vazio)
    assert sem.cdp_segredo_id is None
    with pytest.raises(ConfigInvalidaError, match="X402_CDP_SECRET_ID"):
        ConfigSeller(pay_to=PAY_TO_TESTE, cdp_segredo_id="nome com espaço")
