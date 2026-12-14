# Fellowship · Agentic Payments com x402 · trilha Logística

Agente comprador (*buyer*) que decide se vale pagar por cotações de frete e histórico de pontualidade via
[x402](https://docs.x402.org) dentro de um teto de gasto por tarefa, e a API vendedora (*seller*) que cobra
por essas informações na Base Sepolia. Regras do projeto e instruções para agentes de código: [`CLAUDE.md`](CLAUDE.md).

> Status: **Fase 4** (seller e buyer na AWS com CDK: Cognito só por convite, autorizador JWT, carteira no KMS com
> role de pagamento exclusiva; frontend roda localmente com login no Cognito). Simulação econômica e roteiro final chegam na Fase 5.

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
services/buyer/             agente buyer: ledger, WalletGuard, signer KMS, regras, agente Strands, API e worker Lambda
frontend/                   site estático local (HTML + JS sem dependências): login Cognito, pedido, Opções avançadas
infra/                      CDK em TypeScript (+ cdk-nag): stacks seller, wallet e buyer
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

## Na AWS (Fase 4): deploy manual e validação de segurança

Três stacks CDK (TypeScript, `infra/`), todas em `us-east-1`:

| Stack | O que cria |
|---|---|
| `LogisticaX402Seller` | Lambda Python (FastAPI + x402 via Mangum) atrás de um HTTP API **público**, logs de acesso, limite de requisições |
| `LogisticaX402Wallet` | chave KMS `ECC_SECG_P256K1`/`SIGN_VERIFY` (ou a da Fase 3), tabela DynamoDB do ledger (PITR) e a **role de pagamento**, a única com `kms:Sign`, só nessa chave |
| `LogisticaX402Buyer` | Cognito **só por convite**, HTTP API com **autorizador JWT em todas as rotas**, Lambda da API (sem KMS), Lambda worker de pagamento (role da wallet, Bedrock com modelo fixado). O callback do Cognito e o CORS da API aceitam só o frontend local (`http://localhost:5173`) |

```
navegador ─► http://localhost:5173 (python -m http.server): index.html, app.js, config.json
   │ login Cognito (código + PKCE)
   ▼
HTTP API buyer (JWT) ─► Lambda API ── grava teto no ledger, cria tarefa ──► invoca (assíncrono) ─┐
   GET/PUT /config     (sem kms:Sign)                                                         │
   POST /tarefas                                                                               ▼
   GET  /tarefas/{id}                     Lambda worker (role de pagamento: kms:Sign, Bedrock, DynamoDB)
                                             └─► HTTP API seller (público) ─► Lambda seller ─► facilitador x402
```

Por que assim: o HTTP API corta em 30 s e uma tarefa com Bedrock e até 3 liquidações pode passar disso, então
`POST /tarefas` responde **202** e o frontend acompanha por `GET /tarefas/{id}`. O worker recebe **só o id da tarefa**;
o teto já está no ledger (gravado pela API a partir das Opções avançadas do usuário), a allowlist de destinatários
vem do ambiente do backend e o valor do catálogo. O corpo de `POST /tarefas` recusa `teto`, `valor`, `pay_to` e afins
(400, nada é criado). O worker roda no máximo uma vez por tarefa (transição condicional + `retryAttempts: 0`).

Achados do cdk-nag reconhecidos no código, cada um com motivo: KMS5 (chave assimétrica não rotaciona), APIG4 no
seller (público por definição do x402), COG2/COG3/COG8 (MFA opcional e plano Plus pago), L1 (Python 3.12 fixado)
e IAM5 do perfil de inferência entre regiões do Bedrock.

O frontend **não** vai para a AWS (sem S3 nem CloudFront): roda no seu computador e fala com a API e o Cognito que
estão na AWS. Outra porta: `-c frontendUrl=http://localhost:8080` no deploy (Cognito só aceita `http` em localhost).

### 1. Deploy (Git Bash no Windows)

Requisitos: Node 24, uv, AWS CLI com um perfil de administrador na conta. O empacotamento das Lambdas usa o `uv`
local (wheels Linux ARM64), sem Docker: cada Lambda vira um `.zip` montado numa pasta do seu usuário
(`%LOCALAPPDATA%\logistica-x402-lambda` no Windows, fora do OneDrive) e reaproveitado enquanto o `uv.lock` e o
código não mudam. O CDK só copia esse arquivo para o `cdk.out`, o que evita o `EPERM ... rename asset.*-building` do Windows (antivírus ou
OneDrive segurando a pasta). Se esse erro aparecer de uma versão anterior, apague `infra/cdk.out` antes do deploy.

```bash
export AWS_PROFILE=seu-perfil AWS_REGION=us-east-1 AWS_DEFAULT_REGION=us-east-1
export MSYS_NO_PATHCONV=1      # Git Bash: não converter /aws/lambda/... em caminho do Windows
CONTA=$(aws sts get-caller-identity --query Account --output text)

cd infra
npm ci --ignore-scripts
npx cdk bootstrap "aws://$CONTA/us-east-1"          # uma vez por conta/região

# Reaproveita a chave KMS da Fase 3 (a carteira 0x549c…57d1 já tem USDC de teste).
KEY_ARN=$(aws kms describe-key --key-id alias/fellowship-buyer --query KeyMetadata.Arn --output text)
npx cdk diff --all -c walletKmsKeyArn="$KEY_ARN"     # revise as mudanças de IAM
npx cdk deploy --all -c walletKmsKeyArn="$KEY_ARN" --require-approval never
cd ..
```

No Git Bash o `npx` roda sem TTY e o CDK não consegue perguntar "y/n" ("terminal (TTY) is not attached"). Por isso
a revisão das mudanças de IAM é feita antes, com `cdk diff`, e o deploy segue com `--require-approval never`. No
PowerShell ou no cmd dá para omitir a flag e confirmar com "y".

Se um deploy anterior da versão com CloudFront deixou `LogisticaX402Buyer` em `ROLLBACK_COMPLETE` ou
`UPDATE_ROLLBACK_FAILED`, confira com `aws cloudformation describe-stacks --stack-name LogisticaX402Buyer --query
"Stacks[0].StackStatus"` e apague antes de repetir o deploy: `cd infra && npx cdk destroy LogisticaX402Buyer`.
Se a stack estiver saudável, o novo deploy remove o bucket e a distribuição sozinho.

Sem `-c walletKmsKeyArn=...` a stack cria uma chave nova (`alias/logistica-x402-buyer`, mantida mesmo se a stack
for apagada); nesse caso rode `BUYER_KMS_KEY_ARN=alias/logistica-x402-buyer uv run python -m buyer endereco` e mande
USDC de teste para o endereço em <https://faucet.circle.com/> (Base Sepolia). O `payTo` do seller (e a allowlist do
buyer) vem de `sellerPayTo` em `infra/cdk.json`; troque com `-c sellerPayTo=0x...` se quiser. O modo agente usa
`global.anthropic.claude-opus-5-5` (`-c bedrockModelId=...`): habilite o acesso ao modelo no console do Bedrock.

