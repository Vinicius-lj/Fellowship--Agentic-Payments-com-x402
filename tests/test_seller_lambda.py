"""Seller no Lambda: o mesmo app atrás do Mangum responde ao formato do HTTP API (2.0)."""

import json
from typing import Any, cast

import pytest
from fastapi import FastAPI
from mangum.types import LambdaContext

from seller import lambda_handler

CONTEXTO = cast(LambdaContext, None)


def evento_http(metodo: str, caminho: str, corpo: Any = None) -> dict[str, Any]:
    return {
        "version": "2.0",
        "routeKey": "$default",
        "rawPath": caminho,
        "rawQueryString": "",
        "headers": {
            "host": "seller.execute-api.us-east-1.amazonaws.com",
            "content-type": "application/json",
        },
        "requestContext": {
            "http": {
                "method": metodo,
                "path": caminho,
                "sourceIp": "203.0.113.1",
                "protocol": "HTTP/1.1",
            },
            "stage": "$default",
        },
        "body": None if corpo is None else json.dumps(corpo),
        "isBase64Encoded": False,
    }


def test_rotas_gratis_e_402_pelo_lambda(app: FastAPI) -> None:
    adaptador = lambda_handler.criar_adaptador(app)

    health = adaptador(evento_http("GET", "/health"), CONTEXTO)
    catalogo = adaptador(evento_http("GET", "/catalogo"), CONTEXTO)
    pago = adaptador(
        evento_http(
            "POST",
            "/rede-economica/cotacoes",
            {"origem": "SAO", "destino": "RIO", "peso_kg": 10, "volume_m3": 0.05},
        ),
        CONTEXTO,
    )

    assert health["statusCode"] == 200
    assert json.loads(catalogo["body"])["rede"] == "eip155:84532"
    assert pago["statusCode"] == 402
    assert "payment-required" in {k.lower() for k in pago["headers"]}


def test_handler_monta_o_app_uma_vez(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> None:
    montagens: list[int] = []

    def fabrica() -> FastAPI:
        montagens.append(1)
        return app

    monkeypatch.setattr(lambda_handler, "_adaptador", CONTEXTO)
    monkeypatch.setattr(lambda_handler, "criar_app_do_ambiente", fabrica)

    assert lambda_handler.handler(evento_http("GET", "/health"), CONTEXTO)["statusCode"] == 200
    assert lambda_handler.handler(evento_http("GET", "/health"), CONTEXTO)["statusCode"] == 200
    assert montagens == [1]
