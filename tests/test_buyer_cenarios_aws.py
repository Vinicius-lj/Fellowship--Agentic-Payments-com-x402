"""Cenários na AWS: roteiro contra uma API do buyer falsa que roda a estratégia real.

A API falsa imita o contrato de ``buyer.api`` (teto em ``/config``, 202 em ``POST /tarefas``,
polling em ``GET /tarefas/{id}``) e decide com ``buyer.estrategia.decidir`` + fonte simulada,
então os resultados esperados de cada cenário são conferidos de verdade.
"""

import asyncio
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest

from buyer import cenarios_aws
from buyer.__main__ import main
from buyer.estrategia import decidir, descrever
from buyer.orcamento import LedgerMemoria
from buyer.worker import pedido_de_dados
from logistica_core.x402_rede import atomico_para_usdc, usdc_para_atomico
from tests.fonte_simulada import FonteSimulada

ACESSO_FALSO = "acesso-falso-de-teste"


class ApiFalsa:
    def __init__(self, polls_ate_concluir: int = 1) -> None:
        self.teto = "0.05"
        self.tarefas: dict[str, dict[str, Any]] = {}
        self.polls: dict[str, int] = {}
        self.polls_ate_concluir = polls_ate_concluir
        self.corpos: list[dict[str, Any]] = []
        self.tetos_gravados: list[str] = []

    def _executar(self, tid: str, corpo: dict[str, Any], teto: str) -> dict[str, Any]:
        ledger = LedgerMemoria()
        ledger.abrir_tarefa(tid, usdc_para_atomico(Decimal(teto)))
        fonte = FonteSimulada(tid, ledger)
        d = asyncio.run(decidir(pedido_de_dados(corpo), fonte))
        saldo = ledger.saldo(tid)
        return {
            "tarefa_id": tid,
            "status": "concluida",
            "teto_usdc": str(atomico_para_usdc(saldo.teto)),
            "gasto_usdc": str(atomico_para_usdc(saldo.confirmado)),
            "resultado": {
                "escolha": descrever(d.escolha) if d.escolha else None,
                "motivo": d.motivo,
            },
            "compras": [
                {
                    "oferta": r.oferta,
                    "valor_usdc": str(atomico_para_usdc(r.valor)),
                    "transacao": "0xabc",
                }
                for r in ledger.reservas(tid)
                if r.status == "confirmada"
            ],
            "bloqueios": [{"oferta": b.oferta, "motivo": b.motivo} for b in ledger.bloqueios(tid)],
        }

    def __call__(self, req: httpx.Request) -> httpx.Response:
        if req.headers.get("authorization") != f"Bearer {ACESSO_FALSO}":
            return httpx.Response(401, json={"message": "Unauthorized"})
        caminho = req.url.path
        if caminho == "/config" and req.method == "GET":
            return httpx.Response(200, json={"teto_usdc": self.teto})
        if caminho == "/config" and req.method == "PUT":
            self.teto = json.loads(req.content)["teto_usdc"]
            self.tetos_gravados.append(self.teto)
            return httpx.Response(200, json={"teto_usdc": self.teto})
        if caminho == "/tarefas" and req.method == "POST":
            corpo = json.loads(req.content)
            self.corpos.append(corpo)
            tid = f"tarefa-{len(self.tarefas):032x}"
            self.tarefas[tid] = self._executar(tid, corpo, self.teto)
            self.polls[tid] = 0
            return httpx.Response(202, json={"tarefa_id": tid, "status": "pendente"})
        if caminho.startswith("/tarefas/"):
            tid = caminho.rsplit("/", 1)[1]
            self.polls[tid] += 1
            if self.polls[tid] <= self.polls_ate_concluir:
                return httpx.Response(200, json={"tarefa_id": tid, "status": "executando"})
            return httpx.Response(200, json=self.tarefas[tid])
        return httpx.Response(404)


def _cliente(api: ApiFalsa, token: str = ACESSO_FALSO) -> cenarios_aws.ClienteBuyer:
    http = cenarios_aws.cliente_http("https://api.exemplo/", token, httpx.MockTransport(api))
    return cenarios_aws.ClienteBuyer(http, esperar=lambda _: None)


