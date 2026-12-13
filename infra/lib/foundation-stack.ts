import { RemovalPolicy, Stack, type StackProps } from 'aws-cdk-lib';
import * as logs from 'aws-cdk-lib/aws-logs';
import type { Construct } from 'constructs';

/**
 * Fundação da aplicação de Logística com x402.
 *
 * Por enquanto só guarda o log group compartilhado, para que os portões de qualidade
 * (lint, tipos, testes, cdk-nag) tenham infraestrutura real para vigiar. Seller, buyer,
 * carteira KMS e Cognito entram nas próximas fases, cada um em seu PR.
 *
 * Deploy é SEMPRE manual (`npx cdk deploy`), nunca por CI/CD.
 */
export class FoundationStack extends Stack {
  public readonly logGroup: logs.LogGroup;

  constructor(scope: Construct, id: string, props?: StackProps) {
    super(scope, id, props);

    this.logGroup = new logs.LogGroup(this, 'AppLogGroup', {
      retention: logs.RetentionDays.ONE_MONTH,
      removalPolicy: RemovalPolicy.DESTROY,
    });
  }
}
