"""Autenticação no facilitador x402 da CDP (Coinbase): um JWT curto por chamada.

Mesmo formato do ``cdp-sdk`` oficial (``cdp/auth/utils/jwt.py``), reimplementado com ``pyjwt``
e ``cryptography``: o ``cdp-sdk`` arrasta dependências de Solana sem wheel Linux ARM64 para o
Python 3.12, o que impede empacotar a Lambda. A chave é Ed25519 (base64 de 64 bytes, formato
atual do portal) ou EC P-256 em PEM (formato antigo).
"""

import base64
import secrets
import time
from collections.abc import Callable
from typing import Final

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519

HOST_CDP: Final = "api.cdp.coinbase.com"
ROTA_X402: Final = "/platform/v2/x402"
URL_FACILITADOR_CDP: Final = f"https://{HOST_CDP}{ROTA_X402}"
VALIDADE_S: Final = 120
CORRELACAO: Final = "sdk_language=python,source=x402,source_version=2.0.0"

ChavePrivada = ec.EllipticCurvePrivateKey | ed25519.Ed25519PrivateKey


class ChaveCdpInvalidaError(ValueError):
    """A API key da CDP não é Ed25519 em base64 nem EC em PEM (o conteúdo nunca é ecoado)."""


def ler_chave(segredo: str) -> ChavePrivada:
    texto = segredo.replace("\\n", "\n").strip()
    if texto.startswith("-----BEGIN"):
        try:
            chave = serialization.load_pem_private_key(texto.encode(), password=None)
        except ValueError:
            raise ChaveCdpInvalidaError("API key da CDP em PEM ilegível") from None
        if isinstance(chave, ec.EllipticCurvePrivateKey):
            return chave
        raise ChaveCdpInvalidaError("API key da CDP em PEM precisa ser EC")
    try:
        bruto = base64.b64decode(texto, validate=True)
    except ValueError:
        raise ChaveCdpInvalidaError("API key da CDP não é base64 nem PEM") from None
    if len(bruto) != 64:
        raise ChaveCdpInvalidaError("API key Ed25519 da CDP precisa ter 64 bytes")
    return ed25519.Ed25519PrivateKey.from_private_bytes(bruto[:32])


def gerar_jwt(chave_id: str, chave: ChavePrivada, metodo: str, caminho: str) -> str:
    algoritmo = "ES256" if isinstance(chave, ec.EllipticCurvePrivateKey) else "EdDSA"
    agora = int(time.time())
    claims = {
        "sub": chave_id,
        "iss": "cdp",
        "iat": agora,
        "nbf": agora,
        "exp": agora + VALIDADE_S,
        "uris": [f"{metodo} {HOST_CDP}{caminho}"],
    }
    cabecalho = {"kid": chave_id, "typ": "JWT", "nonce": secrets.token_hex(8)}
    return jwt.encode(claims, chave, algorithm=algoritmo, headers=cabecalho)


def criar_cabecalhos_cdp(chave_id: str, segredo: str) -> Callable[[], dict[str, dict[str, str]]]:
    """Fábrica de cabeçalhos no formato ``create_headers`` do SDK x402 (um JWT por rota)."""
    chave = ler_chave(segredo)

    def cabecalhos(metodo: str, rota: str) -> dict[str, str]:
        token = gerar_jwt(chave_id, chave, metodo, f"{ROTA_X402}/{rota}")
        return {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Correlation-Context": CORRELACAO,
        }

    def criar() -> dict[str, dict[str, str]]:
        return {
            "verify": cabecalhos("POST", "verify"),
            "settle": cabecalhos("POST", "settle"),
            "supported": cabecalhos("GET", "supported"),
        }

    return criar
