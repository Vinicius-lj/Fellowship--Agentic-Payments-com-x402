"""Tarefas do buyer na nuvem e a configuração de teto de cada usuário (DynamoDB).

Usa a mesma tabela do ledger (``orcamento.LedgerDynamo``), com outros valores de ``sk``:

    pk = <tarefa_id>          sk = "PEDIDO"   dono, status, modo, pedido, resultado
    pk = "USUARIO#<sub>"      sk = "CONFIG"   teto_usdc (Opções avançadas)

O teto da tarefa NÃO fica aqui: ele é gravado uma vez no item ``TAREFA`` do ledger, quando a
API abre a tarefa. O worker que executa a compra lê só o id da tarefa e nunca recebe teto.
Pedido e resultado ficam como JSON em texto para não depender de ``float`` no DynamoDB.
"""

import json
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Literal, cast

from botocore.exceptions import ClientError

if TYPE_CHECKING:
    from mypy_boto3_dynamodb.service_resource import Table

StatusTarefa = Literal["pendente", "executando", "concluida", "erro"]
ModoTarefa = Literal["regras", "agente"]

ID_TAREFA = re.compile(r"^tarefa-[0-9a-f]{32}$")
"""Formato do id gerado pela API; qualquer outro valor é recusado antes de tocar o DynamoDB."""

SK_PEDIDO = "PEDIDO"
SK_CONFIG = "CONFIG"
_FALHA_CONDICAO = "ConditionalCheckFailedException"


class TarefaNaoEncontradaError(LookupError):
    """Tarefa inexistente (ou de outro usuário, para quem pergunta)."""


class TransicaoInvalidaError(RuntimeError):
    """A tarefa não está no estado esperado (ex.: worker invocado duas vezes)."""


@dataclass(frozen=True, slots=True)
class RegistroTarefa:
    tarefa_id: str
    dono: str
    status: StatusTarefa
    modo: ModoTarefa
    pedido: dict[str, Any]
    criada_em: str
    resultado: dict[str, Any] | None = None
    atualizada_em: str | None = None


def novo_id_tarefa() -> str:
    return f"tarefa-{uuid.uuid4().hex}"


def _agora() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _chave_usuario(dono: str) -> dict[str, str]:
    return {"pk": f"USUARIO#{dono}", "sk": SK_CONFIG}


def _registro(item: dict[str, Any]) -> RegistroTarefa:
    bruto = item.get("resultado")
    return RegistroTarefa(
        tarefa_id=str(item["pk"]),
        dono=str(item["dono"]),
        status=cast(StatusTarefa, item["status"]),
        modo=cast(ModoTarefa, item["modo"]),
        pedido=json.loads(str(item["pedido"])),
        criada_em=str(item["criada_em"]),
        resultado=json.loads(str(bruto)) if bruto is not None else None,
        atualizada_em=str(item["atualizada_em"]) if "atualizada_em" in item else None,
    )


class RepositorioTarefas:
    def __init__(self, tabela: "Table") -> None:
        self._tabela = tabela

    # --- Opções avançadas: teto por usuário -------------------------------------------------

    def teto_do_usuario(self, dono: str) -> Decimal | None:
        item = self._tabela.get_item(Key=_chave_usuario(dono), ConsistentRead=True).get("Item")
        return None if item is None else Decimal(str(item["teto_usdc"]))

    def definir_teto(self, dono: str, teto_usdc: Decimal) -> None:
        """Grava o teto das PRÓXIMAS tarefas. Tarefas já abertas mantêm o teto do ledger."""
        self._tabela.put_item(
            Item={**_chave_usuario(dono), "teto_usdc": str(teto_usdc), "atualizado_em": _agora()}
        )

    # --- Ciclo de vida da tarefa ------------------------------------------------------------

    def criar(self, tarefa_id: str, dono: str, modo: ModoTarefa, pedido: dict[str, Any]) -> None:
        self._tabela.put_item(
            Item={
                "pk": tarefa_id,
                "sk": SK_PEDIDO,
                "dono": dono,
                "status": "pendente",
                "modo": modo,
                "pedido": json.dumps(pedido, ensure_ascii=False, sort_keys=True),
                "criada_em": _agora(),
            },
            ConditionExpression="attribute_not_exists(pk)",
        )

    def obter(self, tarefa_id: str) -> RegistroTarefa:
        if not ID_TAREFA.match(tarefa_id):
            raise TarefaNaoEncontradaError(tarefa_id)
        item = self._tabela.get_item(
            Key={"pk": tarefa_id, "sk": SK_PEDIDO}, ConsistentRead=True
        ).get("Item")
        if item is None:
            raise TarefaNaoEncontradaError(tarefa_id)
        return _registro(dict(item))

    def _transicao(
        self, tarefa_id: str, de: StatusTarefa, para: StatusTarefa, resultado: Any = None
    ) -> RegistroTarefa:
        expressao = "SET #st = :para, atualizada_em = :agora"
        valores: dict[str, Any] = {":de": de, ":para": para, ":agora": _agora()}
        if resultado is not None:
            expressao += ", resultado = :res"
            valores[":res"] = json.dumps(resultado, ensure_ascii=False, default=str)
        try:
            resp = self._tabela.update_item(
                Key={"pk": tarefa_id, "sk": SK_PEDIDO},
                UpdateExpression=expressao,
                ConditionExpression="attribute_exists(pk) AND #st = :de",
                ExpressionAttributeNames={"#st": "status"},
                ExpressionAttributeValues=valores,
                ReturnValues="ALL_NEW",
            )
        except ClientError as e:
            if e.response["Error"]["Code"] == _FALHA_CONDICAO:
                raise TransicaoInvalidaError(f"tarefa {tarefa_id} não está {de}") from None
            raise
        return _registro(dict(resp["Attributes"]))

    def iniciar(self, tarefa_id: str) -> RegistroTarefa:
        """pendente -> executando. Uma segunda execução da mesma tarefa falha aqui."""
        return self._transicao(tarefa_id, "pendente", "executando")

    def concluir(self, tarefa_id: str, resultado: dict[str, Any]) -> RegistroTarefa:
        return self._transicao(tarefa_id, "executando", "concluida", resultado)

    def falhar(self, tarefa_id: str, de: StatusTarefa, motivo: str) -> RegistroTarefa:
        return self._transicao(tarefa_id, de, "erro", {"erro": motivo})
