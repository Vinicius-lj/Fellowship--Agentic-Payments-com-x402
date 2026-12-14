"""Fonte de dados simulada para testes: responde como o seller e cobra do ledger.

Implementa ``buyer.estrategia.FonteDeInformacao`` sem x402: a mesma resposta JSON das rotas
pagas (mesmos modelos Pydantic) e o mesmo bloqueio por teto do ``LedgerMemoria``.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Final

from buyer.orcamento import LedgerMemoria, SaldoInsuficienteError, nova_reserva_id
from buyer.sessao import ResultadoConsulta
from logistica_core.catalogo import oferta
from seller import dados
from seller.app import catalogo
from seller.config import ConfigSeller
from seller.modelos import CotacaoEconomicaOut, CotacaoExpressaOut, JanelaColeta, PontualidadeOut

PAY_TO_SIMULADO: Final = "0x" + "2" * 40
COLETA: Final = date(2026, 12, 14)


def _dados_oferta(id_oferta: str, parametros: Mapping[str, Any]) -> Any:
    """Mesma resposta JSON das rotas pagas do seller (mesmos modelos Pydantic)."""
    if id_oferta == "historico-pontualidade":
        pt = dados.pontualidade(str(parametros["transportadora"]), str(parametros["rota"]))
        return PontualidadeOut(**_campos(pt)).model_dump(mode="json")
    peso = Decimal(str(parametros["peso_kg"]))
    volume = Decimal(str(parametros["volume_m3"]))
    origem, destino = str(parametros["origem"]), str(parametros["destino"])
    if id_oferta == "rede-economica":
        return [
            CotacaoEconomicaOut(**_campos(c)).model_dump(mode="json")
            for c in dados.cotar_economica(origem, destino, peso, volume)
        ]
    coleta = date.fromisoformat(str(parametros.get("data_coleta", COLETA.isoformat())))
    return [
        CotacaoExpressaOut(
            transportadora=c.transportadora,
            rota=c.rota,
            preco_brl=c.preco_brl,
            janela_coleta=JanelaColeta(inicio=c.janela_coleta_inicio, fim=c.janela_coleta_fim),
            entrega_prevista=c.entrega_prevista,
        ).model_dump(mode="json")
        for c in dados.cotar_expressa(origem, destino, peso, volume, coleta)
    ]


def _campos(obj: Any) -> dict[str, Any]:
    return {k: getattr(obj, k) for k in obj.__slots__}


@dataclass
class FonteSimulada:
    """Implementa ``FonteDeInformacao``: catálogo grátis e compra cobrada do ledger."""

    tarefa_id: str
    ledger: LedgerMemoria
    compras: list[str] = field(default_factory=list)
    bloqueios: int = 0

    async def ler_catalogo(self) -> dict[str, Any]:
        return catalogo(ConfigSeller(pay_to=PAY_TO_SIMULADO))

    async def comprar_informacao(
        self, id_oferta: str, parametros: Mapping[str, Any]
    ) -> ResultadoConsulta:
        o = oferta(id_oferta)
        reserva = nova_reserva_id()
        try:
            self.ledger.reservar(self.tarefa_id, reserva, o.id, o.preco_atomico)
        except SaldoInsuficienteError:
            self.bloqueios += 1
            self.ledger.registrar_bloqueio(self.tarefa_id, o.id, "teto insuficiente (simulado)")
            return ResultadoConsulta("bloqueado", o.id, motivo="teto insuficiente")
        try:
            resposta = _dados_oferta(o.id, parametros)
        except dados.ForaDaCoberturaError as e:
            self.ledger.liberar(self.tarefa_id, reserva)  # seller responde 404 e não liquida
            return ResultadoConsulta("erro", o.id, motivo=str(e))
        self.ledger.confirmar(self.tarefa_id, reserva, "simulada")
        self.compras.append(o.id)
        return ResultadoConsulta("ok", o.id, dados=resposta, valor_usdc=str(o.preco_usdc))
