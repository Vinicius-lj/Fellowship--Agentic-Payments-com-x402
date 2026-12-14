"""Ledger de orçamento por tarefa: teto, reservas pendentes e gastos confirmados.

Valores sempre em unidades atômicas de USDC (6 casas, ``int``), nunca ``float``.
Invariante: ``disponivel = teto - confirmado - reservado`` e ``disponivel >= 0``.

O teto é gravado UMA vez, ao abrir a tarefa (pelo backend: CLI ou Opções avançadas). Não
existe operação que altere o teto de uma tarefa aberta, então nada que o modelo diga ou faça
depois consegue aumentá-lo.

Duas implementações com o mesmo contrato (``Ledger``):
- ``LedgerMemoria``: um processo, protegido por lock (CLI local e testes).
- ``LedgerDynamo``: DynamoDB com escrita condicional em transação (Lambda, Fase 4).
"""

import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal, Protocol

from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

if TYPE_CHECKING:
    from mypy_boto3_dynamodb.service_resource import Table

StatusReserva = Literal["pendente", "confirmada", "liberada"]


class OrcamentoError(RuntimeError):
    """Base dos erros do ledger."""


class SaldoInsuficienteError(OrcamentoError):
    """A reserva excederia o teto da tarefa (ou o teto é 0: compras desativadas)."""


class TarefaJaExisteError(OrcamentoError):
    """Tentativa de reabrir uma tarefa: o teto não pode ser regravado."""


class TarefaInexistenteError(OrcamentoError):
    """Operação numa tarefa que não foi aberta pelo backend."""


class ReservaInvalidaError(OrcamentoError):
    """Reserva inexistente ou que já saiu do estado pendente."""


@dataclass(frozen=True, slots=True)
class Saldo:
    teto: int
    confirmado: int
    reservado: int

    @property
    def disponivel(self) -> int:
        return self.teto - self.confirmado - self.reservado


@dataclass(frozen=True, slots=True)
class Reserva:
    id: str
    oferta: str
    valor: int
    status: StatusReserva
    transacao: str | None = None


@dataclass(frozen=True, slots=True)
class Bloqueio:
    quando: str
    oferta: str
    motivo: str


def nova_reserva_id() -> str:
    """Id ordenável pelo momento da reserva (nanossegundos + sufixo aleatório).

    O DynamoDB guarda as reservas num mapa sem ordem; ordenar pelo id devolve as compras na
    ordem em que aconteceram (o frontend lista nessa ordem).
    """
    return f"{time.time_ns():020d}{uuid.uuid4().hex[:12]}"


def _agora() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Ledger(Protocol):
    def abrir_tarefa(self, tarefa_id: str, teto: int) -> None: ...
    def reservar(self, tarefa_id: str, reserva_id: str, oferta: str, valor: int) -> None: ...
    def confirmar(self, tarefa_id: str, reserva_id: str, transacao: str) -> None: ...
    def liberar(self, tarefa_id: str, reserva_id: str) -> None: ...
    def registrar_bloqueio(self, tarefa_id: str, oferta: str, motivo: str) -> None: ...
    def saldo(self, tarefa_id: str) -> Saldo: ...
    def reservas(self, tarefa_id: str) -> list[Reserva]: ...
    def bloqueios(self, tarefa_id: str) -> list[Bloqueio]: ...


def _validar_valor(valor: int) -> None:
    if valor <= 0:
        raise ValueError("valor da reserva precisa ser positivo")


@dataclass
class _TarefaMemoria:
    teto: int
    confirmado: int = 0
    reservado: int = 0
    reservas: dict[str, Reserva] = field(default_factory=dict)
    bloqueios: list[Bloqueio] = field(default_factory=list)


