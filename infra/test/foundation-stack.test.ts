import { Template } from 'aws-cdk-lib/assertions';
import { describe, it } from 'vitest';
import { buildStack } from './helpers.js';

describe('FoundationStack', () => {
  const template = Template.fromStack(buildStack().stack);

  it('keeps application logs for a bounded period', () => {
    template.hasResourceProperties('AWS::Logs::LogGroup', { RetentionInDays: 30 });
  });

  it('creates no IAM policy yet (permissions arrive with each service)', () => {
    template.resourceCountIs('AWS::IAM::Policy', 0);
  });
});
