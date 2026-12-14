import { CfnOutput, Duration, Stack, Validations, type StackProps } from 'aws-cdk-lib';
import * as apigwv2 from 'aws-cdk-lib/aws-apigatewayv2';
import { HttpLambdaIntegration } from 'aws-cdk-lib/aws-apigatewayv2-integrations';
import * as iam from 'aws-cdk-lib/aws-iam';
import * as lambda from 'aws-cdk-lib/aws-lambda';
import type { Construct } from 'constructs';
import { ARQUITETURA, RUNTIME_PYTHON, codigoPython } from './codigo-python.js';
import { REDE_X402, estagioPadrao, grupoDeLogs } from './comum.js';

export interface SellerStackProps extends StackProps {
  /** Endereço público que recebe os pagamentos x402 (`payTo`). Não é segredo. */
  readonly payTo: string;
  /** Facilitador x402 de testnet. */
  readonly facilitadorUrl?: string;
}

/**
 * 4a. API seller: o mesmo FastAPI + middleware x402 das fases anteriores, numa Lambda Python
 * atrás de um HTTP API PÚBLICO (clientes x402 não usam Cognito). O seller não assina nada,
 * então a função não tem nenhuma permissão além de escrever os próprios logs.
 */
export class SellerStack extends Stack {
  public readonly url: string;
  public readonly funcao: lambda.Function;

  constructor(scope: Construct, id: string, props: SellerStackProps) {
    super(scope, id, props);
    if (!/^0x[0-9a-fA-F]{40}$/.test(props.payTo) || /^0x0{40}$/.test(props.payTo)) {
      throw new Error(
        'payTo do seller precisa ser um endereço EVM não nulo (contexto sellerPayTo)',
      );
    }

    // Role própria, só com escrita no próprio log group (sem política gerenciada da AWS).
    const logsSeller = grupoDeLogs(this, 'LogsSeller');
    const role = new iam.Role(this, 'RoleSeller', {
      assumedBy: new iam.ServicePrincipal('lambda.amazonaws.com'),
      description: 'Seller x402: só escreve logs. Não assina nem guarda chave.',
    });
    logsSeller.grantWrite(role);

    this.funcao = new lambda.Function(this, 'Seller', {
      role,
      runtime: RUNTIME_PYTHON,
      architecture: ARQUITETURA,
      code: codigoPython(this, ['packages/logistica_core', 'services/seller']),
      handler: 'seller.lambda_handler.handler',
      memorySize: 512,
      // O middleware espera o facilitador verificar e liquidar na Base Sepolia.
      timeout: Duration.seconds(29),
      logGroup: logsSeller,
      environment: {
        SELLER_PAY_TO_ADDRESS: props.payTo,
        X402_FACILITATOR_URL: props.facilitadorUrl ?? 'https://x402.org/facilitator',
        X402_NETWORK: REDE_X402,
      },
    });

    const api = new apigwv2.HttpApi(this, 'ApiSeller', {
      apiName: 'logistica-x402-seller',
      description: 'Seller de Logística (x402, Base Sepolia). Público para clientes x402.',
      createDefaultStage: false,
      defaultIntegration: new HttpLambdaIntegration('Integracao', this.funcao),
    });
    const estagio = estagioPadrao(this, api, { taxa: 20, rajada: 40 });
    Validations.of(api).acknowledge({
      id: 'AwsSolutions-APIG4',
      reason:
        'Seller é público para clientes x402 por definição (CLAUDE.md §4): a "autorização" das ' +
        'rotas pagas é o pagamento verificado pelo middleware x402 (HTTP 402 sem ele).',
    });
    Validations.of(this.funcao).acknowledge({
      id: 'AwsSolutions-L1',
      reason: 'Python 3.12 fixado pelo projeto (pyproject requires-python e uv.lock).',
    });

    this.url = estagio.url;
    new CfnOutput(this, 'SellerUrl', { value: estagio.url, description: 'URL pública do seller' });
  }
}
