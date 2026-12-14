"""Primeira metade do fluxo x402 do lado do comprador, comum ao ``compra_dev`` e ao buyer.

Faz a chamada sem pagamento e decodifica a oferta ``PAYMENT-REQUIRED`` (x402 v2). Não assina
nada: quem decide se a oferta pode ser paga é a validação de cada cliente.
"""

from dataclasses import dataclass
from typing import Any

import httpx
from x402.http import PAYMENT_REQUIRED_HEADER, decode_payment_required_header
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


def motivo_recusa(resp: httpx.Response) -> str:
    """Por que o seller recusou um pagamento já enviado (campo ``error`` do novo 402).

    Só o código público do erro (ex.: ``insufficient_funds``); nunca o header de pagamento.
    """
    base = f"HTTP {resp.status_code}"
    cabecalho = resp.headers.get(PAYMENT_REQUIRED_HEADER)
    if resp.status_code != 402 or not cabecalho:
        return base
    try:
        decodificado = decode_payment_required_header(cabecalho)
    except ValueError:
        return base
    erro = getattr(decodificado, "error", None)
    return f"{base}, {erro}" if erro else base
