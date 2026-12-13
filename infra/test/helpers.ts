import { App, Validations } from 'aws-cdk-lib';
import { AwsSolutionsChecks } from 'cdk-nag';
import { FoundationStack } from '../lib/foundation-stack.js';

/** @param envAgnostic synthesize without account/region, as `cdk synth` does in CI. */
export function buildStack({ envAgnostic = false } = {}): { app: App; stack: FoundationStack } {
  const app = new App();
  const stack = new FoundationStack(app, 'TestStack', {
    ...(!envAgnostic && { env: { account: '123456789012', region: 'us-east-1' } }),
  });
  return { app, stack };
}

/** Same rule pack `bin/app.ts` registers, so tests fail exactly when `cdk synth` would. */
export function withNag(app: App): App {
  Validations.of(app).addPlugins(new AwsSolutionsChecks(app));
  return app;
}
