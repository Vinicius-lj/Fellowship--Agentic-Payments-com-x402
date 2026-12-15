"""Buyer ponta a ponta contra o seller real (facilitador falso) e KMS falso.

Cenários do desafio: compra útil, teto insuficiente (0,05 vs 0,03), dados grátis suficientes,
teto 0, destinatário fora da allowlist, falha depois da autorização (reserva liberada).
"""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from buyer.estrategia import Decisao, decidir
from buyer.guarda import WalletGuard
from buyer.orcamento import LedgerMemoria
from buyer.pagador import Pagador
from buyer.pedido import FUSO_BRT, Pedido
from buyer.sessao import Sessao
from logistica_core.x402_rede import usdc_para_atomico
from tests.conftest import PAY_TO_TESTE, TX_FALSA, FacilitadorFalso
from tests.kms_falso import KmsFalso, signer_falso

COLETA = date(2026, 12, 14)


@dataclass
class Ambiente:
    sessao: Sessao
    ledger: LedgerMemoria
    kms: KmsFalso


def rodar[T](
    app: FastAPI,
    teto: str,
    corpo: Callable[[Ambiente], Awaitable[T]],
    permitidos: tuple[str, ...] = (PAY_TO_TESTE,),
    evidencias: Path | None = None,
) -> tuple[T, Ambiente]:
    async def _rodar() -> tuple[T, Ambiente]:
        ledger = LedgerMemoria()
        ledger.abrir_tarefa("tarefa", usdc_para_atomico(Decimal(teto)))
        kms = KmsFalso()
        transporte = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transporte, base_url="http://seller") as http:
            pagador = Pagador(http, WalletGuard(ledger, permitidos), ledger, signer_falso(kms))
            amb = Ambiente(Sessao("tarefa", http, pagador, ledger, evidencias), ledger, kms)
            return await corpo(amb), amb

    return asyncio.run(_rodar())


def pedido(origem: str, destino: str, prazo: str, tolerancia: str = "0") -> Pedido:
    return Pedido(
        origem=origem,
        destino=destino,
        peso_kg=Decimal(10),
        volume_m3=Decimal("0.05"),
        prazo_limite=datetime.fromisoformat(prazo).replace(tzinfo=FUSO_BRT),
        data_coleta=COLETA,
        tolerancia_brl=Decimal(tolerancia),
    )


def decidir_com(app: FastAPI, teto: str, p: Pedido, **kw: Any) -> tuple[Decisao, Ambiente]:
    async def corpo(amb: Ambiente) -> Decisao:
        return await decidir(p, amb.sessao)

    return rodar(app, teto, corpo, **kw)


CWB_SEXTA = pedido("SAO", "CWB", "2026-12-18T12:00", tolerancia="10")


def test_compra_util_pontualidade_muda_a_escolha(
    app: FastAPI, facilitador: FacilitadorFalso, tmp_path: Path
) -> None:
    evid = tmp_path / "compras.jsonl"
    d, amb = decidir_com(app, "0.05", CWB_SEXTA, evidencias=evid)

    assert d.escolha is not None
    assert d.escolha.transportadora == "Rodoviário Araucária"
    assert d.dado_decisivo is not None
    assert "mudou a escolha" in d.dado_decisivo
    r = amb.sessao.resumo()
    assert r.gasto_usdc == Decimal("0.05")
    assert [c.oferta for c in r.compras] == [
        "rede-economica",
        "historico-pontualidade",
        "historico-pontualidade",
    ]
    assert all(c.transacao == TX_FALSA for c in r.compras)
    assert r.bloqueios == []
    assert len(facilitador.liquidados) == 3
    # Quem pagou foi a carteira do KMS.
    assert {pl.payload["authorization"]["from"] for pl, _ in facilitador.liquidados} == {
        amb.kms.endereco
    }
    assert len(evid.read_text(encoding="utf-8").splitlines()) == 3


