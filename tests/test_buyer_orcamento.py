"""Ledger de orçamento: mesmo contrato em memória e no DynamoDB (moto)."""

import threading
from collections.abc import Iterator

import boto3
import pytest
from moto import mock_aws

from buyer import orcamento
from buyer.orcamento import Ledger, LedgerDynamo, LedgerMemoria

TAREFA = "tarefa-1"


@pytest.fixture
def tabela_dynamo(monkeypatch: pytest.MonkeyPatch) -> Iterator[LedgerDynamo]:
    for var in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        monkeypatch.setenv(var, "teste")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    with mock_aws():
        ddb = boto3.resource("dynamodb", region_name="us-east-1")
        tabela = ddb.create_table(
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
        yield LedgerDynamo(tabela)


@pytest.fixture(params=["memoria", "dynamo"])
def ledger(request: pytest.FixtureRequest) -> Ledger:
    if request.param == "memoria":
        return LedgerMemoria()
    dynamo: LedgerDynamo = request.getfixturevalue("tabela_dynamo")
    return dynamo


def test_reserva_confirma_e_libera(ledger: Ledger) -> None:
    ledger.abrir_tarefa(TAREFA, 50_000)
    ledger.reservar(TAREFA, "r1", "rede-economica", 10_000)
    ledger.reservar(TAREFA, "r2", "historico-pontualidade", 20_000)
    s = ledger.saldo(TAREFA)
    assert (s.teto, s.confirmado, s.reservado, s.disponivel) == (50_000, 0, 30_000, 20_000)

    ledger.confirmar(TAREFA, "r1", "0xabc")
    ledger.liberar(TAREFA, "r2")
    s = ledger.saldo(TAREFA)
    assert (s.confirmado, s.reservado, s.disponivel) == (10_000, 0, 40_000)

    por_id = {r.id: r for r in ledger.reservas(TAREFA)}
    assert por_id["r1"].status == "confirmada"
    assert por_id["r1"].transacao == "0xabc"
    assert por_id["r2"].status == "liberada"
    assert por_id["r2"].transacao is None


def test_bloqueia_quando_excede_o_teto(ledger: Ledger) -> None:
    ledger.abrir_tarefa(TAREFA, 30_000)
    ledger.reservar(TAREFA, "r1", "rede-economica", 10_000)
    ledger.reservar(TAREFA, "r2", "historico-pontualidade", 20_000)
    with pytest.raises(orcamento.SaldoInsuficienteError):
        ledger.reservar(TAREFA, "r3", "historico-pontualidade", 20_000)
    assert ledger.saldo(TAREFA).disponivel == 0
    assert {r.id for r in ledger.reservas(TAREFA)} == {"r1", "r2"}


def test_reserva_pendente_conta_contra_o_saldo(ledger: Ledger) -> None:
    ledger.abrir_tarefa(TAREFA, 10_000)
    ledger.reservar(TAREFA, "r1", "rede-economica", 10_000)
    with pytest.raises(orcamento.SaldoInsuficienteError):
        ledger.reservar(TAREFA, "r2", "rede-economica", 10_000)


def test_teto_zero_desativa_compras(ledger: Ledger) -> None:
    ledger.abrir_tarefa(TAREFA, 0)
    with pytest.raises(orcamento.SaldoInsuficienteError):
        ledger.reservar(TAREFA, "r1", "rede-economica", 10_000)


def test_teto_nao_pode_ser_regravado(ledger: Ledger) -> None:
    ledger.abrir_tarefa(TAREFA, 10_000)
    with pytest.raises(orcamento.TarefaJaExisteError):
        ledger.abrir_tarefa(TAREFA, 1_000_000)
    assert ledger.saldo(TAREFA).teto == 10_000


def test_teto_negativo_e_valor_invalido(ledger: Ledger) -> None:
    with pytest.raises(ValueError, match="negativo"):
        ledger.abrir_tarefa(TAREFA, -1)
    ledger.abrir_tarefa(TAREFA, 10_000)
    with pytest.raises(ValueError, match="positivo"):
        ledger.reservar(TAREFA, "r1", "rede-economica", 0)


def test_tarefa_inexistente(ledger: Ledger) -> None:
    with pytest.raises(orcamento.TarefaInexistenteError):
        ledger.saldo("nao-existe")
    with pytest.raises(orcamento.TarefaInexistenteError):
        ledger.reservar("nao-existe", "r1", "rede-economica", 10_000)


def test_reserva_so_fecha_uma_vez(ledger: Ledger) -> None:
    ledger.abrir_tarefa(TAREFA, 50_000)
    ledger.reservar(TAREFA, "r1", "rede-economica", 10_000)
    ledger.confirmar(TAREFA, "r1", "0xabc")
    with pytest.raises(orcamento.ReservaInvalidaError):
        ledger.confirmar(TAREFA, "r1", "0xabc")
    with pytest.raises(orcamento.ReservaInvalidaError):
        ledger.liberar(TAREFA, "r1")
    with pytest.raises(orcamento.ReservaInvalidaError):
        ledger.liberar(TAREFA, "nao-existe")
    assert ledger.saldo(TAREFA).confirmado == 10_000


def test_reserva_id_repetido(ledger: Ledger) -> None:
    ledger.abrir_tarefa(TAREFA, 50_000)
    ledger.reservar(TAREFA, "r1", "rede-economica", 10_000)
    with pytest.raises(orcamento.ReservaInvalidaError):
        ledger.reservar(TAREFA, "r1", "rede-economica", 10_000)
    assert ledger.saldo(TAREFA).reservado == 10_000


def test_bloqueios_registrados(ledger: Ledger) -> None:
    ledger.abrir_tarefa(TAREFA, 0)
    ledger.registrar_bloqueio(TAREFA, "rede-expressa", "teto insuficiente")
    (b,) = ledger.bloqueios(TAREFA)
    assert (b.oferta, b.motivo) == ("rede-expressa", "teto insuficiente")


def test_concorrencia_nunca_estoura_o_teto() -> None:
    """50 reservas simultâneas de 0,01 num teto de 0,05: exatamente 5 passam."""
    ledger = LedgerMemoria()
    ledger.abrir_tarefa(TAREFA, 50_000)
    largada = threading.Barrier(50)
    ok: list[int] = []

    def tentar(i: int) -> None:
        largada.wait()
        try:
            ledger.reservar(TAREFA, f"r{i}", "rede-economica", 10_000)
            ok.append(i)
        except orcamento.SaldoInsuficienteError:
            pass

    threads = [threading.Thread(target=tentar, args=(i,)) for i in range(50)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(ok) == 5
    assert ledger.saldo(TAREFA).disponivel == 0


def test_dynamo_condicao_no_servidor(tabela_dynamo: LedgerDynamo) -> None:
    """Dois clientes sobre a mesma tabela: a condição do DynamoDB é quem segura o teto."""
    outro = LedgerDynamo(tabela_dynamo._tabela)
    tabela_dynamo.abrir_tarefa(TAREFA, 30_000)
    tabela_dynamo.reservar(TAREFA, "a", "rede-expressa", 30_000)
    with pytest.raises(orcamento.SaldoInsuficienteError):
        outro.reservar(TAREFA, "b", "rede-economica", 10_000)


def test_reservas_voltam_na_ordem_em_que_foram_feitas(tabela_dynamo: LedgerDynamo) -> None:
    from buyer.orcamento import nova_reserva_id

    ids = [nova_reserva_id() for _ in range(3)]
    assert ids == sorted(ids)
    tabela_dynamo.abrir_tarefa("tarefa", 100_000)
    ofertas = ["rede-economica", "historico-pontualidade", "rede-expressa"]
    for oferta, rid in zip(ofertas, ids, strict=True):
        tabela_dynamo.reservar("tarefa", rid, oferta, 10_000)
    assert [r.oferta for r in tabela_dynamo.reservas("tarefa")] == ofertas
