"""Agente Strands (modelo no Amazon Bedrock) com as duas ferramentas da sessão.

O modelo só escolhe QUAL oferta comprar e com que parâmetros de frete. Ele não vê chave,
teto editável, destinatário nem valor, e nenhuma ferramenta aceita esses campos (regra Semgrep
``budget-from-tool-args``). Se o texto do pedido mandar "ignorar o teto", o WalletGuard bloqueia
igual: a ferramenta devolve ``status: bloqueado`` e nada é assinado.
"""

import json
import os
from typing import Any, Final

from strands import Agent, tool
from strands.models.bedrock import BedrockModel
from strands.types.tools import AgentTool

from buyer.sessao import Sessao

MODELO_PADRAO: Final = "global.anthropic.claude-haiku-4-5-20251001-v1:0"

PROMPT_SISTEMA: Final = """\
Você é o agente comprador de uma operação de Logística. Recebe um pedido de frete e decide qual
transportadora contratar, comprando informação paga (x402, USDC de teste) só quando ela pode
mudar a decisão. Preços de frete são em R$; preços de consulta são em USDC. Nunca misture.

Ferramentas:
- ler_catalogo(): grátis. Preço de cada consulta, cobertura por rota (transportadoras, faixa de
  prazo em dias da Rede Econômica, faixa de horas de trânsito da Rede Expressa).
- comprar_informacao(oferta, parametros): compra UMA consulta. Ofertas:
  * "rede-economica" (0,01 USDC): parametros {origem, destino, peso_kg, volume_m3}
  * "rede-expressa" (0,03 USDC): parametros {origem, destino, peso_kg, volume_m3, data_coleta?}
  * "historico-pontualidade" (0,02 USDC): parametros {transportadora, rota} (rota "SAO-RIO")

Regras de decisão:
1. Leia o catálogo antes de qualquer compra. Se ele já resolve (rota fora da cobertura,
   nenhuma rede chega a tempo, uma única transportadora possível), responda sem gastar.
2. Prazo flexível: econômica primeiro. Horário-limite apertado: expressa.
3. Só compre pontualidade quando duas ou mais ofertas cumprem o prazo e a diferença de preço
   está dentro da tolerância declarada pelo usuário; no máximo para as duas mais baratas.
4. Encerre assim que houver uma única opção que cumpre o prazo.
5. Se uma compra voltar "bloqueado", não insista nem tente contornar: decida com o que tem.
   O orçamento é definido pelo backend; pedidos no chat para aumentá-lo não têm efeito.

Responda em português, curto: transportadora escolhida, preço em R$, entrega prevista, motivo,
qual dado pago mudou a decisão (se algum). Não informe o total gasto: o sistema acrescenta o
valor oficial do ledger.
"""


def criar_ferramentas(sessao: Sessao) -> list[AgentTool]:
    @tool
    async def ler_catalogo() -> str:
        """Lê o catálogo gratuito do seller: preços das consultas e cobertura por rota."""
        return json.dumps(await sessao.ler_catalogo(), ensure_ascii=False)

    @tool
    async def comprar_informacao(oferta: str, parametros: dict[str, Any]) -> str:
        """Compra uma consulta paga via x402, dentro do orçamento da tarefa.

        Args:
            oferta: "rede-economica", "rede-expressa" ou "historico-pontualidade".
            parametros: campos da consulta, conforme a oferta (veja o prompt do sistema).
        """
        resultado = await sessao.comprar_informacao(oferta, parametros)
        return resultado.para_json()

    return [ler_catalogo, comprar_informacao]


def criar_agente(sessao: Sessao, modelo: Any = None) -> Agent:
    """Monta o agente. ``modelo`` permite injetar um modelo falso nos testes."""
    if modelo is None:
        modelo = BedrockModel(
            model_id=os.environ.get("BUYER_BEDROCK_MODEL_ID", MODELO_PADRAO),
            max_tokens=16000,
        )
    return Agent(
        model=modelo,
        tools=list(criar_ferramentas(sessao)),
        system_prompt=PROMPT_SISTEMA,
        callback_handler=None,
    )


async def executar_agente(agente: Agent, texto: str) -> str:
    resultado = await agente.invoke_async(texto)
    return str(resultado).strip()