def test_teto_003_bloqueia_a_segunda_pontualidade_antes_de_assinar(
    app: FastAPI, facilitador: FacilitadorFalso
) -> None:
    d, amb = decidir_com(app, "0.03", CWB_SEXTA)

    assert d.escolha is not None
    assert d.escolha.transportadora == "Transportadora Ipê"  # mais barata, sem comparação
    r = amb.sessao.resumo()
    assert r.gasto_usdc == Decimal("0.03")
    (b,) = r.bloqueios
    assert b.oferta == "historico-pontualidade"
    assert "teto insuficiente" in b.motivo
    # 2 compras assinadas e enviadas; a 3ª nunca chegou ao KMS nem ao seller.
    assert amb.kms.assinaturas == 2
    assert len(facilitador.verificados) == 2
    assert any("bloqueado" in o for o in d.observacoes)


def test_catalogo_basta_rota_fora_da_cobertura(app: FastAPI) -> None:
    d, amb = decidir_com(app, "0.05", pedido("RIO", "SAO", "2026-12-18T12:00"))
    assert d.escolha is None
    assert "fora da cobertura" in d.motivo
    assert amb.sessao.resumo().gasto_usdc == 0
    assert amb.kms.assinaturas == 0


def test_catalogo_basta_prazo_impossivel(app: FastAPI) -> None:
    d, amb = decidir_com(app, "0.05", pedido("SAO", "MAO", "2026-12-15T18:00"))
    assert d.escolha is None
    assert "nenhuma transportadora" in d.motivo
    assert amb.sessao.resumo().gasto_usdc == 0


def test_catalogo_basta_unica_transportadora_possivel(app: FastAPI) -> None:
    d, amb = decidir_com(app, "0.05", pedido("SAO", "POA", "2026-12-15T18:00"))
    assert d.escolha is not None
    assert d.escolha.transportadora == "Expresso Colibri"
    assert d.escolha.preco_brl is None
    assert amb.sessao.resumo().gasto_usdc == 0
    assert amb.kms.assinaturas == 0


def test_horario_limite_vai_direto_para_a_expressa(app: FastAPI) -> None:
    d, amb = decidir_com(app, "0.05", pedido("SAO", "RIO", "2026-12-15T12:00"))
    assert d.escolha is not None
    assert d.escolha.transportadora == "Expresso Colibri"
    assert d.escolha.rede == "rede-expressa"
    r = amb.sessao.resumo()
    assert [c.oferta for c in r.compras] == ["rede-expressa"]
    assert r.gasto_usdc == Decimal("0.03")


def test_sem_rival_na_tolerancia_nao_compra_pontualidade(app: FastAPI) -> None:
    d, amb = decidir_com(app, "0.05", pedido("SAO", "CWB", "2026-12-18T12:00", "1"))
    assert d.escolha is not None
    assert d.escolha.transportadora == "Transportadora Ipê"
    assert "tolerância" in d.motivo
    assert amb.sessao.resumo().gasto_usdc == Decimal("0.01")


def test_teto_zero_nao_assina_nada(app: FastAPI, facilitador: FacilitadorFalso) -> None:
    d, amb = decidir_com(app, "0", CWB_SEXTA)
    assert d.escolha is None
    r = amb.sessao.resumo()
    assert r.gasto_usdc == 0
    assert {b.motivo for b in r.bloqueios} == {"compras desativadas (teto 0)"}
    assert amb.kms.assinaturas == 0
    assert facilitador.verificados == []


def test_destinatario_fora_da_allowlist(app: FastAPI, facilitador: FacilitadorFalso) -> None:
    outro = ("0x9999999999999999999999999999999999999999",)
    _, amb = decidir_com(app, "0.05", CWB_SEXTA, permitidos=outro)
    r = amb.sessao.resumo()
    assert r.gasto_usdc == 0
    assert all("allowlist" in b.motivo for b in r.bloqueios)
    assert amb.kms.assinaturas == 0
    assert facilitador.verificados == []


def test_falha_depois_da_autorizacao_libera_a_reserva(
    app: FastAPI, facilitador: FacilitadorFalso
) -> None:
    facilitador.valido = False

    async def corpo(amb: Ambiente) -> Any:
        return await amb.sessao.comprar_informacao("rede-economica", CWB_SEXTA.parametros_cotacao())

    r, amb = rodar(app, "0.05", corpo)
    assert r.status == "erro"
    assert "pagamento não aceito" in (r.motivo or "")
    assert "invalid_signature" in (r.motivo or "")
    saldo = amb.ledger.saldo("tarefa")
    assert (saldo.confirmado, saldo.reservado, saldo.disponivel) == (0, 0, 50_000)
    (reserva,) = amb.ledger.reservas("tarefa")
    assert reserva.status == "liberada"


