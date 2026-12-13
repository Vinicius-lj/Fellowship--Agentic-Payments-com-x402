"""Constantes de rede x402 fixadas pelo projeto.

Nada aqui vem de variável de ambiente nem de entrada do usuário: rede e ativo são parte do
contrato e qualquer valor diferente é tratado como erro (seller) ou bloqueio (buyer).
"""

from decimal import Decimal
from typing import Final

REDE: Final = "eip155:84532"
"""Base Sepolia em formato CAIP-2. Único destino de pagamentos reais."""

USDC_BASE_SEPOLIA: Final = "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
"""Contrato do USDC de teste da Circle na Base Sepolia."""

USDC_DECIMAIS: Final = 6

ESQUEMA: Final = "exact"

FACILITADOR_PADRAO: Final = "https://x402.org/facilitator"
"""Facilitador público e gratuito de testnet."""

ENDERECO_ZERO: Final = "0x0000000000000000000000000000000000000000"


def usdc_para_atomico(valor: Decimal) -> int:
    """Converte USDC (ex.: ``Decimal("0.01")``) para unidades atômicas (6 casas)."""
    atomico = valor.scaleb(USDC_DECIMAIS)
    if atomico != atomico.to_integral_value():
        raise ValueError(f"valor {valor} tem mais de {USDC_DECIMAIS} casas decimais")
    return int(atomico)


def atomico_para_usdc(valor: int) -> Decimal:
    """Converte unidades atômicas para USDC."""
    return Decimal(valor) / Decimal(10**USDC_DECIMAIS)