class LedgerMemoria:
    """Ledger em memória. Um lock serializa reserva/confirmação/liberação."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._tarefas: dict[str, _TarefaMemoria] = {}

    def _tarefa(self, tarefa_id: str) -> _TarefaMemoria:
        try:
            return self._tarefas[tarefa_id]
        except KeyError:
            raise TarefaInexistenteError(tarefa_id) from None

    def abrir_tarefa(self, tarefa_id: str, teto: int) -> None:
        if teto < 0:
            raise ValueError("teto não pode ser negativo")
        with self._lock:
            if tarefa_id in self._tarefas:
                raise TarefaJaExisteError(tarefa_id)
            self._tarefas[tarefa_id] = _TarefaMemoria(teto=teto)

    def reservar(self, tarefa_id: str, reserva_id: str, oferta: str, valor: int) -> None:
        _validar_valor(valor)
        with self._lock:
            t = self._tarefa(tarefa_id)
            if reserva_id in t.reservas:
                raise ReservaInvalidaError(f"reserva {reserva_id} já existe")
            if t.teto - t.confirmado - t.reservado < valor:
                raise SaldoInsuficienteError(
                    f"saldo {t.teto - t.confirmado - t.reservado} < valor {valor}"
                )
            t.reservado += valor
            t.reservas[reserva_id] = Reserva(reserva_id, oferta, valor, "pendente")

    def _pendente(self, t: _TarefaMemoria, reserva_id: str) -> Reserva:
        r = t.reservas.get(reserva_id)
        if r is None or r.status != "pendente":
            raise ReservaInvalidaError(f"reserva {reserva_id} não está pendente")
        return r

    def confirmar(self, tarefa_id: str, reserva_id: str, transacao: str) -> None:
        with self._lock:
            t = self._tarefa(tarefa_id)
            r = self._pendente(t, reserva_id)
            t.reservado -= r.valor
            t.confirmado += r.valor
            t.reservas[reserva_id] = Reserva(r.id, r.oferta, r.valor, "confirmada", transacao)

    def liberar(self, tarefa_id: str, reserva_id: str) -> None:
        with self._lock:
            t = self._tarefa(tarefa_id)
            r = self._pendente(t, reserva_id)
            t.reservado -= r.valor
            t.reservas[reserva_id] = Reserva(r.id, r.oferta, r.valor, "liberada")

    def registrar_bloqueio(self, tarefa_id: str, oferta: str, motivo: str) -> None:
        with self._lock:
            self._tarefa(tarefa_id).bloqueios.append(Bloqueio(_agora(), oferta, motivo))

    def saldo(self, tarefa_id: str) -> Saldo:
        with self._lock:
            t = self._tarefa(tarefa_id)
            return Saldo(t.teto, t.confirmado, t.reservado)

    def reservas(self, tarefa_id: str) -> list[Reserva]:
        with self._lock:
            return list(self._tarefa(tarefa_id).reservas.values())

    def bloqueios(self, tarefa_id: str) -> list[Bloqueio]:
        with self._lock:
            return list(self._tarefa(tarefa_id).bloqueios)


# --- DynamoDB ------------------------------------------------------------------------------
#
# Tabela com chave composta: ``pk`` = id da tarefa, ``sk`` = tipo do item.
#   sk = "TAREFA"             teto, confirmado, reservado, disponivel e o mapa ``reservas``
#   sk = "BLOQUEIO#<ts>#<id>" oferta, motivo (só auditoria, não mexe em saldo)
#
# Reservas vivem DENTRO do item da tarefa, então cada mudança de saldo é um único UpdateItem
# condicional, atômico por definição. DynamoDB não faz aritmética em ConditionExpression, por
# isso ``disponivel`` é um atributo próprio e a reserva só passa com ``disponivel >= :v``.
# Uma tarefa tem poucas consultas (teto máximo de 1 USDC), longe do limite de 400 KB do item.

SK_TAREFA = "TAREFA"
_FALHA_CONDICAO = "ConditionalCheckFailedException"


def _falhou_condicao(erro: ClientError) -> bool:
    return erro.response["Error"]["Code"] == _FALHA_CONDICAO


class LedgerDynamo:
    """Ledger no DynamoDB. Toda mudança de saldo é um UpdateItem condicional."""

    def __init__(self, tabela: "Table") -> None:
        self._tabela = tabela

    def _chave(self, tarefa_id: str) -> dict[str, str]:
        return {"pk": tarefa_id, "sk": SK_TAREFA}

    def _item(self, tarefa_id: str) -> dict[str, Any]:
        item = self._tabela.get_item(Key=self._chave(tarefa_id), ConsistentRead=True).get("Item")
        if item is None:
            raise TarefaInexistenteError(tarefa_id)
        return dict(item)

    def abrir_tarefa(self, tarefa_id: str, teto: int) -> None:
        if teto < 0:
            raise ValueError("teto não pode ser negativo")
        try:
            self._tabela.put_item(
                Item={
                    **self._chave(tarefa_id),
                    "teto": teto,
                    "confirmado": 0,
                    "reservado": 0,
                    "disponivel": teto,
                    "reservas": {},
                    "criada_em": _agora(),
                },
                ConditionExpression="attribute_not_exists(pk)",
            )
        except ClientError as e:
            if _falhou_condicao(e):
                raise TarefaJaExisteError(tarefa_id) from None
            raise

    def reservar(self, tarefa_id: str, reserva_id: str, oferta: str, valor: int) -> None:
        _validar_valor(valor)
        try:
            self._tabela.update_item(
                Key=self._chave(tarefa_id),
                UpdateExpression=(
                    "SET disponivel = disponivel - :v, reservado = reservado + :v, "
                    "reservas.#id = :reserva"
                ),
                ConditionExpression=(
                    "attribute_exists(pk) AND disponivel >= :v "
                    "AND attribute_not_exists(reservas.#id)"
                ),
                ExpressionAttributeNames={"#id": reserva_id},
                ExpressionAttributeValues={
                    ":v": valor,
                    ":reserva": {
                        "oferta": oferta,
                        "valor": valor,
                        "status": "pendente",
                        "criada_em": _agora(),
                    },
                },
            )
        except ClientError as e:
            if not _falhou_condicao(e):
                raise
            item = self._item(tarefa_id)  # tarefa inexistente vira TarefaInexistenteError
            if reserva_id in item.get("reservas", {}):
                raise ReservaInvalidaError(f"reserva {reserva_id} já existe") from None
            raise SaldoInsuficienteError(f"saldo insuficiente para {valor}") from None

    def _fechar(
        self, tarefa_id: str, reserva_id: str, status: StatusReserva, transacao: str | None
    ) -> None:
        reserva = self._item(tarefa_id).get("reservas", {}).get(reserva_id)
        if reserva is None or reserva.get("status") != "pendente":
            raise ReservaInvalidaError(f"reserva {reserva_id} não está pendente")
        valor = int(str(reserva["valor"]))
        destino = "confirmado" if status == "confirmada" else "disponivel"
        expressao = f"SET reservado = reservado - :v, {destino} = {destino} + :v, #r.#id.#st = :st"
        valores: dict[str, Any] = {":v": valor, ":st": status, ":pend": "pendente"}
        if transacao is not None:
            expressao += ", #r.#id.transacao = :tx"
            valores[":tx"] = transacao
        try:
            self._tabela.update_item(
                Key=self._chave(tarefa_id),
                UpdateExpression=expressao,
                # Só fecha se ainda estiver pendente e com o mesmo valor lido: sem dupla baixa.
                ConditionExpression="#r.#id.#st = :pend AND #r.#id.valor = :v",
                ExpressionAttributeNames={"#r": "reservas", "#id": reserva_id, "#st": "status"},
                ExpressionAttributeValues=valores,
            )
        except ClientError as e:
            if _falhou_condicao(e):
                raise ReservaInvalidaError(f"reserva {reserva_id} não está pendente") from None
            raise

    def confirmar(self, tarefa_id: str, reserva_id: str, transacao: str) -> None:
        self._fechar(tarefa_id, reserva_id, "confirmada", transacao)

    def liberar(self, tarefa_id: str, reserva_id: str) -> None:
        self._fechar(tarefa_id, reserva_id, "liberada", None)

    def registrar_bloqueio(self, tarefa_id: str, oferta: str, motivo: str) -> None:
        self._item(tarefa_id)
        quando = _agora()
        self._tabela.put_item(
            Item={
                "pk": tarefa_id,
                "sk": f"BLOQUEIO#{quando}#{uuid.uuid4().hex[:8]}",
                "quando": quando,
                "oferta": oferta,
                "motivo": motivo,
            }
        )

    def saldo(self, tarefa_id: str) -> Saldo:
        item = self._item(tarefa_id)
        return Saldo(
            teto=int(str(item["teto"])),
            confirmado=int(str(item["confirmado"])),
            reservado=int(str(item["reservado"])),
        )

    def reservas(self, tarefa_id: str) -> list[Reserva]:
        return [
            Reserva(
                id=reserva_id,
                oferta=str(r["oferta"]),
                valor=int(str(r["valor"])),
                status=r["status"],
                transacao=str(r["transacao"]) if "transacao" in r else None,
            )
            for reserva_id, r in sorted(self._item(tarefa_id).get("reservas", {}).items())
        ]

    def bloqueios(self, tarefa_id: str) -> list[Bloqueio]:
        resp = self._tabela.query(
            KeyConditionExpression=Key("pk").eq(tarefa_id) & Key("sk").begins_with("BLOQUEIO#"),
            ConsistentRead=True,
        )
        return [
            Bloqueio(str(i["quando"]), str(i["oferta"]), str(i["motivo"]))
            for i in resp.get("Items", [])
        ]
