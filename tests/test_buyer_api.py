"""API do buyer (Lambda atrás do autorizador JWT): 401 sem token, teto só pelo backend."""

import base64
import json
from decimal import Decimal
from typing import Any

import pytest
from botocore.exceptions import ClientError

from buyer import api
from buyer.api import ApiBuyer
from buyer.orcamento import LedgerDynamo
from buyer.tarefas import RepositorioTarefas
from logistica_core.x402_rede import usdc_para_atomico

USUARIO = "11111111-aaaa-bbbb-cccc-000000000001"
OUTRO = "22222222-aaaa-bbbb-cccc-000000000002"
PEDIDO_TEXTO = {
    "entrada": "texto",
    "modo": "agente",
    "texto": "SAO para CWB, 10 kg, entregar até 18/12 às 12h, aceito R$ 10 a mais",
}
PEDIDO = {
    "origem": "SAO",
    "destino": "CWB",
    "prazo": "2026-12-18T12:00",
    "data_coleta": "2026-12-14",
    "tolerancia_brl": 10,
}


def evento(
    rota: str, corpo: Any = None, usuario: str | None = USUARIO, **extra: Any
) -> dict[str, Any]:
    ev: dict[str, Any] = {"version": "2.0", "routeKey": rota, "requestContext": {}, **extra}
    if usuario is not None:
        ev["requestContext"]["authorizer"] = {"jwt": {"claims": {"sub": usuario}}}
    if corpo is not None:
        ev["body"] = corpo if isinstance(corpo, str) else json.dumps(corpo)
    return ev


def corpo(resp: dict[str, Any]) -> Any:
    return json.loads(resp["body"])


class Disparos(list[str]):
    falhar: bool = False

    def __call__(self, tarefa_id: str) -> None:
        if self.falhar:
            raise ClientError({"Error": {"Code": "ServiceException"}}, "Invoke")
        self.append(tarefa_id)


@pytest.fixture
def disparos() -> Disparos:
    return Disparos()


@pytest.fixture
def api_buyer(tabela_ddb: Any, disparos: Disparos) -> ApiBuyer:
    return ApiBuyer(RepositorioTarefas(tabela_ddb), LedgerDynamo(tabela_ddb), disparos)


def itens(tabela: Any) -> list[dict[str, Any]]:
    return list(tabela.scan()["Items"])


@pytest.mark.parametrize(
    ("rota", "dados"),
    [
        ("POST /tarefas", PEDIDO),
        ("PUT /config", {"teto_usdc": "1"}),
        ("GET /config", None),
        ("GET /tarefas/{id}", None),
    ],
)
def test_sem_token_responde_401_e_nao_cria_nada(
    api_buyer: ApiBuyer, tabela_ddb: Any, disparos: Disparos, rota: str, dados: Any
) -> None:
    resp = api_buyer.tratar(evento(rota, dados, usuario=None))

    assert resp["statusCode"] == 401
    assert corpo(resp) == {"erro": "nao_autenticado"}
    assert itens(tabela_ddb) == []
    assert disparos == []


def test_handler_sem_token_nem_monta_clientes_aws(monkeypatch: pytest.MonkeyPatch) -> None:
    def proibido(*_: Any, **__: Any) -> ApiBuyer:
        raise AssertionError("não deveria montar a API sem token")

    monkeypatch.setattr(api, "_api", None)
    monkeypatch.setattr(ApiBuyer, "do_ambiente", classmethod(proibido))
    resp = api.handler(evento("POST /tarefas", PEDIDO, usuario=None), None)
    claims_vazias = evento("POST /tarefas", PEDIDO, usuario="")

    assert resp["statusCode"] == 401
    assert api.handler(claims_vazias, None)["statusCode"] == 401


def test_config_padrao_e_opcoes_avancadas(api_buyer: ApiBuyer) -> None:
    padrao = corpo(api_buyer.tratar(evento("GET /config")))
    assert padrao == {"teto_usdc": "0.05", "padrao": True, "teto_maximo_usdc": "1.00"}

    gravado = api_buyer.tratar(evento("PUT /config", {"teto_usdc": "0.03"}))
    assert gravado["statusCode"] == 200
    assert corpo(api_buyer.tratar(evento("GET /config")))["teto_usdc"] == "0.03"
    # Config é por usuário.
    assert corpo(api_buyer.tratar(evento("GET /config", usuario=OUTRO)))["padrao"] is True


@pytest.mark.parametrize(
    "dados", [{"teto_usdc": "1.01"}, {"teto_usdc": "-0.01"}, {"teto_usdc": "0.0000001"}]
)
def test_config_recusa_teto_fora_da_faixa(api_buyer: ApiBuyer, dados: dict[str, str]) -> None:
    resp = api_buyer.tratar(evento("PUT /config", dados))
    assert resp["statusCode"] == 400
    assert corpo(resp)["erro"] == "teto_invalido"


@pytest.mark.parametrize("dados", [{"teto_usdc": "abc"}, {"teto_usdc": "0.01", "pay_to": "0x1"}])
def test_config_recusa_corpo_invalido(api_buyer: ApiBuyer, dados: dict[str, str]) -> None:
    assert api_buyer.tratar(evento("PUT /config", dados))["statusCode"] == 400


