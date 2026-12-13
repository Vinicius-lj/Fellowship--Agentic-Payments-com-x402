"""Contratos HTTP do seller (entrada validada, saída estável para o buyer)."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer

CodigoCidade = Annotated[str, Field(pattern=r"^[A-Z]{3}$", examples=["SAO"])]
CodigoRota = Annotated[str, Field(pattern=r"^[A-Z]{3}-[A-Z]{3}$", examples=["SAO-RIO"])]
# R$ com 2 casas: Decimal internamente, número no JSON.
Reais = Annotated[Decimal, PlainSerializer(float, return_type=float)]


class PedidoCotacao(BaseModel):
    model_config = ConfigDict(extra="forbid")

    origem: CodigoCidade
    destino: CodigoCidade
    peso_kg: Annotated[Decimal, Field(gt=0, le=30_000, examples=[12.5])]
    volume_m3: Annotated[Decimal, Field(gt=0, le=120, examples=[0.08])]


class PedidoCotacaoExpressa(PedidoCotacao):
    data_coleta: date | None = Field(
        default=None, description="Dia da coleta (padrão: hoje, horário de Brasília)."
    )


class CotacaoEconomicaOut(BaseModel):
    transportadora: str
    rota: str
    preco_brl: Reais
    prazo_dias: int


class JanelaColeta(BaseModel):
    inicio: datetime
    fim: datetime


class CotacaoExpressaOut(BaseModel):
    transportadora: str
    rota: str
    preco_brl: Reais
    janela_coleta: JanelaColeta
    entrega_prevista: datetime


class PontualidadeOut(BaseModel):
    transportadora: str
    rota: str
    pct_no_prazo: Annotated[Decimal, PlainSerializer(float, return_type=float)]
    periodo: str
    amostra: int
