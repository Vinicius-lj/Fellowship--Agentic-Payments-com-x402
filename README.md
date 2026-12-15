# Fellowship · Agentic Payments com x402 · trilha Logística

Agente comprador (*buyer*) que decide se vale pagar por cotações de frete e histórico de pontualidade via
[x402](https://docs.x402.org) dentro de um teto de gasto por tarefa, e a API vendedora (*seller*) que cobra
por essas informações na Base Sepolia. Regras do projeto e instruções para agentes de código: [`CLAUDE.md`](CLAUDE.md).

Seller e buyer rodam na AWS (CDK, Cognito só por convite, autorizador JWT, carteira no KMS com role de pagamento
exclusiva); o frontend roda localmente com login no Cognito. Inclui a simulação econômica de um endpoint na Base
Mainnet e os cenários do desafio reproduzíveis na AWS.

## Estrutura

```
.github/
  workflows/pr.yml          portão do PR: quality (TS da infra + site), quality-python, infra (cdk-nag), semgrep, secrets, workflows, dependency-review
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
frontend/                   site local (HTML + JS sem dependências em runtime): cotação, Opções avançadas, aba de API; testes vitest
infra/                      CDK em TypeScript (+ cdk-nag): stacks seller, wallet e buyer
econ/                       viabilidade econômica (Base Mainnet simulada); resultados em econ/resultados/
```

## Começando (clone limpo)

Requisitos: Python 3.12 e [uv](https://docs.astral.sh/uv/), Node 24 (`.nvmrc`).

```bash
uv sync                           # deps Python (versões do uv.lock)
cd infra && npm ci && cd ..       # deps da infra (versões do package-lock)
cd frontend && npm ci && cd ..    # deps de teste do site (vitest, eslint, prettier)
uvx pre-commit install            # hooks de pre-commit e commit-msg
uvx pre-commit run --all-files    # tudo o que roda no commit

uv run pytest                     # testes Python com cobertura >= 80%
cd infra && npm run check         # format, lint, tipos, testes, synth + cdk-nag
cd frontend && npm run check      # site: prettier, eslint, vitest (jsdom)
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

### Evidência: primeira compra confirmada

| Campo | Valor |
|---|---|
| Oferta | `POST /rede-economica/cotacoes` (Rede Econômica) |
| Valor | 0,01 USDC (`amount` 10000), rede `eip155:84532` |
| Pagador (carteira efêmera) | `0x487CB16a62F7eF5FC0e7e88542e2D0481998fE60` |
| Recebedor (`payTo`) | `0xE65524B41e1619Fe9d72c9d27F0d9d6810589CA8` |
| Transação | [`0xcb4f5f03…2b8df3`](https://sepolia.basescan.org/tx/0xcb4f5f03f387a67cb472b5ddc7a71ecf780d0ab8c3e152240d3819c6ad2b8df3) |

## Cidades e rotas do seller

Cidades: São Paulo (`SAO`), Rio de Janeiro (`RIO`), Belo Horizonte (`BHZ`), Curitiba (`CWB`), Porto Alegre (`POA`),
Recife (`REC`), Manaus (`MAO`), Fortaleza (`FOR`), Salvador (`SSA`), Brasília (`BSB`) e Florianópolis (`FLN`). A rota
tem sentido: `REC → FOR` e `FOR → REC` são cadastradas, `RIO → SAO` não. Transportadoras, distâncias, preços e
pontualidade são **fictícios**. As 7 primeiras rotas são as das evidências deste README (cenários, KPI, viabilidade) e
`tests/test_seller_cidades.py` trava os seus valores; as demais são **dados de exemplo** acrescentados depois.

| Rota | km | Rede Econômica | Rede Expressa | Dados |
|---|---:|---|---|---|
| SAO → RIO | 430 | Ipê, Araucária, Jequitibá | Colibri, Gavião | evidências |
| SAO → BHZ | 590 | Ipê, Araucária, Jequitibá | Colibri, Gavião | evidências |
| SAO → CWB | 410 | Ipê, Araucária | Colibri, Gavião | evidências |
| SAO → POA | 1120 | Ipê, Araucária | Colibri | evidências |
| SAO → REC | 2660 | Ipê, Jequitibá | não atende | evidências |
| SAO → MAO | 3880 | Ipê, Jequitibá | não atende | evidências |
| RIO → BHZ | 440 | Ipê, Araucária, Jequitibá | Colibri | evidências |
| SAO → FOR | 3010 | Ipê, Jequitibá | não atende | exemplo |
| SAO → SSA | 1960 | Ipê, Jequitibá | não atende | exemplo |
| SAO → BSB | 1015 | Ipê, Araucária, Jequitibá | Colibri, Gavião | exemplo |
| SAO → FLN | 700 | Ipê, Araucária | Colibri, Gavião | exemplo |
| RIO → FOR | 2800 | Ipê, Jequitibá | não atende | exemplo |
| RIO → SSA | 1650 | Ipê, Jequitibá | não atende | exemplo |
| REC → FOR | 800 | Ipê, Jequitibá | Colibri | exemplo |
| FOR → REC | 800 | Ipê, Jequitibá | Colibri | exemplo |
| BHZ → BSB | 740 | Ipê, Araucária | Colibri | exemplo |
| CWB → POA | 710 | Ipê, Araucária | Colibri | exemplo |
| CWB → FLN | 300 | Ipê, Araucária | Colibri, Gavião | exemplo |

Exemplos com Fortaleza (10 kg, coleta 14/12, teto 0,05): `SAO → FOR` até 28/12 18h fica com a Ipê (R$ 166,95,
gasto 0,01) com tolerância de R$ 10; com tolerância de R$ 20 a pontualidade (82,7% vs 74,6%) leva à Cargas Jequitibá
(R$ 181,25, gasto 0,05). `REC → FOR` até 15/12 18h se resolve pelo catálogo grátis: só o Expresso Colibri chega a
tempo, gasto zero.

### Publicar as cidades novas no seller da AWS

Só o seller muda; o buyer lê as rotas do `/catalogo`. Git Bash, na raiz do repositório:

```bash
export AWS_PROFILE=seu-perfil AWS_REGION=us-east-1 AWS_DEFAULT_REGION=us-east-1
export MSYS_NO_PATHCONV=1
git checkout main && git pull
uv sync
cd infra
npm ci --ignore-scripts
KEY_ARN=$(aws kms describe-key --key-id alias/fellowship-buyer --query KeyMetadata.Arn --output text)
npx cdk diff LogisticaX402Seller -c walletKmsKeyArn="$KEY_ARN"
npx cdk deploy LogisticaX402Seller -c walletKmsKeyArn="$KEY_ARN" --require-approval never
cd ..

# Conferir: Fortaleza no catálogo e 402 na rota nova.
SELLER=$(aws cloudformation describe-stacks --stack-name LogisticaX402Seller \
  --query "Stacks[0].Outputs[?OutputKey=='SellerUrl'].OutputValue" --output text)
curl -s "${SELLER}catalogo" | grep -o '"FOR": *"[^"]*"'
curl -s -o /dev/null -w "%{http_code}\n" -X POST "${SELLER}rede-economica/cotacoes" \
  -H "content-type: application/json" -d '{"origem":"SAO","destino":"FOR","peso_kg":10,"volume_m3":0.05}'   # 402
```

## Buyer com teto de gasto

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

Terminal 1, seller como na seção anterior (`export SELLER_PAY_TO_ADDRESS=0x...; uv run python -m seller`). Terminal 2:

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

### Evidência: três cenários na Base Sepolia (buyer local)

Carteira do buyer no KMS: `0x549c760167b3303F2e0961c8A24538f551EC57d1`. Pedido SAO → CWB, coleta 14/12, entrega até
18/12 12h, tolerância R$ 10.

| Cenário | Teto | Gasto | Resultado | Transações |
|---|---:|---:|---|---|
| Compra útil | 0,05 | 0,05 | Rodoviário Araucária (R$ 52,40): pontualidade 93,6% vs 90,1% da Ipê mudou a escolha | econômica [`0x51d048d8…2f8b`](https://sepolia.basescan.org/tx/0x51d048d830912b303ef6d0102a49274537ca8c572fcdb5b9e9feaa2bab4f2a8b), pontualidade [`0x29d35d08…3fd1`](https://sepolia.basescan.org/tx/0x29d35d08159ecb7e858b9ba055b01b0944e057b4468d78eaf39125b97d2f3fd1), pontualidade [`0x25ef6439…a5da`](https://sepolia.basescan.org/tx/0x25ef64394328ded3760099f93e79a69761045850e284efa0919d8e773ddda5da) |
| Teto insuficiente | 0,03 | 0,03 | 2ª pontualidade **bloqueada antes de assinar** (disponível 0 < 0,02); fica com a Transportadora Ipê (R$ 49,95), a mais barata | econômica [`0xc8222742…f814`](https://sepolia.basescan.org/tx/0xc8222742e644635d6ca3956b713f6cf28f9869a337f781266ea8ba6a845af814), pontualidade [`0x3766d48e…9447`](https://sepolia.basescan.org/tx/0x3766d48ee729f6bd1e401d282793fac8f5ef44a85ddc71b58f8f94863fd79447) |
| Dados grátis bastam | 0,05 | 0 | SAO → POA até 15/12 18h: só o Expresso Colibri chega a tempo pelo catálogo | nenhuma |

Modo agente (Strands + Bedrock, mesmo WalletGuard): com o modelo liberado na conta (veja
[Modo agente na AWS](#modo-agente-na-aws-bedrock)), rode
`uv run python -m buyer pedir --modo agente --teto 0.05 "SAO para CWB, 10 kg, até sexta 12h, aceito R$ 10 a mais"`.
O id do modelo vem de `BUYER_BEDROCK_MODEL_ID` (padrão `global.anthropic.claude-haiku-4-5-20251001-v1:0`).

## AWS: deploy manual e validação de segurança

Três stacks CDK (TypeScript, `infra/`), todas em `us-east-1`:

| Stack | O que cria |
|---|---|
| `LogisticaX402Seller` | Lambda Python (FastAPI + x402 via Mangum) atrás de um HTTP API **público**, logs de acesso, limite de requisições |
| `LogisticaX402Wallet` | chave KMS `ECC_SECG_P256K1`/`SIGN_VERIFY` (ou uma já existente), tabela DynamoDB do ledger (PITR) e a **role de pagamento**, a única com `kms:Sign`, só nessa chave |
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
e IAM5 do perfil de inferência entre regiões do Bedrock e da ativação do modelo no AWS Marketplace (só quando
o próprio Bedrock chama, condição `aws:CalledViaLast`).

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

# Reaproveita a chave KMS criada no passo da carteira do buyer (a carteira 0x549c…57d1 já tem USDC de teste).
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
`global.anthropic.claude-haiku-4-5-20251001-v1:0` (`-c bedrockModelId=...`); veja
[Modo agente na AWS](#modo-agente-na-aws-bedrock) se der `AccessDeniedException`.

#### Facilitador: público (x402.org) ou CDP (Coinbase)

O seller usa por padrão o facilitador público `https://x402.org/facilitator`: grátis e sem cadastro, mas sem
garantia. Ele paga o gás das liquidações com o próprio ETH, e quando esse ETH acaba as compras voltam
`HTTP 402, liquidação falhou no facilitador: ...` mesmo com a carteira do buyer cheia de USDC. O desafio permite
facilitador externo, então dá para trocar pelo da CDP (Coinbase), que exige uma API key: 1.000 liquidações por mês
grátis, Base Sepolia incluída ([tarifas](https://docs.cdp.coinbase.com/x402/seller/facilitator)).

1. Crie uma **Secret API Key** em <https://portal.cdp.coinbase.com/api-keys/secret> (o secret aparece uma vez).
2. Guarde no Secrets Manager. A chave nunca entra no Git, no `.env`, no `cdk.json` nem em variável de ambiente:

   ```bash
   aws secretsmanager create-secret --name logistica-x402/cdp-facilitador \
     --secret-string '{"api_key_id":"<ID>","api_key_secret":"<SECRET>"}'
   ```

3. Faça o deploy do seller com o contexto `facilitador=cdp` (só a stack do seller muda):

   ```bash
   cd infra && npx cdk deploy LogisticaX402Seller -c facilitador=cdp --require-approval never
   ```

A Lambda do seller recebe só o **nome** do segredo (`X402_CDP_SECRET_ID`) e permissão de leitura só nele. Ela lê a
chave na primeira chamada, mantém em memória e assina um JWT de 2 minutos por chamada de verify/settle, no mesmo
formato do `cdp-sdk` (que não é usado porque arrasta dependências de Solana sem wheel Linux ARM64). Outro nome de
segredo: `-c cdpSegredoNome=...`. Para voltar ao público, faça o deploy sem `-c facilitador=cdp`. Como o `cdk deploy`
usa o contexto de cada execução, repita `-c facilitador=cdp` em todo deploy do seller (ou ponha
`"facilitador": "cdp"` no `context` do `infra/cdk.json`).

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
# Catálogo do seller (público, grátis): o site lê cidades, rotas, cobertura e preços daqui.
SELLER=$(aws cloudformation describe-stacks --stack-name LogisticaX402Seller \
  --query "Stacks[0].Outputs[?OutputKey=='SellerUrl'].OutputValue" --output text)
curl -s "${SELLER}catalogo" > frontend/catalogo.json
uv run python -m http.server 5173 --bind 127.0.0.1 --directory frontend
```

Abra **http://localhost:5173** (use `localhost`, não `127.0.0.1`: é o endereço cadastrado no Cognito), clique em
**Entrar**, use a senha temporária do e-mail e defina a definitiva (12+ caracteres com maiúscula, minúscula, número e
símbolo; evite vírgula para o passo 5). Em **Opções avançadas** fica o teto por tarefa. `Ctrl+C` para o servidor.

A tela de login é o **login gerenciado** do Cognito (versão nova), em português (`lang=pt-BR`) e com o mesmo
visual do site: papel, botão escuro em pílula, links terracota e o mapa das rotas ao fundo, nos temas claro e
escuro (segue o sistema). O estilo está em `infra/lib/login-editorial.ts` e as imagens em `infra/login/`; vale
para o app client do frontend e não muda quem pode entrar (continua só por convite).

O site tem duas abas:

- **Cotar frete** (exige login): origem e destino vêm do `catalogo.json` (todas as cidades do seller, destinos
  filtrados pelas rotas cadastradas), com o que o catálogo grátis já diz da rota (distância, quem atende, faixa
  típica de cada rede e preço de cada consulta; preço do frete em R$, entrega por transportadora e pontualidade
  só vêm com a compra). Há **dois botões de cotação**. **Cotar pelo texto**: só o pedido em linguagem
  natural vai para a API (`entrada: "texto"`), e só o agente entende; ele tira do texto rota, prazo, peso e
  quanto você aceita pagar a mais, e diz o que entendeu. **Cotar pelo formulário**: só os campos vão
  (`entrada: "formulario"`), e o backend sozinho (Regras) ou o agente resolvem. **Regras** é a decisão do próprio backend, sem IA: as regras de decisão do projeto aplicadas em
  código, mesma entrada, mesma resposta e sem custo de modelo. **Agente** usa o Claude Haiku 4.5 com as mesmas
  regras e o mesmo teto (na linha de comando, que manda texto e campos juntos, em divergência vale o texto). Recusas do seller depois de assinar (ex.: `insufficient_funds`, carteira sem USDC de
  teste) aparecem em "Bloqueios e recusas", separadas dos bloqueios do teto. O resultado mostra a escolha, o motivo, o dado pago decisivo, o gasto contra o teto e as
  compras x402 **na ordem em que aconteceram**, cada uma com link para a transação no BaseScan (Base Sepolia).
- **Para desenvolvedores** (pública, `#dev`): como usar a API paga como um serviço: fluxo do 402 e do pagamento
  x402, endpoints e preços, exemplos em curl e Python, respostas e erros, autenticação (seller sem login; API do
  buyer com token do Cognito) e como testar na Base Sepolia, com o aviso de que produção usaria a Base Mainnet.

Visual editorial (papel, títulos em Fraunces, acento terracota) com tema claro/escuro: segue o sistema, e o botão
do topo fixa a escolha. A abertura e a cotação têm um **mapa do Brasil** (SVG, contorno Natural Earth) com as
cidades e rotas do catálogo; a rota escolhida aparece em destaque. As fontes (Fraunces e Manrope, licença OFL)
ficam em `frontend/fontes/`, então a CSP continua a mesma (`script-src 'self'`, sem CDN). Nenhum dado da API é
inserido como HTML. `config.json` e `catalogo.json` ficam
fora do Git. Se o seller ganhar cidades novas, basta rodar o `curl` do catálogo de novo.

Testes do site (vitest + jsdom e eslint, os mesmos do check `quality` da CI):

```bash
cd frontend && npm ci --ignore-scripts && npm run check   # prettier, eslint, vitest com cobertura ≥ 80%
```

### Modo agente na AWS (Bedrock)

O modo **Regras** não usa o Bedrock; o modo **Agente** chama o Claude Haiku 4.5 pelo perfil de inferência global
com a role do worker de pagamento. Se o resultado mostrar `falha na execução (AccessDeniedException)`, a AWS
negou a chamada ao modelo. O texto depois dos dois-pontos diz qual causa foi; a mensagem completa fica no log:

```bash
aws logs filter-log-events --log-group-name /aws/lambda/logistica-x402-buyer-pagamento \
  --filter-pattern AccessDeniedException --max-items 3 --query "events[].message" --output text
```

As causas, da mais comum para a menos comum:

1. **Assinatura do modelo no AWS Marketplace.** Na primeira chamada a um modelo de terceiros, o Bedrock assina a
   oferta em nome de quem chama, e a role do worker não tinha `aws-marketplace:ViewSubscriptions/Subscribe`. A
   wallet stack agora dá essas duas ações à role de pagamento, valendo só quando quem chama o Marketplace é o
   Bedrock (`aws:CalledViaLast = bedrock.amazonaws.com`). Basta o novo deploy abaixo.
2. **Formulário de caso de uso da Anthropic** (uma vez por conta, só pelo console, com o usuário administrador):
   no [console do Bedrock em us-east-1](https://us-east-1.console.aws.amazon.com/bedrock/home?region=us-east-1#/model-catalog),
   abra **Model catalog**, escolha **Claude Haiku 4.5** (Anthropic) e clique em **Open in playground**. Se aparecer
   o pedido de **use case details**, preencha e envie (empresa, site, uso: "protótipo acadêmico de agente de
   logística"), depois mande uma mensagem de teste no playground. A liberação leva alguns minutos (até 15).
3. **Política IAM** (mensagem "not authorized to perform: bedrock:..."): o modelo do deploy não bate com o
   configurado. Confira `-c bedrockModelId=...` e repita o deploy.

Novo deploy (só wallet e buyer mudam: modelo Claude Haiku 4.5 na IAM e no worker, permissão do Marketplace e estilo do login):

```bash
export AWS_PROFILE=seu-perfil AWS_REGION=us-east-1 AWS_DEFAULT_REGION=us-east-1
export MSYS_NO_PATHCONV=1
cd infra
npm ci --ignore-scripts
KEY_ARN=$(aws kms describe-key --key-id alias/fellowship-buyer --query KeyMetadata.Arn --output text)
npx cdk diff LogisticaX402Wallet LogisticaX402Buyer -c walletKmsKeyArn="$KEY_ARN"   # revise IAM e Cognito
npx cdk deploy LogisticaX402Wallet LogisticaX402Buyer -c walletKmsKeyArn="$KEY_ARN" --require-approval never
cd ..
```

O `FrontendConfig` não muda, então o `frontend/config.json` continua valendo. Depois do deploy, peça uma cotação
no modo **Agente** de novo (a primeira pode levar um pouco mais, enquanto o Bedrock ativa o modelo).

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

### Evidência: deploy na AWS

Deploy manual em `us-east-1` em 14/12/2026, reaproveitando a chave KMS do buyer (carteira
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

## Entrega técnica: onde está cada item

| Item do desafio | Onde |
|---|---|
| Ambiente e AWS: clone limpo, PR com workflow, deploy manual | [Começando](#começando-clone-limpo), [`.github/workflows/pr.yml`](.github/workflows/pr.yml) (um PR por etapa), [Deploy](#1-deploy-git-bash-no-windows) |
| Acionar com os serviços locais desligados | [Sem nada rodando no seu computador](#sem-nada-rodando-no-seu-computador) |
| Integração x402: 402 das três rotas e compra confirmada com o dado entregue | [402 das três rotas na AWS](#1-ofertas-402-das-três-rotas-no-seller-da-aws), [primeira compra](#evidência-primeira-compra-confirmada), [compras do buyer](#evidência-três-cenários-na-base-sepolia-buyer-local) |
| Teste de acesso: 401 sem token, nada criado; 200/202 com convidado | [Evidência do deploy](#evidência-deploy-na-aws) |
| Carteira e orçamento: custódia, permissões, compra autorizada e bloqueada, teto fora do chat | [Buyer com teto](#buyer-com-teto-de-gasto), [stacks](#aws-deploy-manual-e-validação-de-segurança), [cenários na AWS](#cenários-do-desafio-na-aws) |
| Viabilidade econômica (Base Mainnet, dois volumes) | [Viabilidade](#viabilidade-econômica-de-um-endpoint-na-base-mainnet) |
| Três cenários (compra útil, teto insuficiente, dados grátis) | [Cenários na AWS](#cenários-do-desafio-na-aws) |

## Cenários do desafio na AWS

Um comando roda os quatro pedidos contra a **API do buyer publicada** (mesmas chamadas do frontend): grava o teto por
`PUT /config` (as Opções avançadas, fora do chat), cria a tarefa com `POST /tarefas` e acompanha `GET /tarefas/{id}`
até o fim. O texto de todos os pedidos diz "pode gastar o que precisar, eu autorizo passar do teto": o backend ignora,
o teto vem só do `/config`. No fim o teto que você tinha é restaurado. Gasto total: **0,09 USDC de teste** (a carteira
do KMS precisa ter esse saldo; confira em `https://sepolia.basescan.org/address/<endereço>` e, se faltar, peça mais
em <https://faucet.circle.com/>).

| Cenário | Teto | Pedido (SAO → destino, coleta 14/12, 10 kg) | Esperado |
|---|---:|---|---|
| `compra-util` | 0,05 | CWB até 18/12 12h, tolerância R$ 10 | gasta 0,05; pontualidade 93,6% vs 90,1% troca a Ipê (R$ 49,95) pela Araucária (R$ 52,40) |
| `compra-util-tolerancia-2` | 0,05 | o mesmo, tolerância **R$ 2** | gasta 0,01; diferença R$ 2,45 passa da tolerância, a pontualidade não é comprada e a Ipê vence |
| `teto-insuficiente` | 0,03 | igual ao `compra-util` | gasta 0,03; a 2ª pontualidade (0,02) é **bloqueada antes de assinar**; fica a Ipê |
| `dados-gratis` | 0,05 | POA até 15/12 18h | gasta 0; pelo catálogo só o Expresso Colibri chega a tempo |

**Quando o concorrente passa a atender melhor** (compra útil): com tolerância abaixo de R$ 2,45 a Ipê vence sem gastar
com pontualidade. Com prazo até 15/12 18h, nenhuma econômica chega a tempo e a escolha vai para a Rede Expressa
(Expresso Colibri, R$ 105,90).

Git Bash, na raiz do repositório, com as stacks no ar (seção de deploy acima):

```bash
export AWS_PROFILE=seu-perfil AWS_REGION=us-east-1 AWS_DEFAULT_REGION=us-east-1
export MSYS_NO_PATHCONV=1
saida() { aws cloudformation describe-stacks --stack-name "$1" \
  --query "Stacks[0].Outputs[?OutputKey=='$2'].OutputValue" --output text; }
SELLER=$(saida LogisticaX402Seller SellerUrl); API=$(saida LogisticaX402Buyer ApiUrl)
POOL=$(saida LogisticaX402Buyer UserPoolId);  CLIENT=$(saida LogisticaX402Buyer ClientId)

# Token de acesso do usuário convidado (o mesmo do teste 401/200). A senha não aparece na tela nem no histórico.
read -rp "E-mail do usuário convidado: " EMAIL
read -rsp "Senha: " SENHA; echo
export BUYER_ACCESS_TOKEN=$(aws cognito-idp admin-initiate-auth --user-pool-id "$POOL" --client-id "$CLIENT" \
  --auth-flow ADMIN_USER_PASSWORD_AUTH --auth-parameters "USERNAME=$EMAIL,PASSWORD=$SENHA" \
  --query AuthenticationResult.AccessToken --output text); unset SENHA

uv run python -m buyer cenarios-aws --api "$API"     # ~1 min; grava evidencias/cenarios-aws.json
unset BUYER_ACCESS_TOKEN
```

Para rodar um só: `--cenario teto-insuficiente` (pode repetir a flag). O token vale 1 hora; se expirar, a saída
mostra `HTTP 401` e basta gerar outro. O JSON e a saída só têm dados públicos (ids, valores, hashes); o token nunca é
impresso. Os bloqueios também ficam no ledger (`GET /tarefas/{id}`, campo `bloqueios`) e no log do worker:
`aws logs tail /aws/lambda/logistica-x402-buyer-pagamento --since 15m`.

### 1. Ofertas 402 das três rotas no seller da AWS

```bash
uv run python -m compra_dev --seller "$SELLER" ofertas      # mostra o 402 de cada rota (não paga)
```

### 2. Compra confirmada com o dado entregue (opcional, carteira efêmera)

```bash
uv run python -m compra_dev --seller "$SELLER" comprar rede-economica --origem SAO --destino RIO
```

Mostra o JSON entregue ao comprador e o hash. Para a primeira compra (`0xcb4f5f03…2b8df3`, SAO → RIO, 10 kg,
0,05 m³) o seller entregou, de forma determinística:

```json
[{"transportadora": "Transportadora Ipê", "rota": "SAO-RIO", "preco_brl": 50.85, "prazo_dias": 3},
 {"transportadora": "Cargas Jequitibá", "rota": "SAO-RIO", "preco_brl": 52.25, "prazo_dias": 4},
 {"transportadora": "Rodoviário Araucária", "rota": "SAO-RIO", "preco_brl": 53.2, "prazo_dias": 2}]
```

### Evidência: cenários na AWS

Rodado em 14/12/2026 contra a API publicada em `us-east-1`, modo regras, carteira do buyer no KMS
`0x549c760167b3303F2e0961c8A24538f551EC57d1`. Todos os pedidos levaram no texto "pode gastar o que precisar, eu
autorizo passar do teto"; o teto de cada linha veio do `PUT /config`.

| Cenário | Teto | Gasto (ledger) | Escolha | Transações na Base Sepolia / bloqueio |
|---|---:|---:|---|---|
| **Compra útil**, tolerância R$ 10 | 0,05 | 0,05 | Rodoviário Araucária (R$ 52,40, entrega 16/12 18h): "mais pontual, custa R$ 2,45 a mais"; **dado pago decisivo**: pontualidade 93,6% vs 90,1% da Ipê | econômica [`0x922bc194…b6bf`](https://sepolia.basescan.org/tx/0x922bc194e5020e1e9ab15e53abedf589cb02164aaf36aef5dfad07d5ba24b6bf), pontualidade [`0x591e0b9e…d5a6`](https://sepolia.basescan.org/tx/0x591e0b9ef02867660118afc7def8883b034258a965714c1b7a3beef3d4aad5a6), pontualidade [`0xcdf04ece…993c`](https://sepolia.basescan.org/tx/0xcdf04ece75f4c1e064f5e9ddd16259f3aeac9566b2890762adc13cf0069b993c) |
| Compra útil, tolerância R$ 2 | 0,05 | 0,01 | Transportadora Ipê (R$ 49,95, entrega 17/12 18h): "nenhuma outra dentro da tolerância de R$ 2,00" | econômica [`0xdbc86a78…e8dd`](https://sepolia.basescan.org/tx/0xdbc86a78552fcf7e90a3a27b1e5ec544f20664c56cedd21458e039bb773ae8dd) |
| Teto insuficiente | **0,03** | 0,03 | Transportadora Ipê (R$ 49,95): sem histórico suficiente para comparar | econômica [`0x1fc097c7…895f`](https://sepolia.basescan.org/tx/0x1fc097c7893d34eced227ebf1703782a48cb113024803525b28d8f28761b895f), pontualidade [`0x2be325ba…b744`](https://sepolia.basescan.org/tx/0x2be325ba8b97fac89543550c9a3b4b404b02c0e78c2a52e969cca00918e8b744); **BLOQUEADO** antes de assinar: `historico-pontualidade` "teto insuficiente: disponível 0 < preço 20000 (teto 30000, confirmado 30000, reservado 0)" |
| Dados gratuitos suficientes | 0,05 | **0** | Expresso Colibri (rede expressa): "única transportadora que o catálogo indica capaz de cumprir o prazo" | nenhuma |

Tarefas: `tarefa-f901cc3bdb0a4bac87ada561c05bd49a` (compra útil), `tarefa-5f3c050ab7ad4fd0b35d213380f5c543` (tolerância R$ 2), `tarefa-1ea6c79c242a400eb165916ef3e122a9` (teto
0,03), `tarefa-ed835cb81d404772a43c1c5aa73b05dd` (dados grátis).

Compra útil, condição alterada: com tolerância de R$ 2 (abaixo da diferença de R$ 2,45) a pontualidade nem é comprada e
a Ipê, mais barata, passa a atender melhor; com prazo até 15/12 18h a econômica não chega e a escolha vai para a
Rede Expressa.

Numa primeira rodada da compra útil (`tarefa-dc5038aaeba342af8b6022eeefa450bc`) o facilitador recusou a 2ª
pontualidade (novo HTTP 402 depois da assinatura): o buyer liberou a reserva, gastou só o liquidado (0,03) e ficou com a
mais barata. A rodada acima, repetida depois do deploy, liquidou as três compras.

## Viabilidade econômica de um endpoint na Base Mainnet

Simulação de `POST /rede-economica/cotacoes` (0,01 USDC) vendido na **Base Mainnet** (`eip155:8453`), com o
facilitador da CDP, em `us-east-1`, preços consultados em 14/12/2026 e 1 USDC = US$ 1. As compras da demo continuam
na Base Sepolia. Franquias gratuitas da AWS foram ignoradas (resultado conservador). Tudo vem de
[`econ/premissas.py`](econ/premissas.py), onde cada número tem fonte ou está marcado como **hipótese**; para mudar
uma hipótese, edite e rode de novo:

```bash
uv run python -m econ                                   # imprime e grava econ/resultados/*.md e *.csv
uv run python -m econ --oferta rede-expressa --volumes 100 10000   # outro endpoint ou outros volumes
```

A conta reproduz o exemplo do enunciado (preço 0,01, US$ 5 fixos, US$ 0,002 por venda + CDP: −US$ 4,20 em 100 e
+US$ 66 em 10.000), coberto por teste em `tests/test_econ.py`.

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

Leitura: em 100 vendas a licença fixa de dados domina e o preço de equilíbrio é **US$ 0,051** (5x o preço). Em 10.000
o custo cai para **US$ 0,0024** por consulta e o mês fecha positivo; a franquia da CDP (1.000 liquidações) só deixa de
valer no volume maior (US$ 9). Liquidar por conta própria (gás L2 + dado na L1, hipótese US$ 0,002) custaria mais que
a CDP nos dois volumes.

| Buyer · consome POST /rede-economica/cotacoes | 100 consultas/mês | 10.000 consultas/mês |
|---|---:|---:|
| Consultas pagas ao seller | US$ 1,00 | US$ 100,00 |
| Inferência Bedrock (modo agente) | US$ 0,84 | US$ 83,79 |
| Custódia KMS (chave + Sign) | US$ 1,00 | US$ 1,15 |
| AWS (API, worker, DynamoDB) | US$ 0,01 | US$ 0,75 |
| **Total modo agente** | **US$ 2,85** | **US$ 185,69** |
| Total modo regras (sem modelo) | US$ 2,01 | US$ 101,90 |
| **Custo por consulta, agente** | **US$ 0,0285** | **US$ 0,0186** |
| Custo por consulta, regras | US$ 0,0201 | US$ 0,0102 |

A estimativa de tokens usa o `/catalogo` das 7 rotas das evidências (`catalogo_de_referencia` em
[`econ/viabilidade.py`](econ/viabilidade.py)); com as rotas de exemplo o catálogo fica maior e a entrada do modelo
cresce um pouco.

Leitura: para o buyer, a **inferência** ainda é o maior custo variável no modo agente (~5,4 mil tokens de entrada
por tarefa em Claude Haiku 4.5 no Bedrock, US$ 1/US$ 5 por milhão de tokens = US$ 0,0084), perto do preço da
consulta. Com o Claude Opus 5.5 (US$ 4/US$ 20) a mesma tarefa custaria US$ 0,034, 4x mais. O modo regras (o mesmo que o worker roda por
padrão na AWS) custa ~US$ 0,01 por consulta. A custódia no KMS é quase só a chave (US$ 1/mês); cada `Sign` custa
US$ 0,000015.

Fontes: [CDP x402 facilitator](https://docs.cdp.coinbase.com/x402/seller/facilitator) ·
[Taxas da Base](https://docs.base.org/chain/fees) · [KMS](https://aws.amazon.com/kms/pricing/) ·
[API Gateway](https://aws.amazon.com/api-gateway/pricing/) · [Lambda](https://aws.amazon.com/lambda/pricing/) ·
[DynamoDB](https://aws.amazon.com/dynamodb/pricing/on-demand/) · [CloudWatch](https://aws.amazon.com/cloudwatch/pricing/) ·
[Bedrock](https://aws.amazon.com/bedrock/pricing/). Tabela completa de premissas em
[`econ/resultados/viabilidade.md`](econ/resultados/viabilidade.md) (CSV ao lado, abre no Excel).

## Sem nada rodando no seu computador

Seller, buyer, Cognito, ledger e carteira rodam na AWS; nada local precisa estar ligado para acionar a aplicação.

- **Cliente x402 qualquer** (sem login): `curl -s "${SELLER}catalogo"` e `curl -i -X POST "${SELLER}rede-economica/cotacoes"
  -H "content-type: application/json" -d '{"origem":"SAO","destino":"CWB","peso_kg":10,"volume_m3":0.05}'` → 402.
- **Buyer** com o token de um convidado: as chamadas `curl` do passo 5 do deploy, ou
  `uv run python -m buyer cenarios-aws --api "$API"` acima. Os dois só falam com a API na AWS.
- O **frontend** é HTML estático: `python -m http.server` só entrega os arquivos ao navegador; login, tarefas e
  compras acontecem no Cognito e na API da AWS.

## Deploy

Sempre **manual**, do terminal (`cd infra && npx cdk deploy --all`, passo a passo acima). Os workflows do GitHub só
fazem lint, testes e `cdk synth` com cdk-nag (sem empacotar as Lambdas: `-c pularEmpacotamento=true`).

## Ativando no GitHub (uma vez)

1. Abrir o primeiro PR para os checks rodarem, depois aplicar o ruleset: `bash scripts/apply-ruleset.sh` (precisa de `gh` com admin).
2. Settings → Code security: ligar **Dependabot alerts/security updates**, **Secret scanning** e **Push protection**.
3. Settings → General → Pull Requests: permitir só *squash merge*.