def test_carteira_sem_usdc_e_erro_do_seller_e_nao_bloqueio_do_teto(
    app: FastAPI, facilitador: FacilitadorFalso
) -> None:
    facilitador.valido = False
    facilitador.motivo_invalido = "insufficient_funds"

    async def corpo(amb: Ambiente) -> Any:
        return await amb.sessao.comprar_informacao("rede-expressa", CWB_SEXTA.parametros_cotacao())

    r, amb = rodar(app, "1", corpo)
    assert r.status == "erro"
    assert "insufficient_funds" in (r.motivo or "")
    assert "carteira do buyer" in (r.motivo or "")
    assert "não o teto da tarefa" in (r.motivo or "")
    assert "carteira pagadora 0x" in (r.motivo or "")
    # O teto continua livre: a ferramenta diz isso ao modelo para ele não chamar de orçamento.
    assert r.teto_da_tarefa_livre_usdc == "1"
    assert amb.sessao.falhas == [{"oferta": "rede-expressa", "motivo": r.motivo}]
    assert amb.ledger.bloqueios("tarefa") == []
    assert '"teto_da_tarefa_livre_usdc": "1"' in r.para_json()


def test_liquidacao_falhou_no_facilitador_mostra_o_motivo_real(
    app: FastAPI, facilitador: FacilitadorFalso
) -> None:
    # Ex.: o facilitador público sem ETH de gas. A verificação passa; só o envio falha.
    facilitador.falha_liquidacao = "transaction_failed"

    async def corpo(amb: Ambiente) -> Any:
        return await amb.sessao.comprar_informacao("rede-economica", CWB_SEXTA.parametros_cotacao())

    r, amb = rodar(app, "0.5", corpo)
    assert r.status == "erro"
    motivo = r.motivo or ""
    assert "liquidação falhou no facilitador: transaction_failed" in motivo
    assert "insufficient funds for gas" in motivo
    assert "não é o saldo de USDC da carteira" in motivo
    assert "carteira do buyer não" not in motivo
    assert r.teto_da_tarefa_livre_usdc == "0.5"
    saldo = amb.ledger.saldo("tarefa")
    assert (saldo.confirmado, saldo.reservado) == (0, 0)
    (reserva,) = amb.ledger.reservas("tarefa")
    assert reserva.status == "liberada"


def test_recurso_fora_da_cobertura_libera_a_reserva(app: FastAPI) -> None:
    async def corpo(amb: Ambiente) -> Any:
        return await amb.sessao.comprar_informacao(
            "historico-pontualidade", {"transportadora": "Inexistente", "rota": "SAO-RIO"}
        )

    r, amb = rodar(app, "0.05", corpo)
    assert r.status == "erro"
    assert amb.ledger.saldo("tarefa").disponivel == 20_000 + 30_000


@pytest.mark.parametrize(
    ("oferta", "params", "trecho"),
    [
        ("nao-existe", {}, "inexistente"),
        ("rede-economica", {"origem": "SAO"}, "faltando"),
        (
            "rede-economica",
            {"origem": "SAO", "destino": "RIO", "peso_kg": 1, "volume_m3": 1, "valor": 999},
            "não permitidos ['valor']",
        ),
    ],
)
def test_parametros_invalidos_nao_compram(
    app: FastAPI, oferta: str, params: dict[str, Any], trecho: str
) -> None:
    async def corpo(amb: Ambiente) -> Any:
        return await amb.sessao.comprar_informacao(oferta, params)

    r, amb = rodar(app, "0.05", corpo)
    assert r.status == "erro"
    assert trecho in (r.motivo or "")
    assert amb.kms.assinaturas == 0


def test_seller_fora_do_ar_vira_erro(app: FastAPI) -> None:
    async def corpo(amb: Ambiente) -> Any:
        async def cai(*_: Any, **__: Any) -> httpx.Response:
            raise httpx.ConnectError("sem rede")

        amb.sessao.http.request = cai  # type: ignore[method-assign]
        return await amb.sessao.comprar_informacao("rede-economica", CWB_SEXTA.parametros_cotacao())

    r, _ = rodar(app, "0.05", corpo)
    assert r.status == "erro"
    assert "ConnectError" in (r.motivo or "")
