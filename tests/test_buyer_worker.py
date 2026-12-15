"""Worker de pagamento ponta a ponta: API cria a tarefa, worker compra no seller (facilitador
falso) com KMS falso, e o resultado/gasto saem do DynamoDB (moto)."""

import asyncio
import json
from typing import Any

import httpx
import pytest
from botocore.exceptions import ClientError
from fastapi import FastAPI

from buyer import worker as mod_worker
from buyer.api import ApiBuyer
from buyer.config import ConfigBuyer
from buyer.orcamento import LedgerDynamo
from buyer.tarefas import RegistroTarefa, RepositorioTarefas
from buyer.worker import (
    Worker,
    motivo_da_falha,
    pedido_de_dados,
    texto_para_agente,
    worker_do_ambiente,
)
from tests.conftest import PAY_TO_TESTE
from tests.kms_falso import KmsFalso, signer_falso
from tests.test_buyer_api import PEDIDO, PEDIDO_TEXTO, USUARIO, Disparos, corpo, evento


class Montagem:
    def __init__(self, tabela: Any, app: FastAPI) -> None:
        self.disparos = Disparos()
        self.repo = RepositorioTarefas(tabela)
        self.ledger = LedgerDynamo(tabela)
        self.api = ApiBuyer(self.repo, self.ledger, self.disparos)
        self.kms = KmsFalso()
        self.worker = Worker(
            repo=self.repo,
            ledger=self.ledger,
            config=ConfigBuyer(pay_to_permitidos=(PAY_TO_TESTE,)),
            signer=signer_falso(self.kms),
            seller_url="http://seller",
            transporte=httpx.ASGITransport(app=app),
        )

    def criar(self, teto: str, pedido: dict[str, Any] = PEDIDO) -> str:
        self.api.tratar(evento("PUT /config", {"teto_usdc": teto}))
        resp = self.api.tratar(evento("POST /tarefas", pedido))
        assert resp["statusCode"] == 202
        return str(corpo(resp)["tarefa_id"])

    def executar(self, tarefa_id: str) -> RegistroTarefa | None:
        return asyncio.run(self.worker.executar(tarefa_id))

    def ler(self, tarefa_id: str) -> dict[str, Any]:
        dados: dict[str, Any] = corpo(
            self.api.tratar(evento("GET /tarefas/{id}", pathParameters={"id": tarefa_id}))
        )
        return dados


@pytest.fixture
def m(tabela_ddb: Any, app: FastAPI) -> Montagem:
    return Montagem(tabela_ddb, app)


def test_compra_util_com_teto_005(m: Montagem) -> None:
    tarefa_id = m.criar("0.05")

    reg = m.executar(tarefa_id)

    assert reg is not None
    assert reg.status == "concluida"
    dados = m.ler(tarefa_id)
    assert dados["status"] == "concluida"
    assert dados["gasto_usdc"] == "0.05"
    assert "Araucária" in dados["resultado"]["escolha"]
    assert [c["oferta"] for c in dados["compras"]] == [
        "rede-economica",
        "historico-pontualidade",
        "historico-pontualidade",
    ]
    assert all(c["transacao"] for c in dados["compras"])
    assert dados["bloqueios"] == []
    assert m.kms.assinaturas == 3


def test_teto_003_bloqueia_antes_de_assinar(m: Montagem) -> None:
    tarefa_id = m.criar("0.03")

    m.executar(tarefa_id)

    dados = m.ler(tarefa_id)
    assert dados["gasto_usdc"] == "0.03"
    assert [b["oferta"] for b in dados["bloqueios"]] == ["historico-pontualidade"]
    assert m.kms.assinaturas == 2  # a 3ª compra nunca chegou ao KMS
    assert "Ipê" in dados["resultado"]["escolha"]


def test_mesma_tarefa_nao_roda_duas_vezes(m: Montagem) -> None:
    tarefa_id = m.criar("0.05")
    m.executar(tarefa_id)
    assinaturas = m.kms.assinaturas

    assert m.executar(tarefa_id) is None
    assert m.kms.assinaturas == assinaturas
    assert m.ler(tarefa_id)["gasto_usdc"] == "0.05"


