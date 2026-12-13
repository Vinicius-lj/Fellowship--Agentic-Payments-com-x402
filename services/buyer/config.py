"""Configuração do backend do buyer. Nada aqui vem do chat nem do modelo.

- Teto por tarefa: ``--teto`` na CLI ou ``BUDGET_DEFAULT_USDC`` (padrão 0,05; 0 desativa compras;
  máximo ``TETO_MAXIMO_USDC`` para pegar erro de digitação).
- Allowlist de destinatários: ``BUYER_PAY_TO_PERMITIDOS`` (vírgulas). Em desenvolvimento local,
  cai para ``SELLER_PAY_TO_ADDRESS``. NUNCA vem do ``/catalogo``: o seller não pode se autorizar.
- Chave: só o id/ARN da chave KMS (``BUYER_KMS_KEY_ARN``), nunca a chave.
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Final

from logistica_core.x402_rede import usdc_para_atomico

TETO_PADRAO_USDC: Final = Decimal("0.05")
TETO_MAXIMO_USDC: Final = Decimal("1.00")


class ConfigBuyerInvalidaError(ValueError):
    """Configuração ausente ou recusada."""


def teto_atomico(valor: str | Decimal) -> int:
    """Valida o teto em USDC e converte para unidades atômicas."""
    try:
        teto = Decimal(valor)
    except InvalidOperation:
        raise ConfigBuyerInvalidaError(f"teto inválido: {valor!r}") from None
    if not teto.is_finite() or teto < 0 or teto > TETO_MAXIMO_USDC:
        raise ConfigBuyerInvalidaError(f"teto precisa estar entre 0 e {TETO_MAXIMO_USDC} USDC")
    try:
        return usdc_para_atomico(teto)
    except ValueError as e:
        raise ConfigBuyerInvalidaError(str(e)) from None


@dataclass(frozen=True, slots=True)
class ConfigBuyer:
    pay_to_permitidos: tuple[str, ...]
    teto_padrao_usdc: Decimal = TETO_PADRAO_USDC
    kms_key_id: str | None = None
    tabela_ledger: str | None = None

    @classmethod
    def do_ambiente(cls, env: Mapping[str, str] | None = None) -> "ConfigBuyer":
        env = os.environ if env is None else env
        brutos = env.get("BUYER_PAY_TO_PERMITIDOS") or env.get("SELLER_PAY_TO_ADDRESS") or ""
        permitidos = tuple(p.strip() for p in brutos.split(",") if p.strip())
        teto = env.get("BUDGET_DEFAULT_USDC", str(TETO_PADRAO_USDC)).strip()
        teto_atomico(teto)  # valida já na carga
        return cls(
            pay_to_permitidos=permitidos,
            teto_padrao_usdc=Decimal(teto),
            kms_key_id=env.get("BUYER_KMS_KEY_ARN", "").strip() or None,
            tabela_ledger=env.get("BUYER_LEDGER_TABLE", "").strip() or None,
        )