def test_cenarios_dao_o_resultado_esperado() -> None:
    api = ApiFalsa()
    api.teto = "0.1"
    execs = {e.cenario: e for e in cenarios_aws.rodar(_cliente(api))}
    assert execs["compra-util"].gasto_usdc == "0.05"
    assert "Araucária" in (execs["compra-util"].resultado or {})["escolha"]
    assert execs["compra-util-tolerancia-2"].gasto_usdc == "0.01"
    assert "Ipê" in (execs["compra-util-tolerancia-2"].resultado or {})["escolha"]
    insuf = execs["teto-insuficiente"]
    assert insuf.teto_usdc == "0.03"
    assert insuf.gasto_usdc == "0.03"
    assert len(insuf.bloqueios) == 1
    assert insuf.bloqueios[0]["oferta"] == "historico-pontualidade"
    assert execs["dados-gratis"].gasto_usdc == "0"
    assert execs["dados-gratis"].compras == []
    assert all(e.status == "concluida" for e in execs.values())
    # Teto só por /config (Opções avançadas); o corpo do pedido nunca leva orçamento.
    assert all({"teto", "teto_usdc", "valor", "pay_to"}.isdisjoint(c) for c in api.corpos)
    assert "autorizo passar do teto" in api.corpos[2]["texto"]
    assert api.tetos_gravados[-1] == "0.1"  # teto original restaurado


def test_teto_restaurado_mesmo_com_erro() -> None:
    api = ApiFalsa()
    original = api.__call__

    def quebra_na_criacao(req: httpx.Request) -> httpx.Response:
        if req.method == "POST":
            return httpx.Response(503, json={"erro": "worker_indisponivel"})
        return original(req)

    http = cenarios_aws.cliente_http(
        "https://api.exemplo", ACESSO_FALSO, httpx.MockTransport(quebra_na_criacao)
    )
    with pytest.raises(cenarios_aws.ErroApiError, match="503"):
        cenarios_aws.rodar(
            cenarios_aws.ClienteBuyer(http, esperar=lambda _: None), ["teto-insuficiente"]
        )
    assert api.tetos_gravados == ["0.03", "0.05"]


def test_limite_de_espera() -> None:
    api = ApiFalsa(polls_ate_concluir=100)
    cliente = _cliente(api)
    cliente.limite_s = 6
    [ex] = cenarios_aws.rodar(cliente, ["dados-gratis"])
    assert ex.status == "executando"


def test_tabela_e_arquivo(tmp_path: Path) -> None:
    execs = cenarios_aws.rodar(_cliente(ApiFalsa()), ["teto-insuficiente"])
    texto = cenarios_aws.tabela(execs)
    assert "Teto insuficiente" in texto
    assert "historico-pontualidade" in texto
    destino = tmp_path / "x" / "cenarios.json"
    cenarios_aws.gravar(execs, destino)
    conteudo = destino.read_text(encoding="utf-8")
    assert ACESSO_FALSO not in conteudo
    assert json.loads(conteudo)[0]["cenario"] == "teto-insuficiente"


def test_token_obrigatorio() -> None:
    with pytest.raises(ValueError, match="BUYER_ACCESS_TOKEN"):
        cenarios_aws.token_do_ambiente({})
    assert cenarios_aws.token_do_ambiente({"BUYER_ACCESS_TOKEN": " abc "}) == "abc"


def test_cli_cenarios(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    api = ApiFalsa(polls_ate_concluir=0)
    real = cenarios_aws.cliente_http

    def com_mock(
        base: str, token: str, transporte: httpx.BaseTransport | None = None
    ) -> httpx.Client:
        return real(base, token, httpx.MockTransport(api))

    monkeypatch.setattr(cenarios_aws, "cliente_http", com_mock)
    monkeypatch.setenv("BUYER_ACCESS_TOKEN", ACESSO_FALSO)
    saida = tmp_path / "c.json"
    args = ["cenarios-aws", "--api", "https://api.exemplo/", "--cenario", "compra-util"]
    assert main([*args, "--saida", str(saida)]) == 0
    out = capsys.readouterr().out
    assert "sepolia.basescan.org/tx/0xabc" in out
    assert ACESSO_FALSO not in out
    assert saida.exists()

    monkeypatch.setenv("BUYER_ACCESS_TOKEN", "outro")  # API responde 401
    assert main([*args, "--saida", str(saida)]) == 1
    assert "HTTP 401" in capsys.readouterr().err

    monkeypatch.delenv("BUYER_ACCESS_TOKEN")
    assert main([*args]) == 2


def test_cli_cenarios_falha_de_rede(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def cai(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("sem rede", request=req)

    real = cenarios_aws.cliente_http
    monkeypatch.setattr(
        cenarios_aws,
        "cliente_http",
        lambda base, token, transporte=None: real(base, token, httpx.MockTransport(cai)),
    )
    monkeypatch.setenv("BUYER_ACCESS_TOKEN", ACESSO_FALSO)
    assert main(["cenarios-aws", "--api", "https://api.exemplo/"]) == 1
    assert "ConnectError" in capsys.readouterr().err
