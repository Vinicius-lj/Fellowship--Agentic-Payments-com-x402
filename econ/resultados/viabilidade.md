# Viabilidade econômica · POST /rede-economica/cotacoes na eip155:8453 (Base Mainnet)

Região AWS `us-east-1`, preços consultados em 14/12/2026, 1 USDC = US$ 1, franquias gratuitas da AWS ignoradas (conservador).

| Seller · POST /rede-economica/cotacoes | 100 vendas/mês | 10.000 vendas/mês |
|---|---:|---:|
| Receita (preço 0,01 USDC) | US$ 1,00 | US$ 100,00 |
| Liquidação (facilitador CDP) | US$ 0,00 | -US$ 9,00 |
| AWS (HTTP API, Lambda, logs) | -< US$ 0,01 | -US$ 0,14 |
| Dados: licença fixa | -US$ 5,00 | -US$ 5,00 |
| Dados: repasse por consulta | -US$ 0,10 | -US$ 10,00 |
| **Resultado do mês** | **-US$ 4,10** | **US$ 75,86** |
| Custo por consulta | US$ 0,0510 | US$ 0,0024 |
| **Preço de equilíbrio por consulta** | **US$ 0,0510** | **US$ 0,0024** |
| Sensibilidade: resultado com liquidação própria (gás) | -US$ 4,30 | US$ 64,86 |

| Buyer · consome POST /rede-economica/cotacoes | 100 consultas/mês | 10.000 consultas/mês |
|---|---:|---:|
| Consultas pagas ao seller | US$ 1,00 | US$ 100,00 |
| Inferência Bedrock (modo agente) | US$ 3,35 | US$ 335,16 |
| Custódia KMS (chave + Sign) | US$ 1,00 | US$ 1,15 |
| AWS (API, worker, DynamoDB) | US$ 0,01 | US$ 0,75 |
| **Total modo agente** | **US$ 5,36** | **US$ 437,06** |
| Total modo regras (sem modelo) | US$ 2,01 | US$ 101,90 |
| **Custo por consulta, agente** | **US$ 0,0536** | **US$ 0,0437** |
| Custo por consulta, regras | US$ 0,0201 | US$ 0,0102 |

Inferência estimada por tarefa (modo agente): 5.379 tokens de entrada e 600 de saída = US$ 0,0335. O modo regras não chama modelo.

## Premissas e fontes

| Premissa | Valor | Unidade | Fonte |
|---|---:|---|---|
| 1 USDC em US$ (paridade do stablecoin) | 1 | US$/USDC | hipótese |
| Câmbio (só para comparar economia de frete com custo) | 5.40 | R$/US$ | hipótese |
| Facilitador CDP: liquidações grátis | 1000 | liquidações/mês | [link](https://docs.cdp.coinbase.com/x402/seller/facilitator) |
| Facilitador CDP: por liquidação excedente (verify é grátis) | 0.001 | US$ | [link](https://docs.cdp.coinbase.com/x402/seller/facilitator) |
| Gás por liquidação própria (L2 + dado na L1) (~90 mil gas x 0,005 gwei (base fee mínima) x ETH US$ 3.000 = US$ 0,0014 + ~US$ 0,0006 de L1 data fee; ver https://docs.base.org/chain/fees) | 0.002 | US$ | hipótese |
| HTTP API por requisição (US$ 1/milhão) | 0.000001 | US$ | [link](https://aws.amazon.com/api-gateway/pricing/) |
| Lambda por invocação (US$ 0,20/mi) | 0.0000002 | US$ | [link](https://aws.amazon.com/lambda/pricing/) |
| Lambda Arm por GB-segundo (arm64, 1º degrau) | 0.0000133334 | US$ | [link](https://aws.amazon.com/lambda/pricing/) |
| CloudWatch Logs ingestão | 0.50 | US$/GB | [link](https://aws.amazon.com/cloudwatch/pricing/) |
| Requisições por venda (a 1ª recebe o 402, a 2ª paga) | 2 | req | hipótese |
| GB-s por venda (512 MB x (0,1 s do 402 + 1,5 s esperando verify/settle no facilitador)) | 0.8 | GB-s | hipótese |
| Log por venda | 2 | KB | hipótese |
| Licença da base de tarifas (dados fictícios na demo) | 5 | US$/mês | hipótese |
| Repasse por consulta à transportadora parceira | 0.001 | US$ | hipótese |
| Bedrock Claude Opus 5.5 (global): entrada | 4 | US$/milhão de tokens | [link](https://aws.amazon.com/bedrock/pricing/) |
| Bedrock Claude Opus 5.5 (global): saída | 20 | US$/milhão de tokens | [link](https://aws.amazon.com/bedrock/pricing/) |
| Caracteres por token (texto em português + JSON) | 3.5 | chars | hipótese |
| Chamadas ao modelo por tarefa (catálogo, compra, resposta) | 3 | chamadas | hipótese |
| Tokens de saída por tarefa | 600 | tokens | hipótese |
| KMS: chave assimétrica | 1 | US$/mês | [link](https://aws.amazon.com/kms/pricing/) |
| KMS: Sign com chave ECC (US$ 0,15 por 10 mil; sem franquia) | 0.000015 | US$ | [link](https://aws.amazon.com/kms/pricing/) |
| Worker: GB-s por tarefa (1 GB x ~5 s com 1 compra (o deploy na AWS mediu ~16 s com 3 compras)) | 5 | GB-s | hipótese |
| HTTP API do buyer por tarefa (POST /tarefas + 2 consultas) | 3 | req | hipótese |
| DynamoDB: escritas por tarefa (tarefa, teto, reserva, confirmação) | 6 | WRU | hipótese |
| DynamoDB: leituras por tarefa | 4 | RRU | hipótese |
| DynamoDB escrita on-demand | 0.000000625 | US$ | [link](https://aws.amazon.com/dynamodb/pricing/on-demand/) |
| DynamoDB leitura on-demand | 0.000000125 | US$ | [link](https://aws.amazon.com/dynamodb/pricing/on-demand/) |
