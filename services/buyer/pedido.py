"""Pedido de frete estruturado (o que o usuário quer), sem nada de orçamento."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Final

FUSO_BRT: Final = timezone(timedelta(hours=-3), "BRT")
FIM_EXPEDIENTE: Final = time(18, 0)
"""Entregas da Rede Econômica contam como feitas até 18h do dia previsto."""


@dataclass(frozen=True, slots=True)
class Pedido:
    origem: str
    destino: str
    peso_kg: Decimal
    volume_m3: Decimal
    prazo_limite: datetime
    """Entrega até este instante (com fuso)."""
    data_coleta: date
    tolerancia_brl: Decimal = Decimal(0)
    """Quanto o usuário aceita pagar a mais (R$) por melhor pontualidade."""

    def __post_init__(self) -> None:
        if self.prazo_limite.tzinfo is None:
            object.__setattr__(self, "prazo_limite", self.prazo_limite.replace(tzinfo=FUSO_BRT))
        if self.tolerancia_brl < 0:
            raise ValueError("tolerância não pode ser negativa")

    @property
    def rota(self) -> str:
        return f"{self.origem}-{self.destino}"

    def parametros_cotacao(self) -> dict[str, object]:
        return {
            "origem": self.origem,
            "destino": self.destino,
            "peso_kg": float(self.peso_kg),
            "volume_m3": float(self.volume_m3),
        }

    def entrega_economica(self, prazo_dias: int) -> datetime:
        dia = self.data_coleta + timedelta(days=prazo_dias)
        return datetime.combine(dia, FIM_EXPEDIENTE, tzinfo=FUSO_BRT)