Saídas usadas nos próximos passos:

```bash
saida() { aws cloudformation describe-stacks --stack-name "$1" \
  --query "Stacks[0].Outputs[?OutputKey=='$2'].OutputValue" --output text; }
SELLER=$(saida LogisticaX402Seller SellerUrl); API=$(saida LogisticaX402Buyer ApiUrl)
POOL=$(saida LogisticaX402Buyer UserPoolId)
CLIENT=$(saida LogisticaX402Buyer ClientId);  TABELA=$(saida LogisticaX402Wallet TabelaLedger)
```

### 2. Seller público: 402 sem pagar

```bash
curl -s "${SELLER}catalogo" | head -c 300; echo
curl -s -o /dev/null -w "%{http_code}\n" -X POST "${SELLER}rede-economica/cotacoes" \
  -H "content-type: application/json" -d '{"origem":"SAO","destino":"CWB","peso_kg":10,"volume_m3":0.05}'   # 402
```

### 3. Usuário convidado (sem cadastro público)

```bash
EMAIL=voce@exemplo.com     # um e-mail seu: o Cognito manda a senha temporária para ele
aws cognito-idp admin-create-user --user-pool-id "$POOL" --username "$EMAIL" \
  --user-attributes Name=email,Value="$EMAIL" Name=email_verified,Value=true --desired-delivery-mediums EMAIL
```

### 4. Frontend local com login no Cognito

Num terminal separado, na raiz do repositório (o `config.json` só tem dados públicos e fica fora do Git):

```bash
export AWS_PROFILE=seu-perfil AWS_REGION=us-east-1
aws cloudformation describe-stacks --stack-name LogisticaX402Buyer \
  --query "Stacks[0].Outputs[?OutputKey=='FrontendConfig'].OutputValue" --output text > frontend/config.json
cat frontend/config.json
uv run python -m http.server 5173 --bind 127.0.0.1 --directory frontend
```

Abra **http://localhost:5173** (use `localhost`, não `127.0.0.1`: é o endereço cadastrado no Cognito), clique em
**Entrar**, use a senha temporária do e-mail e defina a definitiva (12+ caracteres com maiúscula, minúscula, número e
símbolo; evite vírgula para o passo 5). Em **Opções avançadas** fica o teto por tarefa. `Ctrl+C` para o servidor.

### 5. Teste 401 (sem token, nada criado) e 200 (usuário convidado)