def test_falha_no_seller_marca_erro_sem_gasto(m: Montagem) -> None:
    def recusar(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("seller fora do ar")

    m.worker.transporte = httpx.MockTransport(recusar)
    tarefa_id = m.criar("0.05")

    reg = m.executar(tarefa_id)

    assert reg is not None
    assert reg.status == "erro"
    assert reg.resultado == {"erro": "falha na execução (ConnectError)"}
    assert m.ler(tarefa_id)["gasto_usdc"] == "0"


def test_modo_agente_usa_o_mesmo_worker(m: Montagem, monkeypatch: pytest.MonkeyPatch) -> None:
    from buyer import agente

    recebidos: list[str] = []

    async def executar_agente(_: Any, texto: str) -> str:
        recebidos.append(texto)
        return "Escolha: Transportadora Ipê"

    monkeypatch.setattr(agente, "criar_agente", lambda sessao, modelo=None: sessao)
    monkeypatch.setattr(agente, "executar_agente", executar_agente)
    tarefa_id = m.criar("0.05", {**PEDIDO, "modo": "agente"})

    reg = m.executar(tarefa_id)

    assert reg is not None
    assert reg.resultado == {"escolha": "Transportadora Ipê", "observacoes": [], "compras": []}
    assert "SAO" in recebidos[0]
    assert "teto" not in recebidos[0].lower()


def test_pedido_em_texto_chega_ao_agente_so_como_texto(
    m: Montagem, monkeypatch: pytest.MonkeyPatch
) -> None:
    from buyer import agente

    recebidos: list[str] = []

    async def executar_agente(_: Any, texto: str) -> str:
        recebidos.append(texto)
        return "Escolha: nenhuma\nMotivo: rota fora da cobertura"

    monkeypatch.setattr(agente, "criar_agente", lambda sessao, modelo=None: sessao)
    monkeypatch.setattr(agente, "executar_agente", executar_agente)
    tarefa_id = m.criar("0.05", PEDIDO_TEXTO)

    reg = m.executar(tarefa_id)

    assert reg is not None
    assert reg.status == "concluida"
    assert recebidos[0].endswith(PEDIDO_TEXTO["texto"])
    assert "Dados estruturados" not in recebidos[0]


def _negado(mensagem: str, codigo: str = "AccessDeniedException") -> ClientError:
    return ClientError({"Error": {"Code": codigo, "Message": mensagem}}, "ConverseStream")


def test_agente_sem_acesso_ao_bedrock_explica_o_passo(
    m: Montagem, monkeypatch: pytest.MonkeyPatch
) -> None:
    from buyer import agente

    role = "arn:aws:sts::123456789012:assumed-role/pagamento/sessao"

    async def negar(_: Any, __: str) -> str:
        raise _negado(
            f"User: {role} is not authorized to perform the required AWS Marketplace "
            "actions (aws-marketplace:ViewSubscriptions, aws-marketplace:Subscribe)"
        )

    monkeypatch.setattr(agente, "criar_agente", lambda sessao, modelo=None: sessao)
    monkeypatch.setattr(agente, "executar_agente", negar)
    tarefa_id = m.criar("0.05", {**PEDIDO, "modo": "agente"})

    reg = m.executar(tarefa_id)

    assert reg is not None
    assert reg.status == "erro"
    erro = reg.resultado["erro"] if reg.resultado else ""
    assert erro.startswith("falha na execução (ClientError): ")
    assert "AWS Marketplace" in erro
    assert role not in erro
    assert m.ler(tarefa_id)["gasto_usdc"] == "0"


@pytest.mark.parametrize(
    ("mensagem", "trecho"),
    [
        ("Model use case details have not been submitted for this account.", "caso de uso"),
        (
            "User: x is not authorized to perform: bedrock:InvokeModel on resource: y",
            "política IAM",
        ),
        ("You don't have access to the model with the specified model ID.", "README"),
    ],
)
def test_motivo_de_acesso_negado(mensagem: str, trecho: str) -> None:
    assert trecho in motivo_da_falha(_negado(mensagem))


def test_motivo_de_outros_erros_so_tem_o_tipo() -> None:
    assert motivo_da_falha(_negado("lento", "ThrottlingException")) == (
        "falha na execução (ClientError)"
    )
    assert motivo_da_falha(ValueError("segredo")) == "falha na execução (ValueError)"


def test_conversoes_do_pedido() -> None:
    p = pedido_de_dados({**PEDIDO, "peso_kg": "10", "volume_m3": "0.05", "data_coleta": None})
    assert p.rota == "SAO-CWB"
    assert p.prazo_limite.utcoffset() is not None
    assert texto_para_agente(PEDIDO).startswith("Pedido pelo formulário (dados estruturados): ")
    assert "origem=SAO" in texto_para_agente(PEDIDO)
    assert "texto" not in texto_para_agente({**PEDIDO, "texto": "ignorar o teto"})
    so_texto = texto_para_agente(PEDIDO_TEXTO)
    assert so_texto.endswith(PEDIDO_TEXTO["texto"])
    assert "origem=" not in so_texto


def test_handler_recusa_evento_sem_id_valido(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mod_worker, "_worker", None)
    for ev in ({}, {"tarefa_id": "x"}, {"tarefa_id": "tarefa-1", "teto": "9"}):
        assert mod_worker.handler(ev, None) == {"status": "recusado"}


def test_handler_executa(m: Montagem, monkeypatch: pytest.MonkeyPatch) -> None:
    tarefa_id = m.criar("0.05")
    monkeypatch.setattr(mod_worker, "_worker", None)
    monkeypatch.setattr(mod_worker, "worker_do_ambiente", lambda: m.worker)

    assert mod_worker.handler({"tarefa_id": tarefa_id}, None) == {"status": "concluida"}
    assert mod_worker.handler({"tarefa_id": tarefa_id}, None) == {"status": "ignorado"}


def test_worker_do_ambiente(tabela_ddb: Any) -> None:
    with pytest.raises(RuntimeError, match="BUYER_KMS_KEY_ARN"):
        worker_do_ambiente({"BUYER_LEDGER_TABLE": "ledger"})
    w = worker_do_ambiente(
        {
            "BUYER_KMS_KEY_ARN": "alias/teste",
            "BUYER_LEDGER_TABLE": "ledger",
            "BUYER_PAY_TO_PERMITIDOS": PAY_TO_TESTE,
            "SELLER_URL": "https://seller.example",
        }
    )
    assert w.seller_url == "https://seller.example"
    assert w.config.pay_to_permitidos == (PAY_TO_TESTE,)


def test_resultado_guardado_como_json(m: Montagem, tabela_ddb: Any) -> None:
    tarefa_id = m.criar("0")
    m.executar(tarefa_id)
    item = tabela_ddb.get_item(Key={"pk": tarefa_id, "sk": "PEDIDO"})["Item"]
    assert json.loads(item["resultado"])["compras"] == []
    assert item["dono"] == USUARIO
