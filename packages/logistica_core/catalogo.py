"""Ofertas pagas da trilha Logística: o contrato comum entre seller e buyer.

O seller monta as rotas x402 a partir daqui; o buyer (Fase 3) usa o mesmo preço para
validar o 402 antes de assinar (``valor == preço do catálogo``). Preços em USDC de teste;
preços de frete (R$) nunca aparecem neste módulo.
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import Final, Literal

from logistica_core.x402_rede import usdc_para_atomico

IdOferta = Literal["rede-economica", "rede-expressa", "historico-pontualidade"]


@dataclass(frozen=True, slots=True)
class Oferta:
    """Uma rota paga do seller."""

    id: IdOferta
    metodo: Literal["GET", "POST"]
    caminho: str
    preco_usdc: Decimal
    fornecedor: str
    descricao: str

    @property
    def padrao_rota(self) -> str:
        """Chave no formato do ``RoutesConfig`` do x402 (``"POST /caminho"``)."""
        return f"{self.metodo} {self.caminho}"

    @property
    def preco_atomico(self) -> int:
        """Preço em unidades atômicas de USDC (6 casas), como aparece no 402."""
        return usdc_para_atomico(self.preco_usdc)


OFERTAS: Final[tuple[Oferta, ...]] = (
    Oferta(
        id="rede-economica",
        metodo="POST",
        caminho="/rede-economica/cotacoes",
        preco_usdc=Decimal("0.01"),
        fornecedor="Rede Econômica",
        descricao="Cotações por rota, peso e volume: preço (R$) e prazo em dias.",
    ),
    Oferta(
        id="rede-expressa",
        metodo="POST",
        caminho="/rede-expressa/cotacoes",
        preco_usdc=Decimal("0.03"),
        fornecedor="Rede Expressa",
        descricao="Cotações com janela de coleta e data/hora prevista de entrega.",
    ),
    Oferta(
        id="historico-pontualidade",
        metodo="GET",
        caminho="/historico/pontualidade",
        preco_usdc=Decimal("0.02"),
        fornecedor="Histórico de Pontualidade",
        descricao="% de entregas no prazo por transportadora e rota, com período e amostra.",
    ),
)


def oferta(id_oferta: str) -> Oferta:
    """Busca uma oferta pelo id. ``KeyError`` se não existir."""
    for item in OFERTAS:
        if item.id == id_oferta:
            return item
    raise KeyError(id_oferta)
