"""Fluxo de compra x402 com checagem antes de assinar.

1. Requisição sem pagamento -> espera HTTP 402 com ``PAYMENT-REQUIRED``.
2. Valida esquema, rede, ativo, destinatário e valor contra o catálogo. Falhou: nada é assinado.
3. Assina (EIP-3009 via SDK x402) e reenvia com ``PAYMENT-SIGNATURE``.
4. Lê ``PAYMENT-RESPONSE`` (hash da transação) e devolve o resultado.
"""

import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from eth_account.signers.local import LocalAccount
from x402 import x402Client
from x402.http import (
    PAYMENT_REQUIRED_HEADER,
    PAYMENT_RESPONSE_HEADER,
    decode_payment_required_header,
    decode_payment_response_header,
    encode_payment_signature_header,
)
from x402.http.constants import PAYMENT_SIGNATURE_HEADER
from x402.mechanisms.evm import EthAccountSigner
from x402.mechanisms.evm.exact import ExactEvmScheme
from x402.schemas import PaymentRequired, PaymentRequirements

from logistica_core.catalogo import Oferta
from logistica_core.x402_rede import ESQUEMA, REDE, USDC_BASE_SEPOLIA, atomico_para_usdc

EXPLORADOR_TX = "https://sepolia.basescan.org/tx/"


class CompraRecusadaError(RuntimeError):
    """A oferta 402 não bate com o catálogo: nada foi assinado nem enviado."""


class CompraFalhouError(RuntimeError):
    """O seller recusou o pagamento ou não devolveu o recurso."""


@dataclass(frozen=True, slots=True)
class Requisicao:
    metodo: str
    caminho: str
    json: dict[str, Any] | None = None
    params: dict[str, str] | None = None


@dataclass(frozen=True, slots=True)
class ResultadoCompra:
    quando: str
    oferta: str
    caminho: str
    valor_usdc: str
    rede: str
    pay_to: str
    pagador: str
    transacao: str
    explorador: str


async def oferta_402(http: httpx.AsyncClient, req: Requisicao) -> PaymentRequired:
    """Faz a chamada sem pagamento e decodifica a oferta 402."""
    resp = await http.request(req.metodo, req.caminho, json=req.json, params=req.params)
    if resp.status_code != 402:
        raise CompraFalhouError(f"esperava HTTP 402 em {req.caminho}, veio {resp.status_code}")
    cabecalho = resp.headers.get(PAYMENT_REQUIRED_HEADER)
    if not cabecalho:
        raise CompraFalhouError(f"402 sem cabeçalho {PAYMENT_REQUIRED_HEADER}")
    decodificado = decode_payment_required_header(cabecalho)
    if not isinstance(decodificado, PaymentRequired):
        raise CompraRecusadaError("seller respondeu x402 v1; o projeto só aceita v2")
    return decodificado


def validar_oferta(
    pr: PaymentRequired, oferta: Oferta, pay_to_esperado: str
) -> PaymentRequirements:
    """Escolhe o único requisito aceitável ou recusa. Roda ANTES de qualquer assinatura."""
    motivos: list[str] = []
    for req in pr.accepts:
        problemas = []
        if req.scheme != ESQUEMA:
            problemas.append(f"esquema {req.scheme}")
        if req.network != REDE:
            problemas.append(f"rede {req.network}")
        if req.asset.lower() != USDC_BASE_SEPOLIA.lower():
            problemas.append(f"ativo {req.asset}")
        if req.pay_to.lower() != pay_to_esperado.lower():
            problemas.append(f"destinatário {req.pay_to}")
        if req.amount != str(oferta.preco_atomico):
            problemas.append(f"valor {req.amount} != {oferta.preco_atomico}")
        if not problemas:
            return req
        motivos.append(", ".join(problemas))
    raise CompraRecusadaError(f"nenhum requisito aceitável para {oferta.id}: {'; '.join(motivos)}")


def cliente_x402(conta: LocalAccount) -> x402Client:
    cliente = x402Client()
    cliente.register(REDE, ExactEvmScheme(EthAccountSigner(conta)))
    return cliente


async def comprar(
    http: httpx.AsyncClient,
    oferta: Oferta,
    req: Requisicao,
    conta: LocalAccount,
    pay_to_esperado: str,
) -> tuple[ResultadoCompra, Any]:
    """Compra uma oferta. Devolve o registro da compra e o corpo JSON entregue pelo seller."""
    pr = await oferta_402(http, req)
    escolhido = validar_oferta(pr, oferta, pay_to_esperado)
    # Só o requisito validado segue para o SDK: ele não pode escolher outro.
    somente_escolhido = PaymentRequired(x402_version=2, resource=pr.resource, accepts=[escolhido])
    payload = await cliente_x402(conta).create_payment_payload(somente_escolhido)
    resp = await http.request(
        req.metodo,
        req.caminho,
        json=req.json,
        params=req.params,
        headers={PAYMENT_SIGNATURE_HEADER: encode_payment_signature_header(payload)},
    )
    cabecalho = resp.headers.get(PAYMENT_RESPONSE_HEADER)
    if resp.status_code != 200 or not cabecalho:
        raise CompraFalhouError(f"pagamento não aceito em {req.caminho}: HTTP {resp.status_code}")
    liquidacao = decode_payment_response_header(cabecalho)
    if not liquidacao.success:
        raise CompraFalhouError(f"liquidação falhou: {liquidacao.error_reason}")
    resultado = ResultadoCompra(
        quando=datetime.now(UTC).isoformat(timespec="seconds"),
        oferta=oferta.id,
        caminho=req.caminho,
        valor_usdc=str(atomico_para_usdc(int(escolhido.amount))),
        rede=escolhido.network,
        pay_to=escolhido.pay_to,
        pagador=liquidacao.payer or conta.address,
        transacao=liquidacao.transaction,
        explorador=EXPLORADOR_TX + liquidacao.transaction,
    )
    return resultado, resp.json()


def registrar_evidencia(resultado: ResultadoCompra, arquivo: Path) -> None:
    """Acrescenta a compra (só dados públicos) a um JSONL de evidências."""
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    with arquivo.open("a", encoding="utf-8") as f:
        f.write(json.dumps(asdict(resultado), ensure_ascii=False) + "\n")
