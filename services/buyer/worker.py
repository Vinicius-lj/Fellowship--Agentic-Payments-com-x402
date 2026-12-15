"""Worker de pagamento do buyer no AWS Lambda: executa UMA tarefa criada pela API.

Roda com a role de pagamento (a única com ``kms:Sign`` na chave da carteira). Recebe só
``{"tarefa_id": ...}``: teto, destinatário, rede e valor nunca vêm do evento. O teto já está no
ledger (gravado pela API), a allowlist vem do ambiente do backend e o valor do catálogo.

É invocado de forma assíncrona e sem novas tentativas; a transição condicional
``pendente -> executando`` impede que a mesma tarefa rode (e gaste) duas vezes.
"""

import asyncio
import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import boto3
import httpx
from botocore.exceptions import ClientError
from x402.mechanisms.evm import ClientEvmSigner

from buyer.config import ConfigBuyer
from buyer.estrategia import decidir, descrever
from buyer.guarda import WalletGuard
from buyer.kms import KmsEvmSigner
from buyer.orcamento import Ledger, LedgerDynamo
from buyer.pagador import Pagador
from buyer.pedido import FUSO_BRT, Pedido
from buyer.sessao import Sessao
from buyer.tarefas import ID_TAREFA, RegistroTarefa, RepositorioTarefas, TransicaoInvalidaError

log = logging.getLogger("buyer.worker")
log.setLevel(logging.INFO)

TEMPO_HTTP_S = 60

# Causas conhecidas de AccessDeniedException do Bedrock, pelo trecho fixo da mensagem da AWS.
# Só a dica sai daqui: a mensagem original (que pode trazer ARN da role) fica no CloudWatch.
_DICAS_ACESSO_NEGADO = (
    (
        "aws-marketplace",
        "a role de pagamento não conseguiu ativar o modelo no AWS Marketplace; faça o deploy "
        "da wallet stack atualizada ou abra o modelo uma vez no console do Bedrock",
    ),
    (
        "use case",
        "falta enviar o formulário de caso de uso da Anthropic no console do Bedrock",
    ),
    (
        "not authorized to perform",
        "a política IAM da role de pagamento não cobre o modelo configurado",
    ),
)
_DICA_PADRAO = "o Bedrock negou acesso ao modelo; veja 'Modo agente na AWS' no README"


def motivo_da_falha(e: Exception) -> str:
    """Texto curto para o usuário: o tipo do erro e, se for acesso negado no Bedrock, o passo."""
    motivo = f"falha na execução ({type(e).__name__})"
    if not isinstance(e, ClientError):
        return motivo
    erro = e.response.get("Error", {})
    if erro.get("Code") != "AccessDeniedException":
        return motivo
    mensagem = erro.get("Message", "").lower()
    dica = next((d for chave, d in _DICAS_ACESSO_NEGADO if chave in mensagem), _DICA_PADRAO)
    return f"{motivo}: {dica}"


def pedido_de_dados(d: Mapping[str, Any]) -> Pedido:
    """Pedido estruturado gravado pela API (já validado lá)."""
    hoje = datetime.now(FUSO_BRT).date()
    return Pedido(
        origem=str(d["origem"]),
        destino=str(d["destino"]),
        peso_kg=Decimal(str(d["peso_kg"])),
        volume_m3=Decimal(str(d["volume_m3"])),
        prazo_limite=datetime.fromisoformat(str(d["prazo"])),
        data_coleta=date.fromisoformat(str(d["data_coleta"])) if d.get("data_coleta") else hoje,
        tolerancia_brl=Decimal(str(d["tolerancia_brl"])),
    )


def texto_para_agente(d: Mapping[str, Any]) -> str:
    """O que o agente lê: só o texto (entrada ``texto``) ou só os campos (``formulario``)."""
    hoje = datetime.now(FUSO_BRT).date().isoformat()
    if d.get("entrada") == "texto":
        return (
            f"Hoje é {hoje} (horário de Brasília). Pedido do usuário, em texto livre:\n"
            f"{d.get('texto', '')}"
        )
    campos = {
        "origem": d.get("origem"),
        "destino": d.get("destino"),
        "peso_kg": d.get("peso_kg"),
        "volume_m3": d.get("volume_m3"),
        "prazo_limite": d.get("prazo"),
        "data_coleta": d.get("data_coleta") or hoje,
        "tolerancia_brl": d.get("tolerancia_brl"),
    }
    dados = "; ".join(f"{k}={v}" for k, v in campos.items() if v is not None)
    return f"Pedido pelo formulário (dados estruturados): {dados}"