def test_criar_tarefa_grava_teto_do_backend_e_dispara_worker(
    api_buyer: ApiBuyer, tabela_ddb: Any, disparos: Disparos
) -> None:
    api_buyer.tratar(evento("PUT /config", {"teto_usdc": "0.03"}))

    resp = api_buyer.tratar(evento("POST /tarefas", PEDIDO))

    assert resp["statusCode"] == 202
    dados = corpo(resp)
    assert dados["status"] == "pendente"
    assert dados["teto_usdc"] == "0.03"
    assert disparos == [dados["tarefa_id"]]
    saldo = LedgerDynamo(tabela_ddb).saldo(dados["tarefa_id"])
    assert saldo.teto == usdc_para_atomico(Decimal("0.03"))


@pytest.mark.parametrize("campo", ["teto", "teto_usdc", "budget", "valor", "pay_to", "rede"])
def test_corpo_da_tarefa_nao_aceita_orcamento(
    api_buyer: ApiBuyer, tabela_ddb: Any, disparos: Disparos, campo: str
) -> None:
    resp = api_buyer.tratar(evento("POST /tarefas", {**PEDIDO, campo: "999"}))

    assert resp["statusCode"] == 400
    assert campo in corpo(resp)["detalhe"]
    assert itens(tabela_ddb) == []
    assert disparos == []


@pytest.mark.parametrize(
    "dados",
    [
        {"texto": "SAO para CWB"},  # formulário sem origem/destino/prazo
        {"modo": "agente"},  # agente sem formulário
        {**PEDIDO_TEXTO, "texto": ""},  # pedido em texto sem texto
        {**PEDIDO_TEXTO, "modo": "regras"},  # regras não entende texto livre
        {**PEDIDO_TEXTO, "origem": "SAO"},  # texto não leva campos do formulário
        {**PEDIDO, "entrada": "voz"},
        {**PEDIDO, "origem": "sao paulo"},
        {**PEDIDO, "peso_kg": 0},
    ],
)
def test_pedido_invalido(api_buyer: ApiBuyer, dados: dict[str, Any]) -> None:
    assert api_buyer.tratar(evento("POST /tarefas", dados))["statusCode"] == 400


def test_pedido_so_em_texto_para_o_agente(
    api_buyer: ApiBuyer, tabela_ddb: Any, disparos: Disparos
) -> None:
    resp = api_buyer.tratar(evento("POST /tarefas", PEDIDO_TEXTO))
    assert resp["statusCode"] == 202
    assert disparos


def test_json_invalido_e_rota_inexistente(api_buyer: ApiBuyer) -> None:
    assert api_buyer.tratar(evento("POST /tarefas", "{nao-json"))["statusCode"] == 400
    assert api_buyer.tratar(evento("DELETE /tarefas/{id}"))["statusCode"] == 404


def test_corpo_em_base64(api_buyer: ApiBuyer) -> None:
    b64 = base64.b64encode(json.dumps(PEDIDO).encode()).decode()
    resp = api_buyer.tratar(evento("POST /tarefas", b64, isBase64Encoded=True))
    assert resp["statusCode"] == 202


def test_tarefa_so_aparece_para_o_dono(api_buyer: ApiBuyer) -> None:
    tarefa_id = corpo(api_buyer.tratar(evento("POST /tarefas", PEDIDO)))["tarefa_id"]
    caminho = {"id": tarefa_id}

    dono = api_buyer.tratar(evento("GET /tarefas/{id}", pathParameters=caminho))
    outro = api_buyer.tratar(evento("GET /tarefas/{id}", usuario=OUTRO, pathParameters=caminho))
    inexistente = api_buyer.tratar(evento("GET /tarefas/{id}"))

    assert dono["statusCode"] == 200
    dados = corpo(dono)
    assert dados["status"] == "pendente"
    assert dados["teto_usdc"] == "0.05"
    assert dados["gasto_usdc"] == "0"
    assert dados["pedido"]["origem"] == "SAO"
    assert dados["compras"] == []
    assert outro["statusCode"] == 404
    assert inexistente["statusCode"] == 404


def test_falha_ao_disparar_worker_marca_erro(api_buyer: ApiBuyer, disparos: Disparos) -> None:
    disparos.falhar = True

    resp = api_buyer.tratar(evento("POST /tarefas", PEDIDO))

    assert resp["statusCode"] == 503
    (reg,) = [
        api_buyer.repo.obter(str(i["pk"]))
        for i in api_buyer.repo._tabela.scan()["Items"]
        if i["sk"] == "PEDIDO"
    ]
    assert reg.status == "erro"


def test_do_ambiente_e_handler(tabela_ddb: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    env = {
        "BUYER_LEDGER_TABLE": "ledger",
        "BUYER_WORKER_FUNCTION": "worker-inexistente",
        "BUDGET_DEFAULT_USDC": "0.02",
    }
    montada = ApiBuyer.do_ambiente(env)
    assert montada.teto_padrao_usdc == Decimal("0.02")
    # Worker inexistente no moto: a invocação falha e a tarefa fica em erro (503), sem exceção.
    assert montada.tratar(evento("POST /tarefas", PEDIDO))["statusCode"] == 503

    monkeypatch.setattr(api, "_api", None)
    monkeypatch.setattr(ApiBuyer, "do_ambiente", classmethod(lambda cls: montada))
    assert api.handler(evento("GET /config"), None)["statusCode"] == 200
