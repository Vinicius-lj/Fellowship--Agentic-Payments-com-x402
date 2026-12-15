"""Primeira metade do fluxo x402 do lado do comprador, comum ao ``compra_dev`` e ao buyer.

Faz a chamada sem pagamento e decodifica a oferta ``PAYMENT-REQUIRED`` (x402 v2). Não assina
nada: quem decide se a oferta pode ser paga é a validação de cada cliente.
"""

from dataclasses import dataclass
from typing import Any

import httpx
from x402.http import (
    PAYMENT_REQUIRED_HEADER,
    PAYMENT_RESPONSE_HEADER,
    decode_payment_required_header,
    decode_payment_response_header,
)
from x402.schemas import PaymentRequired


class CompraRecusadaError(RuntimeError):
    """A oferta 402 não pode ser paga: nada foi assinado nem enviado."""


class CompraFalhouError(RuntimeError):
    """O seller recusou o pagamento ou não devolveu o recurso."""


@dataclass(frozen=True, slots=True)
class Requisicao:
    metodo: str
    caminho: str
    json: dict[str, Any] | None = None
    params: dict[str, str] | None = None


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


MAX_MENSAGEM = 200


def motivo_recusa(resp: httpx.Response) -> str:
    """Por que o seller recusou um pagamento já enviado.

    Duas fontes, as duas públicas: o campo ``error`` de um novo ``PAYMENT-REQUIRED`` (a
    verificação falhou, ex.: ``insufficient_funds``) e o ``errorReason``/``errorMessage`` do
    ``PAYMENT-RESPONSE`` (a liquidação no facilitador falhou depois da verificação). Nunca o
    header de pagamento enviado.
    """
    partes = [f"HTTP {resp.status_code}"]
    exigido = resp.headers.get(PAYMENT_REQUIRED_HEADER)
    if resp.status_code == 402 and exigido:
        try:
            erro = getattr(decode_payment_required_header(exigido), "error", None)
        except ValueError:
            erro = None
        if erro:
            partes.append(str(erro))
    liquidacao = resp.headers.get(PAYMENT_RESPONSE_HEADER)
    if liquidacao:
        try:
            r = decode_payment_response_header(liquidacao)
        except ValueError:
            r = None
        if r is not None and not r.success:
            if r.error_reason:
                partes.append(f"liquidação falhou no facilitador: {r.error_reason}")
            if r.error_message and r.error_message != r.error_reason:
                partes.append(r.error_message[:MAX_MENSAGEM])
    return ", ".join(partes)
