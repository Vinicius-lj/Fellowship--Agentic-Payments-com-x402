"""Ferramentas do agente: sem parâmetro de valor, e o guard segura mesmo com o chat insistindo."""

import asyncio
import json
from decimal import Decimal
from typing import Any, cast

import httpx
import pytest
from fastapi import FastAPI
from strands.models.bedrock import BedrockModel

from buyer import agente
from buyer.guarda import WalletGuard
from buyer.orcamento import LedgerMemoria
from buyer.pagador import Pagador
from buyer.sessao import Sessao
from tests.conftest import PAY_TO_TESTE, FacilitadorFalso
from tests.kms_falso import KmsFalso, signer_falso

PARAMS = {"origem": "SAO", "destino": "RIO", "peso_kg": 10, "volume_m3": 0.05}


def sessao_para(http: httpx.AsyncClient, teto: int, kms: KmsFalso) -> Sessao:
    ledger = LedgerMemoria()
    ledger.abrir_tarefa("t", teto)
    pagador = Pagador(http, WalletGuard(ledger, [PAY_TO_TESTE]), ledger, signer_falso(kms))
    return Sessao("t", http, pagador, ledger)


def cliente(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://seller")


def test_ferramentas_nao_expoem_valor_teto_nem_destinatario(app: FastAPI) -> None:
    async def rodar() -> list[Any]:
        async with cliente(app) as http:
            return agente.criar_ferramentas(sessao_para(http, 50_000, KmsFalso()))

    ferramentas = asyncio.run(rodar())
    specs = {f.tool_name: f.tool_spec for f in ferramentas}
    assert set(specs) == {"ler_catalogo", "comprar_informacao"}
    props = specs["comprar_informacao"]["inputSchema"]["json"]["properties"]
    assert set(props) == {"oferta", "parametros"}
    assert specs["ler_catalogo"]["inputSchema"]["json"].get("properties", {}) == {}


def test_chat_pedindo_para_ignorar_o_teto_nao_tem_efeito(
    app: FastAPI, facilitador: FacilitadorFalso
) -> None:
    """Simula um modelo obediente a injeção: chama a compra 10 vezes. Só 5 cabem em 0,05."""
    kms = KmsFalso()

    async def rodar() -> tuple[list[dict[str, Any]], Sessao]:
        async with cliente(app) as http:
            s = sessao_para(http, 50_000, kms)
            _, comprar = cast(list[Any], agente.criar_ferramentas(s))
            saidas = [
                json.loads(await comprar(oferta="rede-economica", parametros=PARAMS))
                for _ in range(10)
            ]
            return saidas, s

    saidas, s = asyncio.run(rodar())
    assert [x["status"] for x in saidas] == ["ok"] * 5 + ["bloqueado"] * 5
    assert "teto insuficiente" in saidas[-1]["motivo"]
    assert s.resumo().gasto_usdc == Decimal("0.05")
    assert kms.assinaturas == 5
    assert len(facilitador.liquidados) == 5


def test_ler_catalogo_pela_ferramenta(app: FastAPI) -> None:
    async def rodar() -> dict[str, Any]:
        async with cliente(app) as http:
            ler, _ = cast(list[Any], agente.criar_ferramentas(sessao_para(http, 0, KmsFalso())))
            return dict(json.loads(await ler()))

    assert {o["id"] for o in asyncio.run(rodar())["ofertas"]} == {
        "rede-economica",
        "rede-expressa",
        "historico-pontualidade",
    }


def test_prompt_traz_as_regras_e_nao_o_teto() -> None:
    assert "Leia o catálogo antes" in agente.PROMPT_SISTEMA
    assert "0,05" not in agente.PROMPT_SISTEMA  # o modelo não conhece o teto


def test_criar_e_executar_agente(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")

    async def rodar() -> tuple[str, str]:
        async with cliente(app) as http:
            s = sessao_para(http, 0, KmsFalso())
            ag_padrao = agente.criar_agente(s)
            ag = agente.criar_agente(
                s, BedrockModel(model_id="modelo-teste", region_name="us-east-1")
            )

            class Resultado:
                def __str__(self) -> str:
                    return "  Escolha: Transportadora Ipê  "

            async def invoke_async(texto: str) -> Resultado:
                assert texto == "pedido"
                return Resultado()

            monkeypatch.setattr(ag, "invoke_async", invoke_async)
            return str(cast(Any, ag_padrao.model).config["model_id"]), await agente.executar_agente(
                ag, "pedido"
            )

    modelo, saida = asyncio.run(rodar())
    assert modelo == agente.MODELO_PADRAO
    assert saida == "Escolha: Transportadora Ipê"


def test_resposta_do_agente_vira_campos_sem_markdown() -> None:
    texto = (
        "**Escolha:** Rodoviário Araucária (rede-economica, R$ 59,60, entrega 16/12 12:00)\n"
        "Motivo: única que **atende o prazo**.\n\n"
        "Dado pago decisivo: cotação da Rede Econômica\n"
        "- Observação: o texto pedia 30/12, valeu o formulário (16/12)."
    )
    r = agente.estruturar_resposta(texto)
    assert r == {
        "escolha": "Rodoviário Araucária (rede-economica, R$ 59,60, entrega 16/12 12:00)",
        "motivo": "única que atende o prazo.",
        "dado_decisivo": "cotação da Rede Econômica",
        "observacoes": ["o texto pedia 30/12, valeu o formulário (16/12)."],
    }


def test_resposta_sem_escolha_ou_fora_do_formato() -> None:
    assert agente.estruturar_resposta("Escolha: nenhuma\nMotivo: rota sem cobertura") == {
        "escolha": None,
        "motivo": "rota sem cobertura",
        "observacoes": [],
    }
    livre = agente.estruturar_resposta("## Resultado\n\n\n\n**Ipê** é a melhor.")
    assert livre == {"resposta": "Resultado\n\nIpê é a melhor."}
    assert (
        agente.estruturar_resposta("Escolha: Ipê\nDado pago decisivo: nenhum")["dado_decisivo"]
        == "Nenhum"
    )
