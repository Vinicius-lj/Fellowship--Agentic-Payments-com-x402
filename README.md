# Fellowship · Agentic Payments com x402 · trilha Logística

Agente comprador (*buyer*) que decide se vale pagar por cotações de frete e histórico de pontualidade via
[x402](https://docs.x402.org) dentro de um teto de gasto por tarefa, e a API vendedora (*seller*) que cobra
por essas informações na Base Sepolia. Regras do projeto e instruções para agentes de código: [`CLAUDE.md`](CLAUDE.md).

> Status: **Fase 3** (buyer com teto de gasto, WalletGuard, ledger e carteira no AWS KMS). Infra AWS e frontend chegam
> na Fase 4.

## Estrutura

```
.github/
  workflows/pr.yml          portão do PR: quality (TS), quality-python, infra (cdk-nag), semgrep, secrets, workflows, dependency-review
  workflows/pr-hygiene.yml  título do PR (Conventional Commits) e label de tamanho
  workflows/codeql.yml      CodeQL (Python, TypeScript e Actions)
  dependabot.yml            uv + npm + GitHub Actions, agrupado e com cooldown
  rulesets/main.json        regras da main como código (aplicar com scripts/apply-ruleset.sh)
  CODEOWNERS
.semgrep/                   regras Semgrep do projeto (CDK IAM + segurança Python) e fixtures de teste
.pre-commit-config.yaml     camada local
packages/logistica_core/    código compartilhado: rede x402 fixada, catálogo de ofertas (preços em USDC), cliente 402
services/seller/            API seller: FastAPI + middleware x402, dados fictícios de frete
services/compra_dev/        CLI de desenvolvimento: mostra os 402 e faz uma compra real na Base Sepolia
services/buyer/             agente buyer: ledger de orçamento, WalletGuard, signer KMS, regras de decisão, agente Strands
infra/                      CDK em TypeScript (+ cdk-nag)
```

## Começando (clone limpo)

Requisitos: Python 3.12 e [uv](https://docs.astral.sh/uv/), Node 24 (`.nvmrc`).

```bash
uv sync                           # deps Python (versões do uv.lock)
cd infra && npm ci && cd ..       # deps da infra (versões do package-lock)
uvx pre-commit install            # hooks de pre-commit e commit-msg
uvx pre-commit run --all-files    # tudo o que roda no commit

uv run pytest                     # testes Python com cobertura >= 80%
cd infra && npm run check         # format, lint, tipos, testes, synth + cdk-nag
```

Semgrep localmente:

```bash
uvx semgrep scan --metrics=off --config p/default --config p/python --config .semgrep/
uvx --from semgrep sh scripts/test-semgrep-rules.sh   # testa as regras customizadas
```

## Seller local e primeira compra na Base Sepolia

Dois terminais (Git Bash no Windows funciona igual), na raiz do repositório:

```bash
# Terminal 1: seller. Use um endereço SEU (ex.: conta de teste da MetaMask) para receber.
export SELLER_PAY_TO_ADDRESS=0xSeuEnderecoPublico
uv run python -m seller                      # http://127.0.0.1:8000  (docs em /docs)

# Terminal 2: cliente
curl -s http://127.0.0.1:8000/catalogo       # grátis
uv run python -m compra_dev ofertas          # mostra o HTTP 402 das três rotas (não paga)
uv run python -m compra_dev comprar rede-economica --origem SAO --destino RIO
```

O `uv sync` instala o projeto no venv, então os atalhos `uv run seller` e `uv run compra-dev ...` também funcionam
(equivalentes a `python -m seller` e `python -m compra_dev`).

`comprar` gera uma **carteira efêmera** (só em memória), mostra o endereço e espera você enviar USDC de teste
pelo faucet da Circle (<https://faucet.circle.com/>, rede *Base Sepolia*). Não precisa de ETH: o facilitador
paga o gás. Antes de assinar, o cliente confere esquema, rede, ativo, destinatário (o `pay_to` do `/catalogo`) e
valor (o preço do catálogo); se algo divergir, nada é assinado. O hash da transação aparece no terminal e fica em
`evidencias/compras-base-sepolia.jsonl` (só dados públicos). A chave some quando o processo termina.

### Evidência: primeira compra confirmada (Fase 2)

| Campo | Valor |
|---|---|
| Oferta | `POST /rede-economica/cotacoes` (Rede Econômica) |
| Valor | 0,01 USDC (`amount` 10000), rede `eip155:84532` |
| Pagador (carteira efêmera) | `0x487CB16a62F7eF5FC0e7e88542e2D0481998fE60` |
| Recebedor (`payTo`) | `0xE65524B41e1619Fe9d72c9d27F0d9d6810589CA8` |
| Transação | [`0xcb4f5f03…2b8df3`](https://sepolia.basescan.org/tx/0xcb4f5f03f387a67cb472b5ddc7a71ecf780d0ab8c3e152240d3819c6ad2b8df3) |

## Buyer com teto de gasto (Fase 3)

Detalhes de arquitetura e de cada camada em [`services/buyer/README.md`](services/buyer/README.md). Resumo do que
garante o teto: o modelo só escolhe a oferta pelo nome; o **WalletGuard** confere rede, ativo, destinatário
(allowlist do backend, nunca o `/catalogo`) e valor (preço do catálogo) e **reserva** o valor no ledger antes de
qualquer assinatura; o teto é gravado uma vez ao abrir a tarefa e nenhuma operação o altera.

### 1. Carteira do buyer no AWS KMS (uma vez, manual)

Com um perfil AWS que possa criar chaves KMS (Git Bash):

```bash
export AWS_PROFILE=seu-perfil AWS_REGION=us-east-1
KEY_ID=$(aws kms create-key --key-spec ECC_SECG_P256K1 --key-usage SIGN_VERIFY \
  --description "Fellowship buyer x402 (Base Sepolia)" --query KeyMetadata.KeyId --output text)
aws kms create-alias --alias-name alias/fellowship-buyer --target-key-id "$KEY_ID"
export BUYER_KMS_KEY_ARN=alias/fellowship-buyer
uv run python -m buyer endereco          # endereço Ethereum derivado da chave pública do KMS
```

Envie USDC de teste para esse endereço em <https://faucet.circle.com/> (rede **Base Sepolia**). Os três cenários
abaixo gastam 0,08 USDC no total; não precisa de ETH. A chave privada nunca sai do KMS: o buyer só chama
`kms:GetPublicKey` e `kms:Sign`.

### 2. Três cenários na Base Sepolia

Terminal 1, seller como na Fase 2 (`export SELLER_PAY_TO_ADDRESS=0x...; uv run python -m seller`). Terminal 2:

```bash
export AWS_PROFILE=seu-perfil AWS_REGION=us-east-1
export BUYER_KMS_KEY_ARN=alias/fellowship-buyer
export SELLER_PAY_TO_ADDRESS=0xSeuEnderecoPublico     # vira a allowlist de destinatários do buyer
P="--origem SAO --destino CWB --data-coleta 2026-12-14 --prazo 2026-12-18T12:00 --tolerancia-brl 10"

# Compra útil (teto 0,05): econômica + pontualidade das duas mais baratas; a pontualidade muda a escolha.
uv run python -m buyer pedir --teto 0.05 $P "entregar até sexta 12h, aceito R$ 10 a mais"
# Teto insuficiente (0,03): a 2ª pontualidade é BLOQUEADA antes de assinar; fica com a mais barata.
uv run python -m buyer pedir --teto 0.03 $P "entregar até sexta 12h, aceito R$ 10 a mais"
# Dados grátis bastam: só uma transportadora chega a tempo pelo catálogo; gasto zero.
uv run python -m buyer pedir --teto 0.05 --origem SAO --destino POA --data-coleta 2026-12-14 \
  --prazo 2026-12-15T18:00 "Porto Alegre amanhã"
```

Cada execução imprime a escolha, o motivo, o dado pago decisivo e o **total gasto lido do ledger**, com o link de
cada transação no BaseScan e os bloqueios. As compras ficam em `evidencias/compras-buyer.jsonl` (só dados públicos).
`--teto 0` desativa compras. Sem AWS, `--carteira efemera` usa uma carteira só em memória (desenvolvimento).

### Evidência: três cenários na Base Sepolia (Fase 3)

Carteira do buyer no KMS: `0x549c760167b3303F2e0961c8A24538f551EC57d1`. Pedido SAO → CWB, coleta 14/12, entrega até
18/12 12h, tolerância R$ 10.

| Cenário | Teto | Gasto | Resultado | Transações |
|---|---:|---:|---|---|
| Compra útil | 0,05 | 0,05 | Rodoviário Araucária (R$ 52,40): pontualidade 93,6% vs 90,1% da Ipê mudou a escolha | econômica [`0x51d048d8…2f8b`](https://sepolia.basescan.org/tx/0x51d048d830912b303ef6d0102a49274537ca8c572fcdb5b9e9feaa2bab4f2a8b), pontualidade [`0x29d35d08…3fd1`](https://sepolia.basescan.org/tx/0x29d35d08159ecb7e858b9ba055b01b0944e057b4468d78eaf39125b97d2f3fd1), pontualidade [`0x25ef6439…a5da`](https://sepolia.basescan.org/tx/0x25ef64394328ded3760099f93e79a69761045850e284efa0919d8e773ddda5da) |
| Teto insuficiente | 0,03 | 0,03 | 2ª pontualidade **bloqueada antes de assinar** (disponível 0 < 0,02); fica com a Transportadora Ipê (R$ 49,95), a mais barata | econômica [`0xc8222742…f814`](https://sepolia.basescan.org/tx/0xc8222742e644635d6ca3956b713f6cf28f9869a337f781266ea8ba6a845af814), pontualidade [`0x3766d48e…9447`](https://sepolia.basescan.org/tx/0x3766d48ee729f6bd1e401d282793fac8f5ef44a85ddc71b58f8f94863fd79447) |
| Dados grátis bastam | 0,05 | 0 | SAO → POA até 15/12 18h: só o Expresso Colibri chega a tempo pelo catálogo | nenhuma |

Modo agente (Strands + Bedrock, mesmo WalletGuard): habilite o modelo no console do Bedrock e rode
`uv run python -m buyer pedir --modo agente --teto 0.05 "SAO para CWB, 10 kg, até sexta 12h, aceito R$ 10 a mais"`.
O id do modelo vem de `BUYER_BEDROCK_MODEL_ID` (padrão `global.anthropic.claude-opus-5-5`).

## Deploy

Sempre **manual**, do terminal (`cd infra && npx cdk deploy`). Os workflows do GitHub só fazem lint, testes e build.

## Ativando no GitHub (uma vez)

1. Abrir o primeiro PR para os checks rodarem, depois aplicar o ruleset: `bash scripts/apply-ruleset.sh` (precisa de `gh` com admin).
2. Settings → Code security: ligar **Dependabot alerts/security updates**, **Secret scanning** e **Push protection**.
3. Settings → General → Pull Requests: permitir só *squash merge*.
