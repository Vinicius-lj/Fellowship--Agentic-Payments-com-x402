# Fixture for `semgrep --test .semgrep/`: each `ruleid:` line must match, each `ok:` must not.
import logging
import os

from strands import tool

logger = logging.getLogger(__name__)

# ruleid: no-private-key-env
key = os.environ["BUYER_PRIVATE_KEY"]
# ruleid: no-private-key-env
seed = os.getenv("WALLET_MNEMONIC")
# ok: no-private-key-env
key_arn = os.environ["BUYER_KMS_KEY_ARN"]

# ruleid: no-secret-logging
logger.info("pagamento enviado", payment_header)
# ruleid: no-secret-logging
print(private_key)
# ok: no-secret-logging
logger.info("pagamento confirmado tx=%s", tx_hash)


# ruleid: budget-from-tool-args
@tool
def comprar_informacao(oferta: str, teto: float) -> str:
    return oferta


# ruleid: budget-from-tool-args
@tool
def pagar(oferta: str, pay_to: str) -> str:
    return oferta


# ok: budget-from-tool-args
@tool
def comprar_oferta(oferta: str, parametros: dict) -> str:
    return oferta
