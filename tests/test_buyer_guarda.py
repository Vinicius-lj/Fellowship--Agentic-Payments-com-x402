"""WalletGuard: casos de bloqueio obrigatórios (nada reservado, bloqueio registrado)."""

import pytest
from x402.schemas import PaymentRequired, PaymentRequirements

from buyer.guarda import CompraBloqueadaError, WalletGuard
from buyer.orcamento import LedgerMemoria
from logistica_core.catalogo import oferta
from logistica_core.x402_rede import REDE, USDC_BASE_SEPOLIA
from tests.conftest import PAY_TO_TESTE

ECONOMICA = oferta("rede-economica")
TAREFA = "t"


def requisito(**mudancas: str) -> PaymentRequirements:
    base = PaymentRequirements(
        scheme="exact",
        network=REDE,
        asset=USDC_BASE_SEPOLIA,
        amount="10000",
        pay_to=PAY_TO_TESTE,
        max_timeout_seconds=120,
    )
    return base.model_copy(update=mudancas)


def montar(teto: int = 50_000) -> tuple[WalletGuard, LedgerMemoria]:
    ledger = LedgerMemoria()
    ledger.abrir_tarefa(TAREFA, teto)
    return WalletGuard(ledger, [PAY_TO_TESTE]), ledger


def test_autoriza_e_reserva() -> None:
    guarda, ledger = montar()
    aut = guarda.autorizar(TAREFA, ECONOMICA, PaymentRequired(accepts=[requisito()]))
    assert aut.valor == 10_000
    assert ledger.saldo(TAREFA).reservado == 10_000
    assert ledger.bloqueios(TAREFA) == []


def test_escolhe_o_requisito_valido_entre_varios() -> None:
    guarda, _ = montar()
    pr = PaymentRequired(accepts=[requisito(network="eip155:8453"), requisito()])
    assert guarda.autorizar(TAREFA, ECONOMICA, pr).requisito.network == REDE


@pytest.mark.parametrize(
    ("mudanca", "motivo"),
    [
        ({"network": "eip155:8453"}, "rede"),
        ({"asset": "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"}, "ativo"),
        ({"pay_to": "0x9999999999999999999999999999999999999999"}, "allowlist"),
        ({"amount": "1000000"}, "valor"),
        ({"amount": "9999"}, "valor"),
        ({"scheme": "upto"}, "esquema"),
    ],
)
def test_bloqueia_oferta_divergente(mudanca: dict[str, str], motivo: str) -> None:
    guarda, ledger = montar()
    with pytest.raises(CompraBloqueadaError, match=motivo):
        guarda.autorizar(TAREFA, ECONOMICA, PaymentRequired(accepts=[requisito(**mudanca)]))
    assert ledger.saldo(TAREFA).reservado == 0
    (b,) = ledger.bloqueios(TAREFA)
    assert motivo in b.motivo


def test_bloqueia_402_sem_requisitos() -> None:
    guarda, ledger = montar()
    with pytest.raises(CompraBloqueadaError, match="vazia"):
        guarda.autorizar(TAREFA, ECONOMICA, PaymentRequired(accepts=[]))
    assert len(ledger.bloqueios(TAREFA)) == 1


def test_bloqueia_por_saldo() -> None:
    guarda, ledger = montar(teto=5_000)
    with pytest.raises(CompraBloqueadaError, match="teto insuficiente"):
        guarda.autorizar(TAREFA, ECONOMICA, PaymentRequired(accepts=[requisito()]))
    assert ledger.saldo(TAREFA).reservado == 0


def test_teto_zero_desativa() -> None:
    guarda, _ = montar(teto=0)
    with pytest.raises(CompraBloqueadaError, match="desativadas"):
        guarda.autorizar(TAREFA, ECONOMICA, PaymentRequired(accepts=[requisito()]))


@pytest.mark.parametrize(
    "permitidos", [[], ["nao-e-endereco"], ["0x0000000000000000000000000000000000000000"]]
)
def test_allowlist_invalida(permitidos: list[str]) -> None:
    with pytest.raises(ValueError, match=r"allowlist|destinatário"):
        WalletGuard(LedgerMemoria(), permitidos)


def test_allowlist_ignora_caixa() -> None:
    guarda, _ = montar()
    pr = PaymentRequired(accepts=[requisito(pay_to=PAY_TO_TESTE.upper().replace("0X", "0x"))])
    assert guarda.autorizar(TAREFA, ECONOMICA, pr).valor == 10_000
