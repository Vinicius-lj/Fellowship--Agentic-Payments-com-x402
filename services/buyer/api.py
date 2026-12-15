"""API do buyer no AWS Lambda (API Gateway HTTP API com autorizador JWT do Cognito).

Rotas (todas exigem token de acesso; o API Gateway responde 401 antes de chegar aqui, e este
handler repete a checagem por defesa em profundidade):

    GET  /config            teto das próximas tarefas do usuário (Opções avançadas)
    PUT  /config            {"teto_usdc": "0.05"}; 0 desativa compras; máximo 1 USDC
    POST /tarefas           cria a tarefa, grava o teto no ledger e dispara o worker -> 202
    GET  /tarefas/{id}      status, resultado e total gasto (lido do ledger); só do dono

O corpo de ``POST /tarefas`` não aceita teto, valor, destinatário nem rede (``extra=forbid``):
o teto vem SÓ da configuração do usuário no backend. O worker recebe apenas o id da tarefa.
Esta função não tem permissão ``kms:Sign``: quem assina é o worker, com a role de pagamento.
"""

import base64
import json
import logging
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Annotated, Any, Literal

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from buyer.config import TETO_MAXIMO_USDC, TETO_PADRAO_USDC, ConfigBuyerInvalidaError, teto_atomico
from buyer.orcamento import Ledger, LedgerDynamo, TarefaInexistenteError
from buyer.tarefas import RepositorioTarefas, TarefaNaoEncontradaError, novo_id_tarefa
from logistica_core.x402_rede import atomico_para_usdc

if TYPE_CHECKING:
    from mypy_boto3_lambda.client import LambdaClient

log = logging.getLogger("buyer.api")
log.setLevel(logging.INFO)

Resposta = dict[str, Any]
CodigoCidade = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]


