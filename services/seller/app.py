"""App FastAPI do seller: catálogo grátis + três rotas pagas via middleware x402 (v2)."""

import logging
from datetime import datetime
from typing import Annotated, Any

from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse
from x402 import FacilitatorClient, x402ResourceServer
from x402.http import FacilitatorConfig, HTTPFacilitatorClient, PaymentOption, RouteConfig
from x402.http.middleware.fastapi import PaymentMiddlewareASGI
from x402.mechanisms.evm.exact import register_exact_evm_server
from x402.schemas.hooks import SettleResultContext

from logistica_core.catalogo import OFERTAS, Oferta
from logistica_core.x402_rede import ESQUEMA, REDE, USDC_BASE_SEPOLIA
from seller import dados
from seller.config import ConfigSeller
from seller.modelos import (
    CodigoRota,
    CotacaoEconomicaOut,
    CotacaoExpressaOut,
    JanelaColeta,
    PedidoCotacao,
    PedidoCotacaoExpressa,
    PontualidadeOut,
)

log = logging.getLogger("seller")

TEMPO_MAXIMO_PAGAMENTO_S = 120


def rotas_x402(config: ConfigSeller) -> dict[str, RouteConfig]:
    """Uma entrada por oferta do catálogo: preço fixo em USDC, rede e ``payTo`` do config."""
    return {
        o.padrao_rota: RouteConfig(
            accepts=PaymentOption(
                scheme=ESQUEMA,
                pay_to=config.pay_to,
                price=f"${o.preco_usdc}",
                network=config.rede,
                max_timeout_seconds=TEMPO_MAXIMO_PAGAMENTO_S,
            ),
            description=o.descricao,
            mime_type="application/json",
        )
        for o in OFERTAS
    }


def _cobertura(o: Oferta) -> list[dict[str, object]]:
    match o.id:
        case "rede-economica":
            return dados.cobertura_economica()
        case "rede-expressa":
            return dados.cobertura_expressa()
        case "historico-pontualidade":
            return dados.cobertura_pontualidade()


def catalogo(config: ConfigSeller) -> dict[str, Any]:
    """Catálogo público: preço, cobertura e atualização de cada oferta, sem dado pago."""
    return {
        "rede": config.rede,
        "ativo": USDC_BASE_SEPOLIA,
        "pay_to": config.pay_to,
        "unidade_preco_consulta": "USDC",
        "unidade_preco_frete": "BRL",
        "cidades": dados.CIDADES,
        "rotas": [
            {"id": r.id, "origem": r.origem, "destino": r.destino, "distancia_km": r.distancia_km}
            for r in dados.ROTAS.values()
        ],
        "ofertas": [
            {
                "id": o.id,
                "metodo": o.metodo,
                "caminho": o.caminho,
                "fornecedor": o.fornecedor,
                "descricao": o.descricao,
                "preco_usdc": str(o.preco_usdc),
                "preco_atomico": str(o.preco_atomico),
                "atualizado_em": dados.DADOS_ATUALIZADOS_EM.isoformat(),
                "cobertura": _cobertura(o),
            }
            for o in OFERTAS
        ],
    }


def _registrar_liquidacao(ctx: SettleResultContext) -> None:
    # Só dados públicos da liquidação; nunca o header de pagamento nem a assinatura.
    r = ctx.result
    log.info(
        "x402 liquidado sucesso=%s rede=%s tx=%s pagador=%s valor=%s",
        r.success,
        r.network,
        r.transaction,
        r.payer,
        ctx.requirements.get_amount(),
    )


def criar_servidor_x402(facilitador: FacilitatorClient) -> x402ResourceServer:
    servidor = x402ResourceServer(facilitador)
    register_exact_evm_server(servidor, networks=REDE)
    servidor.on_after_settle(_registrar_liquidacao)
    return servidor


def criar_app(config: ConfigSeller, facilitador: FacilitatorClient) -> FastAPI:
    """Monta o app. O facilitador é injetado para os testes usarem um falso."""
    app = FastAPI(
        title="Seller · Logística x402",
        version="0.2.0",
        description="Cotações de frete e histórico de pontualidade pagos via x402 (Base Sepolia).",
    )
    app.add_middleware(
        PaymentMiddlewareASGI,
        routes=rotas_x402(config),
        server=criar_servidor_x402(facilitador),
    )

    @app.exception_handler(dados.ForaDaCoberturaError)
    async def fora_da_cobertura(_: Request, exc: dados.ForaDaCoberturaError) -> JSONResponse:
        # 4xx faz o middleware cancelar a liquidação: o buyer não paga por resposta vazia.
        return JSONResponse(
            status_code=404, content={"erro": "fora_da_cobertura", "detalhe": str(exc)}
        )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/catalogo")
    def ler_catalogo() -> dict[str, Any]:
        return catalogo(config)

    @app.post("/rede-economica/cotacoes")
    def cotacoes_economica(pedido: PedidoCotacao) -> list[CotacaoEconomicaOut]:
        return [
            CotacaoEconomicaOut(
                transportadora=c.transportadora,
                rota=c.rota,
                preco_brl=c.preco_brl,
                prazo_dias=c.prazo_dias,
            )
            for c in dados.cotar_economica(
                pedido.origem, pedido.destino, pedido.peso_kg, pedido.volume_m3
            )
        ]

    @app.post("/rede-expressa/cotacoes")
    def cotacoes_expressa(pedido: PedidoCotacaoExpressa) -> list[CotacaoExpressaOut]:
        data_coleta = pedido.data_coleta or datetime.now(dados.FUSO_BRT).date()
        return [
            CotacaoExpressaOut(
                transportadora=c.transportadora,
                rota=c.rota,
                preco_brl=c.preco_brl,
                janela_coleta=JanelaColeta(inicio=c.janela_coleta_inicio, fim=c.janela_coleta_fim),
                entrega_prevista=c.entrega_prevista,
            )
            for c in dados.cotar_expressa(
                pedido.origem, pedido.destino, pedido.peso_kg, pedido.volume_m3, data_coleta
            )
        ]

    @app.get("/historico/pontualidade")
    def historico_pontualidade(
        transportadora: Annotated[str, Query(min_length=1, max_length=80)],
        rota: Annotated[CodigoRota, Query()],
    ) -> PontualidadeOut:
        p = dados.pontualidade(transportadora, rota)
        return PontualidadeOut(
            transportadora=p.transportadora,
            rota=p.rota,
            pct_no_prazo=p.pct_no_prazo,
            periodo=p.periodo,
            amostra=p.amostra,
        )

    return app


def criar_app_do_ambiente() -> FastAPI:
    """Fábrica para ``uvicorn --factory``: lê o ambiente e usa o facilitador HTTP real."""
    config = ConfigSeller.do_ambiente()
    facilitador = HTTPFacilitatorClient(FacilitatorConfig(url=config.facilitador_url))
    return criar_app(config, facilitador)