```bash
CORPO='{"origem":"SAO","destino":"CWB","prazo":"2026-12-18T12:00","data_coleta":"2026-12-14","tolerancia_brl":10}'

# Sem token: 401 do autorizador JWT, a Lambda nem é chamada e nenhuma tarefa aparece no ledger.
aws dynamodb scan --table-name "$TABELA" --select COUNT --query Count
curl -s -w "\n%{http_code}\n" -X POST "${API}tarefas" -H "content-type: application/json" -d "$CORPO"
curl -s -w "\n%{http_code}\n" -X PUT "${API}config" -H "content-type: application/json" -d '{"teto_usdc":"1"}'
aws dynamodb scan --table-name "$TABELA" --select COUNT --query Count     # mesmo número de antes

# Com o usuário convidado: token de acesso (fluxo de admin, exige credencial IAM).
read -rsp "Senha de $EMAIL: " SENHA; echo
TOKEN=$(aws cognito-idp admin-initiate-auth --user-pool-id "$POOL" --client-id "$CLIENT" \
  --auth-flow ADMIN_USER_PASSWORD_AUTH --auth-parameters "USERNAME=$EMAIL,PASSWORD=$SENHA" \
  --query AuthenticationResult.AccessToken --output text); unset SENHA
curl -s -w "\n%{http_code}\n" "${API}config" -H "authorization: Bearer $TOKEN"                       # 200
curl -s -w "\n%{http_code}\n" -X PUT "${API}config" -H "authorization: Bearer $TOKEN" \
  -H "content-type: application/json" -d '{"teto_usdc":"0.05"}'                                       # 200
TAREFA=$(curl -s -X POST "${API}tarefas" -H "authorization: Bearer $TOKEN" \
  -H "content-type: application/json" -d "$CORPO" | sed -E 's/.*"tarefa_id": *"([^"]+)".*/\1/')   # 202
sleep 20; curl -s "${API}tarefas/$TAREFA" -H "authorization: Bearer $TOKEN"; echo                    # 200

# Tentar mandar o teto no corpo do pedido: 400 e nada criado.
curl -s -w "\n%{http_code}\n" -X POST "${API}tarefas" -H "authorization: Bearer $TOKEN" \
  -H "content-type: application/json" -d '{"origem":"SAO","destino":"CWB","prazo":"2026-12-18T12:00","teto":"9"}'
```

Logs (só ids, valores e hash; nunca headers de pagamento nem tokens):
`aws logs tail /aws/lambda/logistica-x402-buyer-pagamento --since 15m`.

Para remover: `cd infra && npx cdk destroy --all` (a chave KMS criada pela stack é mantida na conta de propósito).

### Evidência: deploy na AWS (Fase 4)

Deploy manual em `us-east-1` em 14/12/2026, reaproveitando a chave KMS da Fase 3 (carteira
`0x549c760167b3303F2e0961c8A24538f551EC57d1`). API do buyer: `https://7ybiou1dfi.execute-api.us-east-1.amazonaws.com/`.

| Teste | Resultado |
|---|---|
| Seller `GET /catalogo` | 200, rede `eip155:84532`, ativo USDC Sepolia, `payTo` `0xE655…9CA8` |
| Seller `POST /rede-economica/cotacoes` sem pagamento | **402** |
| Buyer sem token: `GET`/`PUT /config`, `POST /tarefas`, `GET /tarefas/{id}` | **401** (`Unauthorized`); itens no ledger: 2 antes e 2 depois |
| Buyer com usuário convidado: `GET /config` e `PUT /config` (0,05) | **200** |
| `POST /tarefas` (SAO → CWB até 18/12 12h, tolerância R$ 10) e `GET /tarefas/{id}` | **202** e **200**: `concluida` em ~16 s, teto 0,05, gasto 0,05, sem bloqueios |
| `POST /tarefas` com `"teto":"9"` no corpo | **400** `pedido_invalido` (`verifique: teto`), nada criado |

Resultado da tarefa `tarefa-beeae671734249ea9e67662555125af7`: Rodoviário Araucária (R$ 52,40, entrega 16/12 18h),
R$ 2,45 mais cara que a Ipê, mas a pontualidade (93,6% vs 90,1%) mudou a escolha. Transações na Base Sepolia:
econômica [`0x118c3766…48ff`](https://sepolia.basescan.org/tx/0x118c376654c7296baeffc32445f9bcf020be072ffa2d33cf24eb42c0a41e48ff),
pontualidade [`0xd3e97dca…5a0a`](https://sepolia.basescan.org/tx/0xd3e97dcae1a0bd0248bd68a8c4c661187b1ac0320fb63f26610aea80faa05a0a),
pontualidade [`0xd5b1ee7f…ca19`](https://sepolia.basescan.org/tx/0xd5b1ee7fbb76a65f24ff7e0c07611e08ed3d0ff28d5ba9dc934818026864ca19).

## Deploy

Sempre **manual**, do terminal (`cd infra && npx cdk deploy --all`, passo a passo acima). Os workflows do GitHub só
fazem lint, testes e `cdk synth` com cdk-nag (sem empacotar as Lambdas: `-c pularEmpacotamento=true`).

## Ativando no GitHub (uma vez)

1. Abrir o primeiro PR para os checks rodarem, depois aplicar o ruleset: `bash scripts/apply-ruleset.sh` (precisa de `gh` com admin).
2. Settings → Code security: ligar **Dependabot alerts/security updates**, **Secret scanning** e **Push protection**.
3. Settings → General → Pull Requests: permitir só *squash merge*.