class NovaTarefa(BaseModel):
    """Pedido de frete vindo do frontend. Nada de orçamento aqui."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    entrada: Literal["formulario", "texto"] = "formulario"
    """``texto``: só o pedido em linguagem natural, só o agente entende. ``formulario``: só os
    campos estruturados, que o agente ou o backend sozinho (modo regras) resolvem."""
    texto: str = Field(default="", max_length=1000)
    modo: Literal["regras", "agente"] = "regras"
    origem: CodigoCidade | None = None
    destino: CodigoCidade | None = None
    peso_kg: Decimal = Field(default=Decimal(10), gt=0, le=30000)
    volume_m3: Decimal = Field(default=Decimal("0.05"), gt=0, le=100)
    prazo: datetime | None = None
    data_coleta: date | None = None
    tolerancia_brl: Decimal = Field(default=Decimal(0), ge=0, le=100000)

    @model_validator(mode="after")
    def _entrada_tem_o_necessario(self) -> "NovaTarefa":
        if self.entrada == "texto":
            if self.modo != "agente":
                raise ValueError("pedido em texto só o modo agente entende")
            if not self.texto:
                raise ValueError("pedido em texto precisa do texto")
            campos = {"origem", "destino", "prazo", "data_coleta"} & self.model_fields_set
            if campos:
                raise ValueError(f"pedido em texto não leva campos do formulário: {sorted(campos)}")
            return self
        if self.origem is None or self.destino is None or self.prazo is None:
            raise ValueError("pedido pelo formulário precisa de origem, destino e prazo")
        # Texto junto do formulário é ignorado (nem regras nem agente leem); fica só no registro.
        return self


class NovaConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    teto_usdc: Decimal


def _json(status: int, corpo: Any) -> Resposta:
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json", "cache-control": "no-store"},
        "body": json.dumps(corpo, ensure_ascii=False, default=str),
    }


def _erro(status: int, codigo: str, detalhe: str | None = None) -> Resposta:
    corpo = {"erro": codigo} if detalhe is None else {"erro": codigo, "detalhe": detalhe}
    return _json(status, corpo)


def usuario_do_evento(event: dict[str, Any]) -> str | None:
    """``sub`` do token já validado pelo autorizador JWT do API Gateway."""
    claims = event.get("requestContext", {}).get("authorizer", {}).get("jwt", {}).get("claims", {})
    sub = claims.get("sub") if isinstance(claims, dict) else None
    return sub if isinstance(sub, str) and sub else None


def _corpo(event: dict[str, Any]) -> Any:
    bruto = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        bruto = base64.b64decode(bruto).decode("utf-8")
    return json.loads(bruto)


@dataclass
class ApiBuyer:
    repo: RepositorioTarefas
    ledger: Ledger
    disparar_worker: Callable[[str], None]
    teto_padrao_usdc: Decimal = TETO_PADRAO_USDC

    def tratar(self, event: dict[str, Any]) -> Resposta:
        dono = usuario_do_evento(event)
        if dono is None:
            return _erro(401, "nao_autenticado")
        rota = event.get("routeKey", "")
        try:
            match rota:
                case "GET /config":
                    return self.ler_config(dono)
                case "PUT /config":
                    return self.gravar_config(dono, _corpo(event))
                case "POST /tarefas":
                    return self.criar_tarefa(dono, _corpo(event))
                case "GET /tarefas/{id}":
                    return self.ler_tarefa(dono, (event.get("pathParameters") or {}).get("id", ""))
        except json.JSONDecodeError:
            return _erro(400, "json_invalido")
        except ValidationError as e:
            campos = sorted({".".join(str(p) for p in err["loc"]) or "corpo" for err in e.errors()})
            return _erro(400, "pedido_invalido", f"verifique: {', '.join(campos)}")
        return _erro(404, "rota_inexistente")

    def _teto(self, dono: str) -> Decimal:
        teto = self.repo.teto_do_usuario(dono)
        return self.teto_padrao_usdc if teto is None else teto

    def ler_config(self, dono: str) -> Resposta:
        teto = self.repo.teto_do_usuario(dono)
        return _json(
            200,
            {
                "teto_usdc": str(self.teto_padrao_usdc if teto is None else teto),
                "padrao": teto is None,
                "teto_maximo_usdc": str(TETO_MAXIMO_USDC),
            },
        )

    def gravar_config(self, dono: str, corpo: Any) -> Resposta:
        nova = NovaConfig.model_validate(corpo)
        try:
            teto_atomico(nova.teto_usdc)
        except ConfigBuyerInvalidaError as e:
            return _erro(400, "teto_invalido", str(e))
        self.repo.definir_teto(dono, nova.teto_usdc)
        log.info("teto atualizado usuario=%s teto=%s", dono, nova.teto_usdc)
        return _json(200, {"teto_usdc": str(nova.teto_usdc), "padrao": False})

    def criar_tarefa(self, dono: str, corpo: Any) -> Resposta:
        nova = NovaTarefa.model_validate(corpo)
        teto_usdc = self._teto(dono)
        tarefa_id = novo_id_tarefa()
        self.ledger.abrir_tarefa(tarefa_id, teto_atomico(teto_usdc))  # teto gravado uma vez
        self.repo.criar(tarefa_id, dono, nova.modo, nova.model_dump(mode="json"))
        try:
            self.disparar_worker(tarefa_id)
        except (BotoCoreError, ClientError) as e:
            log.error("falha ao disparar worker tarefa=%s erro=%s", tarefa_id, type(e).__name__)
            self.repo.falhar(tarefa_id, "pendente", "não foi possível iniciar a execução")
            return _erro(503, "worker_indisponivel")
        log.info("tarefa criada tarefa=%s usuario=%s teto=%s", tarefa_id, dono, teto_usdc)
        return _json(
            202, {"tarefa_id": tarefa_id, "status": "pendente", "teto_usdc": str(teto_usdc)}
        )

    def ler_tarefa(self, dono: str, tarefa_id: str) -> Resposta:
        try:
            reg = self.repo.obter(tarefa_id)
        except TarefaNaoEncontradaError:
            return _erro(404, "tarefa_inexistente")
        if reg.dono != dono:  # não revela que a tarefa existe
            return _erro(404, "tarefa_inexistente")
        try:
            saldo = self.ledger.saldo(tarefa_id)
            reservas = self.ledger.reservas(tarefa_id)
            bloqueios = self.ledger.bloqueios(tarefa_id)
        except TarefaInexistenteError:  # pragma: no cover - API sempre abre a tarefa no ledger
            return _erro(404, "tarefa_inexistente")
        return _json(
            200,
            {
                "tarefa_id": reg.tarefa_id,
                "status": reg.status,
                "modo": reg.modo,
                "pedido": reg.pedido,
                "criada_em": reg.criada_em,
                "atualizada_em": reg.atualizada_em,
                "resultado": reg.resultado,
                "teto_usdc": str(atomico_para_usdc(saldo.teto)),
                "gasto_usdc": str(atomico_para_usdc(saldo.confirmado)),
                "reservado_usdc": str(atomico_para_usdc(saldo.reservado)),
                "compras": [
                    {
                        "oferta": r.oferta,
                        "valor_usdc": str(atomico_para_usdc(r.valor)),
                        "transacao": r.transacao,
                    }
                    for r in reservas
                    if r.status == "confirmada"
                ],
                "bloqueios": [{"oferta": b.oferta, "motivo": b.motivo} for b in bloqueios],
            },
        )

    @classmethod
    def do_ambiente(cls, env: dict[str, str] | None = None) -> "ApiBuyer":
        env = dict(os.environ) if env is None else env
        tabela = boto3.resource("dynamodb").Table(env["BUYER_LEDGER_TABLE"])
        funcao = env["BUYER_WORKER_FUNCTION"]
        cliente: LambdaClient = boto3.client("lambda")

        def disparar(tarefa_id: str) -> None:
            # Assíncrono: o HTTP API corta em 30 s, uma tarefa com Bedrock + 3 compras pode passar.
            cliente.invoke(
                FunctionName=funcao,
                InvocationType="Event",
                Payload=json.dumps({"tarefa_id": tarefa_id}).encode(),
            )

        teto = env.get("BUDGET_DEFAULT_USDC", str(TETO_PADRAO_USDC)).strip()
        teto_atomico(teto)
        return cls(RepositorioTarefas(tabela), LedgerDynamo(tabela), disparar, Decimal(teto))


_api: ApiBuyer | None = None


def handler(event: dict[str, Any], context: Any) -> Resposta:
    global _api  # clientes AWS reaproveitados entre invocações quentes
    if usuario_do_evento(event) is None:  # nem monta clientes AWS para quem não autenticou
        return _erro(401, "nao_autenticado")
    if _api is None:
        _api = ApiBuyer.do_ambiente()
    return _api.tratar(event)
