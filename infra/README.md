# infra

App CDK (TypeScript) da aplicação de Logística com x402. O código da aplicação é Python (raiz do repo) e o
frontend é estático (`../frontend`). Passo a passo de deploy e dos testes 401/200: README da raiz.

| Arquivo                | Conteúdo                                                                                |
| ---------------------- | --------------------------------------------------------------------------------------- |
| `lib/aplicacao.ts`     | monta as três stacks a partir do contexto do CDK                                        |
| `lib/seller-stack.ts`  | `LogisticaX402Seller`: Lambda + HTTP API público                                        |
| `lib/wallet-stack.ts`  | `LogisticaX402Wallet`: chave KMS secp256k1, ledger DynamoDB, role de pagamento          |
| `lib/buyer-stack.ts`   | `LogisticaX402Buyer`: Cognito, HTTP API com JWT, Lambdas API/worker, publicação do site |
| `lib/site-estatico.ts` | bucket S3 privado + CloudFront com OAC e cabeçalhos de segurança                        |
| `lib/codigo-python.ts` | empacota as Lambdas com `uv` (wheels Linux ARM64 do `uv.lock`), fallback Docker         |

Contexto (`cdk.json` ou `-c chave=valor`): `sellerPayTo` (obrigatório), `bedrockModelId`, `tetoPadraoUsdc`,
`walletKmsKeyArn` (reusar a chave da Fase 3) e `pularEmpacotamento=true` (só synth, usado pela CI).

```bash
npm ci --ignore-scripts
npm run check              # format, lint, tipos, testes (com cobertura) e synth com cdk-nag
npx cdk diff
npx cdk deploy --all       # SOMENTE manual, do terminal. Nunca por CI/CD.
```

`cdk synth` roda o [cdk-nag](https://github.com/cdklabs/cdk-nag) `AwsSolutionsChecks` como plugin de validação:
qualquer finding sem `Validations.of(...).acknowledge({ id, reason })` reprova o synth.
