"""Entrada do seller no AWS Lambda (API Gateway HTTP API, payload 2.0) via Mangum.

O app é o mesmo do ``python -m seller``: mesmas rotas, mesmo middleware x402, mesma config
(``SELLER_PAY_TO_ADDRESS``, ``X402_FACILITATOR_URL``). Ele é montado na primeira invocação e
reaproveitado nas seguintes (o Mangum reusa o mesmo event loop entre invocações).
"""

from typing import Any
from urllib.parse import quote

from mangum import Mangum
from mangum.types import ASGI, LambdaContext, Receive, Scope, Send

from seller.app import criar_app_do_ambiente

_adaptador: Mangum | None = None


class ComRawPath:
    """O Mangum entrega ``raw_path=None``; o middleware x402 lê ``raw_path`` para casar a rota.

    Reconstrói o caminho cru (percent-encoded, como o uvicorn entrega) a partir de ``path``.
    """

    def __init__(self, app: ASGI) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope.get("raw_path") is None:
            scope = {**scope, "raw_path": quote(scope["path"]).encode("ascii")}
        await self.app(scope, receive, send)


def criar_adaptador(app: ASGI) -> Mangum:
    # Sem lifespan: o app não tem startup/shutdown e o Lambda congela o processo entre chamadas.
    return Mangum(ComRawPath(app), lifespan="off")


def handler(event: dict[str, Any], context: LambdaContext) -> dict[str, Any]:
    global _adaptador  # cache do app entre invocações quentes
    if _adaptador is None:
        _adaptador = criar_adaptador(criar_app_do_ambiente())
    resposta: dict[str, Any] = _adaptador(event, context)
    return resposta
