"""WalletGuard: a última barreira antes de qualquer assinatura.

Valida a oferta 402 contra o que SÓ o backend conhece (rede e ativo fixados no código,
allowlist de destinatários da configuração, preço do catálogo) e reserva o valor no ledger.
Se qualquer passo falha, registra o bloqueio e levanta ``CompraBloqueadaError``: nada é
assinado nem enviado. O modelo não fornece nenhum desses valores; ele só nomeia a oferta.
"""

import logging
from collections.abc import Iterable
from dataclasses import dataclass

from eth_utils.address import is_address, to_checksum_address
from x402.schemas import PaymentRequired, PaymentRequirements

from buyer.orcamento import Ledger, SaldoInsuficienteError, nova_reserva_id
from logistica_core.catalogo import Oferta
from logistica_core.cliente_x402 import CompraRecusadaError
from logistica_core.x402_rede import ENDERECO_ZERO, ESQUEMA, REDE, USDC_BASE_SEPOLIA

log = logging.getLogger("buyer.guarda")


class CompraBloqueadaError(CompraRecusadaError):
    """O WalletGuard recusou a compra antes da assinatura."""


@dataclass(frozen=True, slots=True)
class Autorizacao:
    """Requisito aprovado e a reserva que o cobre. Só isto segue para a assinatura."""

    tarefa_id: str
    reserva_id: str
    oferta: str
    requisito: PaymentRequirements
    valor: int


def _problemas(req: PaymentRequirements, oferta: Oferta, permitidos: frozenset[str]) -> list[str]:
    problemas = []
    if req.scheme != ESQUEMA:
        problemas.append(f"esquema {req.scheme}")
    if req.network != REDE:
        problemas.append(f"rede {req.network}")
    if req.asset.lower() != USDC_BASE_SEPOLIA.lower():
        problemas.append(f"ativo {req.asset}")
    if req.pay_to.lower() not in permitidos:
        problemas.append(f"destinatário {req.pay_to} fora da allowlist")
    if req.amount != str(oferta.preco_atomico):
        problemas.append(f"valor {req.amount} != preço do catálogo {oferta.preco_atomico}")
    return problemas


class WalletGuard:
    def __init__(self, ledger: Ledger, pay_to_permitidos: Iterable[str]) -> None:
        permitidos = set()
        for endereco in pay_to_permitidos:
            if not is_address(endereco) or endereco.lower() == ENDERECO_ZERO:
                raise ValueError(f"destinatário inválido na allowlist: {endereco!r}")
            permitidos.add(to_checksum_address(endereco).lower())
        if not permitidos:
            raise ValueError("allowlist de destinatários vazia: nenhuma compra seria possível")
        self._ledger = ledger
        self._permitidos = frozenset(permitidos)

    def _bloquear(self, tarefa_id: str, oferta: Oferta, motivo: str) -> CompraBloqueadaError:
        self._ledger.registrar_bloqueio(tarefa_id, oferta.id, motivo)
        log.warning("compra bloqueada tarefa=%s oferta=%s motivo=%s", tarefa_id, oferta.id, motivo)
        return CompraBloqueadaError(motivo)

    def autorizar(self, tarefa_id: str, oferta: Oferta, pr: PaymentRequired) -> Autorizacao:
        """Escolhe o requisito válido e reserva o valor. Levanta ``CompraBloqueadaError``."""
        escolhido: PaymentRequirements | None = None
        motivos: list[str] = []
        for req in pr.accepts:
            problemas = _problemas(req, oferta, self._permitidos)
            if not problemas:
                escolhido = req
                break
            motivos.append(", ".join(problemas))
        if escolhido is None:
            raise self._bloquear(
                tarefa_id, oferta, "oferta 402 recusada: " + ("; ".join(motivos) or "vazia")
            )

        valor = oferta.preco_atomico
        reserva_id = nova_reserva_id()
        try:
            self._ledger.reservar(tarefa_id, reserva_id, oferta.id, valor)
        except SaldoInsuficienteError:
            saldo = self._ledger.saldo(tarefa_id)
            motivo = (
                "compras desativadas (teto 0)"
                if saldo.teto == 0
                else f"teto insuficiente: disponível {saldo.disponivel} < preço {valor} "
                f"(teto {saldo.teto}, confirmado {saldo.confirmado}, reservado {saldo.reservado})"
            )
            raise self._bloquear(tarefa_id, oferta, motivo) from None
        log.info(
            "compra autorizada tarefa=%s oferta=%s valor=%s reserva=%s",
            tarefa_id,
            oferta.id,
            valor,
            reserva_id,
        )
        return Autorizacao(tarefa_id, reserva_id, oferta.id, escolhido, valor)
