import { RemovalPolicy } from 'aws-cdk-lib';
import * as apigw from 'aws-cdk-lib/aws-apigateway';
import * as apigwv2 from 'aws-cdk-lib/aws-apigatewayv2';
import * as logs from 'aws-cdk-lib/aws-logs';
import type { Construct } from 'constructs';

/** Logs da aplicação e das APIs ficam 1 mês: suficiente para a evidência, barato. */
export const RETENCAO_LOGS = logs.RetentionDays.ONE_MONTH;

/** Rede x402 do projeto: nunca muda por configuração de deploy. */
export const REDE_X402 = 'eip155:84532';

export function grupoDeLogs(scope: Construct, id: string, logGroupName?: string): logs.LogGroup {
  return new logs.LogGroup(scope, id, {
    ...(logGroupName && { logGroupName }),
    retention: RETENCAO_LOGS,
    removalPolicy: RemovalPolicy.DESTROY,
  });
}

/**
 * Estágio `$default` de um HTTP API com log de acesso (sem headers: o formato só usa
 * variáveis de contexto, então nem `Authorization` nem `PAYMENT-SIGNATURE` vão para o log)
 * e com limite de requisições.
 */
export function estagioPadrao(
  scope: Construct,
  api: apigwv2.HttpApi,
  limites: { taxa: number; rajada: number },
): apigwv2.HttpStage {
  const destino = grupoDeLogs(scope, 'AcessoApi');
  return new apigwv2.HttpStage(scope, 'Estagio', {
    httpApi: api,
    stageName: '$default',
    autoDeploy: true,
    throttle: { rateLimit: limites.taxa, burstLimit: limites.rajada },
    accessLogSettings: {
      destination: new apigwv2.LogGroupLogDestination(destino),
      format: apigw.AccessLogFormat.custom(
        JSON.stringify({
          requestId: '$context.requestId',
          ip: '$context.identity.sourceIp',
          requestTime: '$context.requestTime',
          routeKey: '$context.routeKey',
          status: '$context.status',
          latency: '$context.responseLatency',
          integrationError: '$context.integrationErrorMessage',
          authorizerError: '$context.authorizer.error',
          sub: '$context.authorizer.claims.sub',
        }),
      ),
    },
  });
}
