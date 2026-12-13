# Fellowship · Agentic Payments com x402 · trilha Logística

Agente comprador (*buyer*) que decide se vale pagar por cotações de frete e histórico de pontualidade via
[x402](https://docs.x402.org) dentro de um teto de gasto por tarefa, e a API vendedora (*seller*) que cobra
por essas informações na Base Sepolia. Regras do projeto e instruções para agentes de código: [`CLAUDE.md`](CLAUDE.md).

> Status: **Fase 2** (API seller com x402 + cliente de desenvolvimento). Buyer com teto de gasto e infra AWS chegam nas
> próximas fases.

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
packages/logistica_core/    código compartilhado: rede x402 fixada e catálogo de ofertas (preços em USDC)
services/seller/            API seller: FastAPI + middleware x402, dados fictícios de frete
services/compra_dev/        CLI de desenvolvimento: mostra os 402 e faz uma compra real na Base Sepolia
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

## Deploy

Sempre **manual**, do terminal (`cd infra && npx cdk deploy`). Os workflows do GitHub só fazem lint, testes e build.

## Ativando no GitHub (uma vez)

1. Abrir o primeiro PR para os checks rodarem, depois aplicar o ruleset: `bash scripts/apply-ruleset.sh` (precisa de `gh` com admin).
2. Settings → Code security: ligar **Dependabot alerts/security updates**, **Secret scanning** e **Push protection**.
3. Settings → General → Pull Requests: permitir só *squash merge*.
