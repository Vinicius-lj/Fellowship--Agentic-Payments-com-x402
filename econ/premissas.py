"""Premissas da simulação econômica: preços públicos (com fonte) e hipóteses (marcadas).

Tudo em US$, região AWS ``us-east-1``, preços consultados em 14/12/2026. A simulação é de
**um endpoint na Base Mainnet** (``eip155:8453``); as compras reais da demo continuam na Base
Sepolia. Franquias gratuitas da AWS (Lambda, KMS, Cognito) são **ignoradas** de propósito: o
resultado fica conservador e não depende de a conta ainda estar no primeiro ano.

Para mudar uma hipótese, edite o valor aqui e rode ``uv run python -m econ`` de novo.
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import Final

CONSULTADO_EM: Final = "14/12/2026"
REGIAO: Final = "us-east-1"
REDE_SIMULADA: Final = "eip155:8453 (Base Mainnet)"
USDC_BASE_MAINNET: Final = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"
"""Contrato do USDC nativo da Circle na Base Mainnet (só documentação; nada paga aqui)."""


@dataclass(frozen=True, slots=True)
class Premissa:
    nome: str
    valor: Decimal
    unidade: str
    fonte: str
    """URL da fonte pública, ou ``"hipótese"`` quando é suposição nossa."""
    nota: str = ""

    @property
    def hipotese(self) -> bool:
        return self.fonte == "hipótese"


def _p(nome: str, valor: str, unidade: str, fonte: str, nota: str = "") -> Premissa:
    return Premissa(nome, Decimal(valor), unidade, fonte, nota)


FONTE_CDP: Final = "https://docs.cdp.coinbase.com/x402/seller/facilitator"
FONTE_BASE: Final = "https://docs.base.org/chain/fees"
FONTE_KMS: Final = "https://aws.amazon.com/kms/pricing/"
FONTE_APIGW: Final = "https://aws.amazon.com/api-gateway/pricing/"
FONTE_LAMBDA: Final = "https://aws.amazon.com/lambda/pricing/"
FONTE_DYNAMO: Final = "https://aws.amazon.com/dynamodb/pricing/on-demand/"
FONTE_LOGS: Final = "https://aws.amazon.com/cloudwatch/pricing/"
FONTE_BEDROCK: Final = "https://aws.amazon.com/bedrock/pricing/"


@dataclass(frozen=True, slots=True)
class Premissas:
    # Câmbio e moeda
    usd_por_usdc: Premissa = _p(
        "1 USDC em US$", "1", "US$/USDC", "hipótese", "paridade do stablecoin"
    )
    brl_por_usd: Premissa = _p(
        "Câmbio", "5.40", "R$/US$", "hipótese", "só para comparar economia de frete com custo"
    )

    # Liquidação (seller)
    cdp_franquia: Premissa = _p(
        "Facilitador CDP: liquidações grátis", "1000", "liquidações/mês", FONTE_CDP
    )
    cdp_excedente: Premissa = _p(
        "Facilitador CDP: por liquidação excedente", "0.001", "US$", FONTE_CDP, "verify é grátis"
    )
    gas_liquidacao_propria: Premissa = _p(
        "Gás por liquidação própria (L2 + dado na L1)",
        "0.002",
        "US$",
        "hipótese",
        "~90 mil gas x 0,005 gwei (base fee mínima) x ETH US$ 3.000 = US$ 0,0014 + ~US$ 0,0006 "
        "de L1 data fee; ver " + FONTE_BASE,
    )

    # AWS do seller (por venda: 402 + requisição paga)
    apigw_req: Premissa = _p(
        "HTTP API por requisição", "0.000001", "US$", FONTE_APIGW, "US$ 1/milhão"
    )
    lambda_req: Premissa = _p(
        "Lambda por invocação", "0.0000002", "US$", FONTE_LAMBDA, "US$ 0,20/mi"
    )
    lambda_gb_s: Premissa = _p(
        "Lambda Arm por GB-segundo", "0.0000133334", "US$", FONTE_LAMBDA, "arm64, 1º degrau"
    )
    logs_gb: Premissa = _p("CloudWatch Logs ingestão", "0.50", "US$/GB", FONTE_LOGS)
    seller_req_por_venda: Premissa = _p(
        "Requisições por venda", "2", "req", "hipótese", "a 1ª recebe o 402, a 2ª paga"
    )
    seller_gb_s_por_venda: Premissa = _p(
        "GB-s por venda",
        "0.8",
        "GB-s",
        "hipótese",
        "512 MB x (0,1 s do 402 + 1,5 s esperando verify/settle no facilitador)",
    )
    seller_log_kb_por_venda: Premissa = _p("Log por venda", "2", "KB", "hipótese")

    # Dados (seller)
    dados_fixo_mes: Premissa = _p(
        "Licença da base de tarifas", "5", "US$/mês", "hipótese", "dados fictícios na demo"
    )
    dados_por_consulta: Premissa = _p(
        "Repasse por consulta à transportadora parceira", "0.001", "US$", "hipótese"
    )

    # Buyer: inferência (modo agente)
    bedrock_entrada_mtok: Premissa = _p(
        "Bedrock Claude Haiku 4.5 (global): entrada", "1", "US$/milhão de tokens", FONTE_BEDROCK
    )
    bedrock_saida_mtok: Premissa = _p(
        "Bedrock Claude Haiku 4.5 (global): saída", "5", "US$/milhão de tokens", FONTE_BEDROCK
    )
    chars_por_token: Premissa = _p(
        "Caracteres por token", "3.5", "chars", "hipótese", "texto em português + JSON"
    )
    turnos_agente: Premissa = _p(
        "Chamadas ao modelo por tarefa", "3", "chamadas", "hipótese", "catálogo, compra, resposta"
    )
    tokens_saida_tarefa: Premissa = _p("Tokens de saída por tarefa", "600", "tokens", "hipótese")

    # Buyer: custódia e execução
    kms_chave_mes: Premissa = _p("KMS: chave assimétrica", "1", "US$/mês", FONTE_KMS)
    kms_sign: Premissa = _p(
        "KMS: Sign com chave ECC", "0.000015", "US$", FONTE_KMS, "US$ 0,15 por 10 mil; sem franquia"
    )
    buyer_gb_s_por_tarefa: Premissa = _p(
        "Worker: GB-s por tarefa",
        "5",
        "GB-s",
        "hipótese",
        "1 GB x ~5 s com 1 compra (o deploy na AWS mediu ~16 s com 3 compras)",
    )
    buyer_req_api_por_tarefa: Premissa = _p(
        "HTTP API do buyer por tarefa", "3", "req", "hipótese", "POST /tarefas + 2 consultas"
    )
    dynamo_escritas_por_tarefa: Premissa = _p(
        "DynamoDB: escritas por tarefa",
        "6",
        "WRU",
        "hipótese",
        "tarefa, teto, reserva, confirmação",
    )
    dynamo_leituras_por_tarefa: Premissa = _p(
        "DynamoDB: leituras por tarefa", "4", "RRU", "hipótese"
    )
    dynamo_wru: Premissa = _p("DynamoDB escrita on-demand", "0.000000625", "US$", FONTE_DYNAMO)
    dynamo_rru: Premissa = _p("DynamoDB leitura on-demand", "0.000000125", "US$", FONTE_DYNAMO)

    def todas(self) -> list[Premissa]:
        return [getattr(self, nome) for nome in self.__dataclass_fields__]


PADRAO: Final = Premissas()
