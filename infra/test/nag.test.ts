import * as iam from 'aws-cdk-lib/aws-iam';
import { describe, expect, it } from 'vitest';
import { buildApp, withNag } from './helpers.js';

describe('cdk-nag AwsSolutions', () => {
  it.each([
    ['a concrete account/region', false],
    ['an environment-agnostic app', true],
  ])('synthesizes all stacks with no unacknowledged findings for %s', (_label, envAgnostic) => {
    const { app } = buildApp({ envAgnostic });
    expect(() => withNag(app).synth()).not.toThrow();
  });

  it('also passes when reusing the Phase 3 KMS key', () => {
    const { app } = buildApp({
      context: {
        walletKmsKeyArn:
          'arn:aws:kms:us-east-1:123456789012:key/11111111-2222-3333-4444-555555555555',
      },
    });
    expect(() => withNag(app).synth()).not.toThrow();
  });

  it.each([
    ['a concrete account/region', false],
    ['an environment-agnostic app', true],
  ])('also passes with the CDP facilitator for %s', (_label, envAgnostic) => {
    const { app } = buildApp({ envAgnostic, context: { facilitador: 'cdp' } });
    expect(() => withNag(app).synth()).not.toThrow();
  });

  // Proves the gate is actually armed: a new wildcard without a reason breaks the synth.
  it('blocks a wildcard permission that has no acknowledgment', () => {
    const { app, wallet } = buildApp();
    const role = new iam.Role(wallet, 'ProbeRole', {
      assumedBy: new iam.ServicePrincipal('lambda.amazonaws.com'),
    });
    role.addToPolicy(new iam.PolicyStatement({ actions: ['s3:GetObject'], resources: ['*'] }));
    expect(() => withNag(app).synth()).toThrow(/AwsSolutions-IAM5/);
  });
});
