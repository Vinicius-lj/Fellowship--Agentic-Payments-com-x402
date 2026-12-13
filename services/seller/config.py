"""Configuração do seller a partir do ambiente, com validação estrita.

Só dados públicos: endereço que recebe (``payTo``) e URL do facilitador. O seller não assina
nada, então não existe chave privada a configurar aqui.
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urlparse

from eth_utils.address import is_address, to_checksum_address

from logistica_core.x402_rede import ENDERECO_ZERO, FACILITADOR_PADRAO, REDE


class ConfigInvalidaError(ValueError):
    """Variável de ambiente ausente ou com valor recusado."""


@dataclass(frozen=True, slots=True)
class ConfigSeller:
    pay_to: str
    facilitador_url: str = FACILITADOR_PADRAO
    rede: str = REDE

    def __post_init__(self) -> None:
        if not is_address(self.pay_to) or self.pay_to.lower() == ENDERECO_ZERO:
            raise ConfigInvalidaError("SELLER_PAY_TO_ADDRESS precisa ser um endereço EVM não nulo")
        if self.rede != REDE:
            raise ConfigInvalidaError(f"rede {self.rede!r} recusada: o projeto só opera em {REDE}")
        url = urlparse(self.facilitador_url)
        if url.scheme != "https" or not url.netloc:
            raise ConfigInvalidaError("X402_FACILITATOR_URL precisa ser uma URL https")
        object.__setattr__(self, "pay_to", to_checksum_address(self.pay_to))

    @classmethod
    def do_ambiente(cls, env: Mapping[str, str] | None = None) -> "ConfigSeller":
        env = os.environ if env is None else env
        pay_to = env.get("SELLER_PAY_TO_ADDRESS", "").strip()
        if not pay_to:
            raise ConfigInvalidaError("defina SELLER_PAY_TO_ADDRESS (endereço público que recebe)")
        return cls(
            pay_to=pay_to,
            facilitador_url=env.get("X402_FACILITATOR_URL", FACILITADOR_PADRAO).strip(),
            rede=env.get("X402_NETWORK", REDE).strip(),
        )
