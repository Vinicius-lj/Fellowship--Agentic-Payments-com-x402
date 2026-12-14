import { readFileSync } from 'node:fs';
import { App, Validations } from 'aws-cdk-lib';
import { AwsSolutionsChecks } from 'cdk-nag';
import { montarAplicacao, type Aplicacao } from '../lib/aplicacao.js';

export const PAY_TO = '0xE65524B41e1619Fe9d72c9d27F0d9d6810589CA8';

/** Mesmo contexto do `cdk.json` (feature flags e configuração), como no `cdk synth`. */
const CONTEXTO_CDK = (
  JSON.parse(readFileSync(new URL('../cdk.json', import.meta.url), 'utf8')) as {
    context: Record<string, unknown>;
  }
).context;

/**
 * As três stacks, sem empacotar as Lambdas (testes não rodam `uv`).
 * @param envAgnostic synthesize without account/region, as `cdk synth` does in CI.
 */
export function buildApp({
  envAgnostic = false,
  context = {},
}: { envAgnostic?: boolean; context?: Record<string, unknown> } = {}): {
  app: App;
} & Aplicacao {
  const app = new App({
    context: { ...CONTEXTO_CDK, pularEmpacotamento: 'true', ...context },
  });
  const stacks = montarAplicacao(
    app,
    envAgnostic ? undefined : { account: '123456789012', region: 'us-east-1' },
  );
  return { app, ...stacks };
}

/** Same rule pack `bin/app.ts` registers, so tests fail exactly when `cdk synth` would. */
export function withNag(app: App): App {
  Validations.of(app).addPlugins(new AwsSolutionsChecks(app));
  return app;
}
