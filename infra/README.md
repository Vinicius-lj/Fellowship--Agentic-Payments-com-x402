# infra

App CDK (TypeScript) da aplicação de Logística com x402. O código da aplicação é Python (raiz do repo).

```bash
npm ci
npm run check      # format, lint, tipos, testes (com cobertura) e synth com cdk-nag
npx cdk diff
npx cdk deploy     # SOMENTE manual, do terminal. Nunca por CI/CD.
```

`cdk synth` roda o [cdk-nag](https://github.com/cdklabs/cdk-nag) `AwsSolutionsChecks` como plugin de validação:
qualquer finding sem `Validations.of(...).acknowledge({ id, reason })` reprova o synth.
