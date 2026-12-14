"""Fonte simulada (usada pelos testes dos cenários na AWS) respeita o teto do ledger."""

import asyncio
from datetime import datetime
from decimal import Decimal

from buyer.estrategia import decidir
from buyer.orcamento import LedgerMemoria
from buyer.pedido import FUSO_BRT, Pedido
from logistica_core.x402_rede import atomico_para_usdc, usdc_para_atomico
from tests.fonte_simulada import COLETA, FonteSimulada

CWB = Pedido(
    "SAO",
    "CWB",
    Decimal(10),
    Decimal("0.05"),
    datetime(2026, 12, 18, 12, 0, tzinfo=FUSO_BRT),
    COLETA,
    Decimal(10),
)


def _rodar(teto: str) -> tuple[str | None, Decimal, int]:
    ledger = LedgerMemoria()
    ledger.abrir_tarefa("t", usdc_para_atomico(Decimal(teto)))
    fonte = FonteSimulada("t", ledger)
    d = asyncio.run(decidir(CWB, fonte))
    gasto = atomico_para_usdc(ledger.saldo("t").confirmado)
    return (d.escolha.transportadora if d.escolha else None), gasto, fonte.bloqueios


def test_teto_do_backend_decide() -> None:
    assert _rodar("0.05") == ("Rodoviário Araucária", Decimal("0.05"), 0)
    assert _rodar("0.03") == ("Transportadora Ipê", Decimal("0.03"), 1)
    assert _rodar("0") == (None, Decimal(0), 2)  # econômica e expressa bloqueadas


def test_fora_de_cobertura_nao_cobra() -> None:
    ledger = LedgerMemoria()
    ledger.abrir_tarefa("t", 50_000)
    r = asyncio.run(
        FonteSimulada("t", ledger).comprar_informacao(
            "rede-expressa", {"origem": "SAO", "destino": "REC", "peso_kg": 10, "volume_m3": 0.05}
        )
    )
    assert r.status == "erro"
    assert ledger.saldo("t").confirmado == ledger.saldo("t").reservado == 0