@dataclass
class Worker:
    repo: RepositorioTarefas
    ledger: Ledger
    config: ConfigBuyer
    signer: ClientEvmSigner
    seller_url: str
    transporte: httpx.AsyncBaseTransport | None = None
    modelo: Any = None
    """Modelo do agente injetável nos testes; ``None`` usa o Bedrock."""

    async def _decidir(self, reg: RegistroTarefa, sessao: Sessao) -> dict[str, Any]:
        if reg.modo == "agente":
            from buyer.agente import criar_agente, estruturar_resposta, executar_agente

            resposta = await executar_agente(
                criar_agente(sessao, self.modelo), texto_para_agente(reg.pedido)
            )
            return estruturar_resposta(resposta)
        d = await decidir(pedido_de_dados(reg.pedido), sessao)
        return {
            "escolha": descrever(d.escolha) if d.escolha else None,
            "motivo": d.motivo,
            "dado_decisivo": d.dado_decisivo,
            "observacoes": list(d.observacoes),
        }

    async def executar(self, tarefa_id: str) -> RegistroTarefa | None:
        try:
            reg = self.repo.iniciar(tarefa_id)
        except TransicaoInvalidaError:
            log.warning("tarefa ignorada (já executada ou inexistente) tarefa=%s", tarefa_id)
            return None
        try:
            async with httpx.AsyncClient(
                base_url=self.seller_url, transport=self.transporte, timeout=TEMPO_HTTP_S
            ) as http:
                guarda = WalletGuard(self.ledger, self.config.pay_to_permitidos)
                pagador = Pagador(http, guarda, self.ledger, self.signer)
                sessao = Sessao(tarefa_id, http, pagador, self.ledger)
                resultado = await self._decidir(reg, sessao)
                resumo = sessao.resumo()
            if sessao.falhas:
                resultado["falhas"] = list(sessao.falhas)
            resultado["compras"] = [
                {"oferta": c.oferta, "valor_usdc": c.valor_usdc, "explorador": c.explorador}
                for c in resumo.compras
            ]
            final = self.repo.concluir(tarefa_id, resultado)
            log.info(
                "tarefa concluida tarefa=%s gasto=%s teto=%s compras=%d bloqueios=%d",
                tarefa_id,
                resumo.gasto_usdc,
                resumo.teto_usdc,
                len(resumo.compras),
                len(resumo.bloqueios),
            )
            return final
        except Exception as e:
            # Só o tipo do erro: mensagens de SDK podem carregar cabeçalhos ou payloads.
            log.exception("tarefa falhou tarefa=%s erro=%s", tarefa_id, type(e).__name__)
            return self.repo.falhar(tarefa_id, "executando", motivo_da_falha(e))


def worker_do_ambiente(env: Mapping[str, str] | None = None) -> Worker:
    env = os.environ if env is None else env
    config = ConfigBuyer.do_ambiente(env)
    if not config.kms_key_id or not config.tabela_ledger or not config.pay_to_permitidos:
        raise RuntimeError(
            "worker precisa de BUYER_KMS_KEY_ARN, BUYER_LEDGER_TABLE e BUYER_PAY_TO_PERMITIDOS"
        )
    tabela = boto3.resource("dynamodb").Table(config.tabela_ledger)
    return Worker(
        repo=RepositorioTarefas(tabela),
        ledger=LedgerDynamo(tabela),
        config=config,
        signer=KmsEvmSigner(boto3.client("kms"), config.kms_key_id),
        seller_url=env["SELLER_URL"],
    )


_worker: Worker | None = None


def handler(event: dict[str, Any], context: Any) -> dict[str, str]:
    global _worker  # clientes AWS reaproveitados entre invocações quentes
    tarefa_id = event.get("tarefa_id")
    if not isinstance(tarefa_id, str) or not ID_TAREFA.match(tarefa_id):
        log.warning("evento recusado: tarefa_id ausente ou fora do formato")
        return {"status": "recusado"}
    if _worker is None:
        _worker = worker_do_ambiente()
    reg = asyncio.run(_worker.executar(tarefa_id))
    return {"status": "ignorado" if reg is None else reg.status}
