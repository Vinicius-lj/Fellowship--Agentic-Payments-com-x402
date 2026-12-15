"""Compra x402 de uma oferta: 402 -> WalletGuard (valida + reserva) -> assina -> confirma.

A reserva sempre termina: confirmada com o hash da transação quando o seller liquida, ou
liberada em qualquer falha depois da autorização. Logs só com ids, valores e hash.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx
from x402 import x402Client
from x402.http import (
    PAYMENT_RESPONSE_HEADER,
    PAYMENT_SIGNATURE_HEADER,
    decode_payment_response_header,
    encode_payment_signature_header,
)
from x402.mechanisms.evm import ClientEvmSigner
from x402.mechanisms.evm.exact import ExactEvmScheme
from x402.schemas import PaymentRequired

from buyer.guarda import WalletGuard
from buyer.orcamento import Ledger
from logistica_core.catalogo import Oferta
from logistica_core.cliente_x402 import CompraFalhouError, Requisicao, motivo_recusa, oferta_402
from logistica_core.x402_rede import REDE, atomico_para_usdc

log = logging.getLogger("buyer.pagador")

EXPLORADOR_TX = "https://sepolia.basescan.org/tx/"


@dataclass(frozen=True, slots=True)
class CompraConfirmada:
    quando: str
    tarefa_id: str
    oferta: str
    valor_usdc: str
    rede: str
    pay_to: str
    pagador: str
    transacao: str
    explorador: str


class Pagador:
    def __init__(
        self,
        http: httpx.AsyncClient,
        guarda: WalletGuard,
        ledger: Ledger,
        signer: ClientEvmSigner,
    ) -> None:
        self._http = http
        self._guarda = guarda
        self._ledger = ledger
        self._signer = signer

    def _cliente_x402(self) -> x402Client:
        cliente = x402Client()
        cliente.register(REDE, ExactEvmScheme(self._signer))
        return cliente

    async def comprar(
        self, tarefa_id: str, oferta: Oferta, req: Requisicao
    ) -> tuple[CompraConfirmada, Any]:
        """Compra a oferta. ``CompraBloqueadaError`` se o guard recusar (nada assinado)."""
        pr = await oferta_402(self._http, req)
        aut = self._guarda.autorizar(tarefa_id, oferta, pr)
        try:
            # Só o requisito aprovado chega ao SDK: ele não tem como escolher outro.
            aprovado = PaymentRequired(
                x402_version=2, resource=pr.resource, accepts=[aut.requisito]
            )
            payload = await self._cliente_x402().create_payment_payload(aprovado)
            resp = await self._http.request(
                req.metodo,
                req.caminho,
                json=req.json,
                params=req.params,
                headers={PAYMENT_SIGNATURE_HEADER: encode_payment_signature_header(payload)},
            )
            cabecalho = resp.headers.get(PAYMENT_RESPONSE_HEADER)
            if resp.status_code != 200 or not cabecalho:
                raise CompraFalhouError(
                    f"pagamento não aceito em {req.caminho}: {motivo_recusa(resp)}"
                    f" (carteira pagadora {self._signer.address})"
                )
            liquidacao = decode_payment_response_header(cabecalho)
            if not liquidacao.success or not liquidacao.transaction:
                raise CompraFalhouError(f"liquidação falhou: {liquidacao.error_reason}")
            corpo = resp.json()
        except BaseException:
            self._ledger.liberar(tarefa_id, aut.reserva_id)
            log.warning(
                "reserva liberada tarefa=%s oferta=%s reserva=%s",
                tarefa_id,
                oferta.id,
                aut.reserva_id,
            )
            raise
        self._ledger.confirmar(tarefa_id, aut.reserva_id, liquidacao.transaction)
        log.info(
            "compra confirmada tarefa=%s oferta=%s valor=%s tx=%s",
            tarefa_id,
            oferta.id,
            aut.valor,
            liquidacao.transaction,
        )
        compra = CompraConfirmada(
            quando=datetime.now(UTC).isoformat(timespec="seconds"),
            tarefa_id=tarefa_id,
            oferta=oferta.id,
            valor_usdc=str(atomico_para_usdc(aut.valor)),
            rede=aut.requisito.network,
            pay_to=aut.requisito.pay_to,
            pagador=liquidacao.payer or self._signer.address,
            transacao=liquidacao.transaction,
            explorador=EXPLORADOR_TX + liquidacao.transaction,
        )
        return compra, corpo
