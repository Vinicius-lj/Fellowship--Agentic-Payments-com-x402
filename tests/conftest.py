"""Fixtures comuns: seller com facilitador falso (sem rede) e config de teste."""

import asyncio
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

import pytest
from eth_account import Account
from eth_account.signers.local import LocalAccount
from fastapi import FastAPI
from fastapi.testclient import TestClient
from x402 import x402Client
from x402.http import (
    PAYMENT_REQUIRED_HEADER,
    PAYMENT_SIGNATURE_HEADER,
    decode_payment_required_header,
    encode_payment_signature_header,
)
from x402.mechanisms.evm import EthAccountSigner
from x402.mechanisms.evm.exact import ExactEvmScheme
from x402.schemas import (
    PaymentPayload,
    PaymentRequirements,
    SettleResponse,
    SupportedKind,
    SupportedResponse,
    VerifyResponse,
)

from logistica_core.x402_rede import REDE
from seller.app import criar_app
from seller.config import ConfigSeller

PAY_TO_TESTE = "0x1111111111111111111111111111111111111111"
TX_FALSA = "0x" + "ab" * 32


@dataclass
class FacilitadorFalso:
    """Implementa o protocolo FacilitatorClient do SDK e registra as chamadas."""

    valido: bool = True
    motivo_invalido: str = "invalid_signature"
    falha_liquidacao: str | None = None
    """Simula o facilitador que verifica mas não consegue enviar a transação (ex.: sem gas)."""
    verificados: list[tuple[PaymentPayload, PaymentRequirements]] = field(default_factory=list)
    liquidados: list[tuple[PaymentPayload, PaymentRequirements]] = field(default_factory=list)

    async def verify(self, payload: PaymentPayload, req: PaymentRequirements) -> VerifyResponse:
        self.verificados.append((payload, req))
        if not self.valido:
            return VerifyResponse(is_valid=False, invalid_reason=self.motivo_invalido)
        return VerifyResponse(is_valid=True, payer=payload.payload["authorization"]["from"])

    async def settle(self, payload: PaymentPayload, req: PaymentRequirements) -> SettleResponse:
        self.liquidados.append((payload, req))
        if self.falha_liquidacao:
            return SettleResponse(
                success=False,
                error_reason=self.falha_liquidacao,
                error_message="insufficient funds for gas * price + value",
                transaction="",
                network=req.network,
                payer=payload.payload["authorization"]["from"],
            )
        return SettleResponse(
            success=True,
            transaction=TX_FALSA,
            network=req.network,
            payer=payload.payload["authorization"]["from"],
            amount=req.amount,
        )

    def get_supported(self) -> SupportedResponse:
        return SupportedResponse(
            kinds=[SupportedKind(x402_version=2, scheme="exact", network=REDE)]
        )


@pytest.fixture
def config() -> ConfigSeller:
    return ConfigSeller(pay_to=PAY_TO_TESTE)


@pytest.fixture
def facilitador() -> FacilitadorFalso:
    return FacilitadorFalso()


@pytest.fixture
def app(config: ConfigSeller, facilitador: FacilitadorFalso) -> FastAPI:
    return criar_app(config, facilitador)


@pytest.fixture
def cliente(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c


# Resposta do TestClient (o tipo concreto vem do cliente HTTP interno do Starlette).
Pagar = Callable[..., Any]


@pytest.fixture
def conta() -> LocalAccount:
    """Carteira de teste gerada na hora (nunca uma chave fixa no repositório)."""
    nova: LocalAccount = Account.create()
    return nova


@pytest.fixture
def pagar(cliente: TestClient, conta: LocalAccount) -> Pagar:
    """Faz o fluxo x402 completo: pede, recebe 402, assina com o SDK e reenvia."""

    def _pagar(metodo: str, caminho: str, **kwargs: Any) -> Any:
        primeira = cliente.request(metodo, caminho, **kwargs)
        assert primeira.status_code == 402
        pr = decode_payment_required_header(primeira.headers[PAYMENT_REQUIRED_HEADER])
        x402 = x402Client()
        x402.register(REDE, ExactEvmScheme(EthAccountSigner(conta)))
        payload = asyncio.run(x402.create_payment_payload(pr))
        headers = {PAYMENT_SIGNATURE_HEADER: encode_payment_signature_header(payload)}
        return cliente.request(metodo, caminho, headers=headers, **kwargs)

    return _pagar


@pytest.fixture
def tabela_ddb(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """Tabela do ledger/tarefas no DynamoDB simulado (moto), mesma chave da stack CDK."""
    import boto3
    from moto import mock_aws

    for var in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        monkeypatch.setenv(var, "teste")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    with mock_aws():
        ddb = boto3.resource("dynamodb", region_name="us-east-1")
        yield ddb.create_table(
            TableName="ledger",
            KeySchema=[
                {"AttributeName": "pk", "KeyType": "HASH"},
                {"AttributeName": "sk", "KeyType": "RANGE"},
            ],
            AttributeDefinitions=[
                {"AttributeName": "pk", "AttributeType": "S"},
                {"AttributeName": "sk", "AttributeType": "S"},
            ],
            BillingMode="PAY_PER_REQUEST",
        )
