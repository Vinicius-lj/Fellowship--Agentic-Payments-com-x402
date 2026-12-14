# CLAUDE.md · Fellowship · Agentic Payments com x402 (trilha Logística)

Instruções para agentes de código (Claude Code e similares) e para pessoas. Leia antes de qualquer mudança.

## 1. Objetivo do projeto

Agente **buyer** que recebe um pedido de frete ("entregar até sexta 12h, aceito pagar até R$ 10 a mais por
melhor pontualidade"), decide **se vale comprar** informação via x402 dentro de um **teto de gasto por tarefa**
e responde com a transportadora escolhida, a justificativa e o **total gasto em USDC de teste**.
A mesma conta publica a **API seller** com três endpoints pagos. Dados de negócio são fictícios.
Pagamentos reais só na **Base Sepolia** (`eip155:84532`).

KPI de negócio: **custo médio do frete por envio que atende ao prazo solicitado**.

## 2. Domínio de Logística

### 2.1 Endpoints pagos (seller)

| Rota | Preço x402 | Fornecedor | Resposta |
|---|---:|---|---|
| `POST /rede-economica/cotacoes` | 0,01 USDC | Rede Econômica (concorrente A) | `[{transportadora, rota, preco_brl, prazo_dias}]` a partir de origem, destino, peso_kg, volume_m3 |
| `POST /rede-expressa/cotacoes` | 0,03 USDC | Rede Expressa (concorrente B) | `[{transportadora, rota, preco_brl, janela_coleta, entrega_prevista}]` |
| `GET /historico/pontualidade` | 0,02 USDC | Informação complementar | `{transportadora, rota, pct_no_prazo, periodo, amostra}` |

Rotas gratuitas: `GET /catalogo` (preço, cobertura e data de atualização de cada oferta) e `GET /health`.
Preços de frete em **R$**; preços de consulta em **USDC de teste**. Nunca misture as duas unidades.

### 2.2 Regras de decisão do buyer

1. Ler `/catalogo` (grátis) antes de qualquer compra. Se o catálogo já resolve (ex.: rota fora da cobertura
   da expressa, prazo folgado), responder **sem gastar**.
2. Prazo flexível → econômica primeiro (0,01). Horário‑limite → expressa (0,03).
3. Só comprar `/historico/pontualidade` quando **duas ou mais** ofertas cumprem o prazo e a diferença de preço
   está dentro da tolerância declarada pelo usuário.
4. Encerrar assim que houver uma única opção que cumpre o prazo.
5. Toda resposta informa: escolha, motivo, dado pago que mudou a decisão (se houver) e total gasto.

## 3. Arquitetura

```
frontend local (localhost, login Cognito)
   └─► API do buyer (API Gateway HTTP API + autorizador JWT Cognito) ─► Lambda buyer (Python, Strands Agents + Bedrock)
            │                                                         ├─ ferramenta `comprar_informacao` → WalletGuard → KMS Sign
            │                                                         └─ ledger de orçamento (DynamoDB)
            ▼
   API do seller (API Gateway HTTP API, SEM Cognito) ─► Lambda seller (Python, FastAPI + middleware x402)
            └─► facilitador x402 (https://x402.org/facilitator) ─► Base Sepolia
```

- **Aplicação em Python 3.12**: `services/seller/`, `services/buyer/`, `packages/` compartilhados. Gerência com **uv**.
- **Infra em CDK TypeScript** (`infra/`), herdada do workshop, com **cdk-nag v3** e os testes vitest. Motivo: todo o
  portão de infra do workshop (cdk-nag como plugin, testes de nag, regras Semgrep `cdk-iam`) é TypeScript.
- **x402**: SDK oficial Python `x402[fastapi,httpx,evm]` v2. Seller usa `x402ResourceServer` +
  `ExactEvmServerScheme` + `HTTPFacilitatorClient`; buyer usa `x402Client` + `ExactEvmScheme` com um
  **`KmsEvmSigner`** próprio. Rede sempre `eip155:84532`; ativo USDC Base Sepolia
  `0x036CbD53842c5426634e7929541eC2318f3dCF7e`.
- **Agente**: Strands Agents com modelo no Amazon Bedrock (mesma linha do workshop). O modelo nunca vê chaves,
  tetos editáveis nem assina nada: ele só pede compras por nome de oferta.

### 3.1 Fluxo x402 (como deve funcionar)

1. Buyer chama a rota sem pagamento → seller responde **HTTP 402** com `PaymentRequired` (scheme `exact`,
   network, asset, `payTo`, valor).
2. **WalletGuard** valida: network == `eip155:84532`; asset == USDC Sepolia; `payTo` está na allowlist;
   valor == preço do catálogo; valor ≤ saldo (teto − confirmados − reservas pendentes).
3. Reserva atômica no ledger (DynamoDB, escrita condicional). Só então assina via KMS.
4. Reenvia com o header de pagamento; seller verifica/liquida no facilitador e entrega o recurso.
5. Confirma o gasto (com hash da transação) ou libera a reserva em caso de falha. Tudo logado **sem segredos**.

## 4. Regras invioláveis de segurança

- **Teto de gasto**: definido só por backend (Opções avançadas autenticadas ou CLI). Padrão 0,05; 0 desativa compras.
  Nenhum texto de chat, prompt, argumento de ferramenta ou resposta do modelo pode alterar teto, destinatário,
  rede ou valor. A ferramenta do modelo não recebe parâmetro de valor.
- **Bloqueio antes da assinatura**: se a validação falhar, nada é assinado nem enviado. Registrar o bloqueio.
- **Chave privada**: só em **AWS KMS** (`ECC_SECG_P256K1`, `SIGN_VERIFY`). `kms:Sign` somente para a role de
  pagamento, na ARN da chave. Proibido: chave em `.env`, variável de ambiente em texto claro, arquivo, Git,
  prompt ou log. Nunca logar headers de pagamento completos.
- **Cognito**: `selfSignUpEnabled: false`, usuários só por convite (admin create user). Toda rota do buyer que
  cria tarefa, configura teto ou aciona compra exige token de acesso válido → sem token = **401** e nenhum efeito.
- **Seller** é público para clientes x402 (sem Cognito).
- **Deploy é manual** (`cdk deploy` no terminal). É proibido adicionar qualquer job de deploy, `workflow_dispatch`
  de deploy, credencial AWS ou OIDC de deploy nos workflows.
- Segredos de exemplo só em `.env.example` com valores fictícios.

## 5. Portões de qualidade (obrigatórios, herdados do workshop)

Local (pre-commit, instalar com `uvx pre-commit install`):
- pre-commit-hooks (inclui `detect-private-key`, arquivos > 500 KB), **gitleaks**, **conventional-pre-commit**, **zizmor**
- Python: **ruff** (lint + format), **mypy --strict** em `services/` e `packages/`
- infra: prettier, eslint, tsc

CI (`.github/workflows/pr.yml`), nomes de checks são contrato com o ruleset:
- `quality` (TS da infra) e `quality-python` (ruff, mypy, pytest com cobertura ≥ 80%)
- `infra`: `cdk synth` com **cdk-nag AwsSolutionsChecks**; finding sem `acknowledge` reprova
- `semgrep`: `p/default` + `p/python` + `.semgrep/`; bloqueia `ERROR`
- `secrets` (gitleaks), `workflows` (zizmor), `dependency-review` (high+), `pr-title`, CodeQL (python, js-ts, actions)

Exceções sempre no código, com motivo:
- cdk-nag: `Validations.of(c).acknowledge({ id: 'Regra[Finding]', reason })`, ID granular.
- Semgrep: `# nosemgrep: <rule-id>` + comentário.
- zizmor: `# zizmor: ignore[<audit>]` + justificativa.

Regras Semgrep do projeto (`.semgrep/`), cada uma com fixture de teste:
- `cdk-iam-wildcard-resource`, `cdk-iam-wildcard-action` (do workshop)
- `no-private-key-env`: proibir leitura de `PRIVATE_KEY`/`MNEMONIC` de `os.environ`
- `no-secret-logging`: proibir log de assinatura/payload de pagamento/token
- `budget-from-tool-args`: proibir que funções `@tool` recebam `teto`, `budget`, `amount`, `pay_to`

## 6. Convenções de trabalho

- Commits e títulos de PR em **Conventional Commits**; scopes: `seller`, `buyer`, `wallet`, `infra`, `agents`,
  `ci`, `deps`, `docs`, `econ`.
- Um PR pequeno por fase/etapa, nunca direto na `main`. Squash merge.
- Testes antes do merge: unidade para WalletGuard e ledger (casos de bloqueio obrigatórios), contrato 402 das
  três rotas, teste de 401 do buyer, testes de stack CDK + nag.
- Dependências: versões exatas, lockfiles commitados (`uv.lock`, `package-lock.json`), `npm ci --ignore-scripts`.
- Rodar antes de abrir PR: `uvx pre-commit run --all-files`, `uv run pytest`, `cd infra && npm run check`,
  `cd frontend && npm run check`.
- Nunca usar `--no-verify` nem desativar teste para passar a CI.

## 7. Comandos úteis

```bash
uv sync --all-extras              # deps Python
uvx pre-commit install            # hooks pre-commit e commit-msg
uv run pytest --cov               # testes Python
uv run python -m econ             # viabilidade (Base Mainnet simulada) + KPI; grava econ/resultados/
cd infra && npm ci && npm run check   # format, lint, tipos, testes, synth + cdk-nag
cd frontend && npm ci && npm run check   # site local: prettier, eslint, vitest (jsdom)
uvx semgrep scan --metrics=off --config p/default --config p/python --config .semgrep/
uvx --from semgrep sh scripts/test-semgrep-rules.sh   # testa as fixtures das regras (ver script)
cd infra && npx cdk deploy --all  # SOMENTE manual, do terminal
```
