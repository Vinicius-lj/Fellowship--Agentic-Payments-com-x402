"""Sessão de uma tarefa: o que a estratégia e as ferramentas do agente podem fazer.

Só duas ações: ler o catálogo (grátis) e comprar uma oferta pelo NOME, com os parâmetros do
pedido de frete. Teto, rede, ativo, destinatário e valor não entram aqui: vêm do backend e
são conferidos pelo WalletGuard dentro do ``Pagador``.
"""

import json
import logging
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

import httpx

from buyer.guarda import CompraBloqueadaError
from buyer.orcamento import Bloqueio, Ledger
from buyer.pagador import CompraConfirmada, Pagador
from logistica_core.catalogo import Oferta, oferta
from logistica_core.cliente_x402 import CompraFalhouError, CompraRecusadaError, Requisicao
from logistica_core.x402_rede import atomico_para_usdc

log = logging.getLogger("buyer.sessao")

CAMPOS_COTACAO = frozenset({"origem", "destino", "peso_kg", "volume_m3"})
CAMPOS_POR_OFERTA: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    # oferta: (obrigatórios, opcionais)
    "rede-economica": (CAMPOS_COTACAO, frozenset()),
    "rede-expressa": (CAMPOS_COTACAO, frozenset({"data_coleta"})),
    "historico-pontualidade": (frozenset({"transportadora", "rota"}), frozenset()),
}


# Códigos públicos de recusa do x402 que valem uma explicação na tela (o resto vai como veio).
DICAS_RECUSA: dict[str, str] = {
    "insufficient_funds": (
        "segundo o facilitador, o saldo on-chain da carteira do buyer na Base Sepolia não cobre "
        "o pagamento; isso é o saldo da carteira, não o teto da tarefa. Confira o endereço em "
        "sepolia.basescan.org e recarregue em faucet.circle.com"
    ),
    "liquidação falhou no facilitador": (
        "o facilitador x402 verificou a assinatura mas não conseguiu enviar a transação "
        "(ex.: o facilitador público sem ETH de gas na Base Sepolia); não é o saldo de USDC da "
        "carteira nem o teto da tarefa. Tente de novo mais tarde"
    ),
}


class ParametrosInvalidosError(ValueError):
    """Oferta desconhecida ou parâmetros fora do contrato da oferta (nada é comprado)."""


@dataclass(frozen=True, slots=True)
class ResultadoConsulta:
    status: Literal["ok", "bloqueado", "erro"]
    oferta: str
    dados: Any = None
    valor_usdc: str | None = None
    transacao: str | None = None
    motivo: str | None = None
    teto_da_tarefa_livre_usdc: str | None = None
    """Em ``erro``: quanto do TETO da tarefa ainda está livre (não é o saldo da carteira).

    Vai para o modelo para ele não confundir a recusa do seller com orçamento esgotado.
    """

    def para_json(self) -> str:
        return json.dumps(
            {k: v for k, v in asdict(self).items() if v is not None},
            ensure_ascii=False,
            default=str,
        )


@dataclass(frozen=True, slots=True)
class Resumo:
    teto_usdc: Decimal
    gasto_usdc: Decimal
    compras: list[CompraConfirmada]
    bloqueios: list[Bloqueio]


def requisicao_para(o: Oferta, parametros: Mapping[str, Any]) -> Requisicao:
    """Monta a requisição HTTP da oferta. Recusa campos fora do contrato."""
    obrigatorios, opcionais = CAMPOS_POR_OFERTA[o.id]
    faltando = obrigatorios - parametros.keys()
    sobrando = parametros.keys() - obrigatorios - opcionais
    if faltando or sobrando:
        raise ParametrosInvalidosError(
            f"parâmetros de {o.id}: faltando {sorted(faltando)}, não permitidos {sorted(sobrando)}"
        )
    if o.id == "historico-pontualidade":
        return Requisicao(o.metodo, o.caminho, params={k: str(v) for k, v in parametros.items()})
    return Requisicao(o.metodo, o.caminho, json=dict(parametros))


@dataclass
class Sessao:
    tarefa_id: str
    http: httpx.AsyncClient
    pagador: Pagador
    ledger: Ledger
    evidencias: Path | None = None
    compras: list[CompraConfirmada] = field(default_factory=list)
    falhas: list[dict[str, str]] = field(default_factory=list)
    """Compras que o seller ou a rede recusaram (não são bloqueios do teto)."""
    _catalogo: dict[str, Any] | None = None

    async def ler_catalogo(self) -> dict[str, Any]:
        if self._catalogo is None:
            resp = await self.http.get("/catalogo")
            resp.raise_for_status()
            self._catalogo = resp.json()
        return self._catalogo

    async def comprar_informacao(
        self, id_oferta: str, parametros: Mapping[str, Any]
    ) -> ResultadoConsulta:
        try:
            o = oferta(id_oferta)
        except KeyError:
            return ResultadoConsulta("erro", id_oferta, motivo="oferta inexistente no catálogo")
        try:
            req = requisicao_para(o, parametros)
            compra, dados = await self.pagador.comprar(self.tarefa_id, o, req)
        except CompraBloqueadaError as e:
            return ResultadoConsulta("bloqueado", o.id, motivo=str(e))
        except (ParametrosInvalidosError, CompraRecusadaError, CompraFalhouError) as e:
            return self._falha(o.id, str(e))
        except httpx.HTTPError as e:
            return self._falha(o.id, f"falha de rede: {type(e).__name__}")
        self.compras.append(compra)
        self._registrar_evidencia(compra)
        return ResultadoConsulta(
            "ok", o.id, dados=dados, valor_usdc=compra.valor_usdc, transacao=compra.transacao
        )

    def _falha(self, id_oferta: str, motivo: str) -> ResultadoConsulta:
        dica = next((d for codigo, d in DICAS_RECUSA.items() if codigo in motivo), None)
        if dica:
            motivo = f"{motivo} ({dica})"
        log.warning(
            "compra falhou tarefa=%s oferta=%s motivo=%s", self.tarefa_id, id_oferta, motivo
        )
        self.falhas.append({"oferta": id_oferta, "motivo": motivo})
        disponivel = atomico_para_usdc(self.ledger.saldo(self.tarefa_id).disponivel)
        return ResultadoConsulta(
            "erro", id_oferta, motivo=motivo, teto_da_tarefa_livre_usdc=str(disponivel)
        )

    def _registrar_evidencia(self, compra: CompraConfirmada) -> None:
        if self.evidencias is None:
            return
        self.evidencias.parent.mkdir(parents=True, exist_ok=True)
        with self.evidencias.open("a", encoding="utf-8") as f:
            f.write(json.dumps(asdict(compra), ensure_ascii=False) + "\n")

    def resumo(self) -> Resumo:
        """Total gasto lido do LEDGER (não do que o modelo diz)."""
        saldo = self.ledger.saldo(self.tarefa_id)
        return Resumo(
            teto_usdc=atomico_para_usdc(saldo.teto),
            gasto_usdc=atomico_para_usdc(saldo.confirmado),
            compras=list(self.compras),
            bloqueios=self.ledger.bloqueios(self.tarefa_id),
        )
