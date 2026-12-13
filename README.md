# Fellowship · Agentic Payments com x402 · trilha Logística

Agente comprador (*buyer*) que decide se vale pagar por cotações de frete e histórico de pontualidade via
[x402](https://docs.x402.org) dentro de um teto de gasto por tarefa, e a API vendedora (*seller*) que cobra
por essas informações na Base Sepolia. Regras do projeto e instruções para agentes de código: [`CLAUDE.md`](CLAUDE.md).

> Status: **Fase 1** (portões de qualidade). Seller, buyer e infra de aplicação chegam nas próximas fases.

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
packages/                   código Python compartilhado
services/seller/            API seller (Fase 2)
services/buyer/             agente buyer (Fase 3)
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

## Deploy

Sempre **manual**, do terminal (`cd infra && npx cdk deploy`). Os workflows do GitHub só fazem lint, testes e build.

## Ativando no GitHub (uma vez)

1. Abrir o primeiro PR para os checks rodarem, depois aplicar o ruleset: `bash scripts/apply-ruleset.sh` (precisa de `gh` com admin).
2. Settings → Code security: ligar **Dependabot alerts/security updates**, **Secret scanning** e **Push protection**.
3. Settings → General → Pull Requests: permitir só *squash merge*.
