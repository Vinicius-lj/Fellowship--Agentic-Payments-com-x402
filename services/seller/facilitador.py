"""Qual facilitador x402 o seller usa: o público (x402.org) ou o da CDP (Coinbase).

O da CDP exige uma API key. Ela fica no AWS Secrets Manager; o ambiente só traz o nome do
segredo (``X402_CDP_SECRET_ID``, que não é segredo). A chave é lida uma vez, mantida só em
memória e usada para assinar um JWT curto por chamada de verify/settle (``seller.cdp_auth``).
Nunca vai para variável de ambiente, log ou mensagem de erro.
"""

import json
from collections.abc import Callable
from typing import Final

from x402 import FacilitatorClient
from x402.http import FacilitatorConfig, HTTPFacilitatorClient

from seller.cdp_auth import URL_FACILITADOR_CDP, ChaveCdpInvalidaError, criar_cabecalhos_cdp
from seller.config import ConfigInvalidaError, ConfigSeller

FACILITADOR_CDP: Final = URL_FACILITADOR_CDP

LerSegredo = Callable[[str], str]
CriarCdp = Callable[[str, str], FacilitatorClient]


def ler_segredo_aws(segredo_id: str) -> str:  # pragma: no cover - chamada real à AWS
    import boto3

    resposta = boto3.client("secretsmanager").get_secret_value(SecretId=segredo_id)
    return resposta["SecretString"]


def criar_cliente_cdp(api_key_id: str, api_key_secret: str) -> FacilitatorClient:
    try:
        cabecalhos = criar_cabecalhos_cdp(api_key_id, api_key_secret)
    except ChaveCdpInvalidaError as e:
        raise ConfigInvalidaError(str(e)) from None
    return HTTPFacilitatorClient({"url": FACILITADOR_CDP, "create_headers": cabecalhos})


def credenciais_cdp(segredo: str) -> tuple[str, str]:
    """Extrai ``api_key_id`` e ``api_key_secret`` do JSON do segredo, sem ecoar o conteúdo."""
    try:
        dados = json.loads(segredo)
    except ValueError:
        raise ConfigInvalidaError("segredo da CDP não é JSON válido") from None
    if not isinstance(dados, dict):
        raise ConfigInvalidaError("segredo da CDP precisa ser um objeto JSON")
    chave_id = dados.get("api_key_id")
    chave_secreta = dados.get("api_key_secret")
    if not isinstance(chave_id, str) or not chave_id.strip():
        raise ConfigInvalidaError("segredo da CDP sem api_key_id")
    if not isinstance(chave_secreta, str) or not chave_secreta.strip():
        raise ConfigInvalidaError("segredo da CDP sem api_key_secret")
    return chave_id.strip(), chave_secreta.strip()


def criar_facilitador(
    config: ConfigSeller,
    ler_segredo: LerSegredo = ler_segredo_aws,
    criar_cdp: CriarCdp = criar_cliente_cdp,
) -> FacilitatorClient:
    """Facilitador público por URL, ou o da CDP autenticado quando há segredo configurado.

    No modo CDP, segredo ausente ou inválido derruba a inicialização: o SDK da CDP cairia
    em silêncio para chamadas sem autenticação, que o facilitador recusa.
    """
    if config.cdp_segredo_id is None:
        return HTTPFacilitatorClient(FacilitatorConfig(url=config.facilitador_url))
    chave_id, chave_secreta = credenciais_cdp(ler_segredo(config.cdp_segredo_id))
    return criar_cdp(chave_id, chave_secreta)
