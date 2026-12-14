import {
  CfnOutput,
  Duration,
  RemovalPolicy,
  Stack,
  Validations,
  type StackProps,
} from 'aws-cdk-lib';
import * as apigwv2 from 'aws-cdk-lib/aws-apigatewayv2';
import { HttpUserPoolAuthorizer } from 'aws-cdk-lib/aws-apigatewayv2-authorizers';
import { HttpLambdaIntegration } from 'aws-cdk-lib/aws-apigatewayv2-integrations';
import * as cognito from 'aws-cdk-lib/aws-cognito';
import type * as dynamodb from 'aws-cdk-lib/aws-dynamodb';
import * as iam from 'aws-cdk-lib/aws-iam';
import type * as kms from 'aws-cdk-lib/aws-kms';
import * as lambda from 'aws-cdk-lib/aws-lambda';
import * as logs from 'aws-cdk-lib/aws-logs';
import type { Construct } from 'constructs';
import { ARQUITETURA, RUNTIME_PYTHON, codigoPython } from './codigo-python.js';
import { estagioPadrao, grupoDeLogs } from './comum.js';
import { estiloDoLogin } from './login-editorial.js';
import { NOME_FUNCAO_PAGAMENTO } from './wallet-stack.js';

export interface BuyerStackProps extends StackProps {
  readonly sellerUrl: string;
  /** Allowlist de destinatários x402 do backend (nunca vem do /catalogo nem do modelo). */
  readonly payToPermitidos: string[];
  readonly modeloBedrock: string;
  readonly tetoPadraoUsdc: string;
  readonly chave: kms.IKey;
  readonly tabela: dynamodb.TableV2;
  readonly rolePagamento: iam.IRole;
  /**
   * Origem do frontend, que roda LOCALMENTE (ex.: `http://localhost:5173`). Vira o callback do
   * Cognito e a única origem aceita pelo CORS da API. O Cognito só aceita http para localhost.
   */
  readonly frontendUrl: string;
  /** Prefixo do domínio do Cognito (único na região). */
  readonly prefixoDominio: string;
}

const ROTAS: [apigwv2.HttpMethod, string][] = [
  [apigwv2.HttpMethod.GET, '/config'],
  [apigwv2.HttpMethod.PUT, '/config'],
  [apigwv2.HttpMethod.POST, '/tarefas'],
  [apigwv2.HttpMethod.GET, '/tarefas/{id}'],
];

/**
 * 4c + 4d. Buyer na nuvem: Cognito só por convite, HTTP API com autorizador JWT em TODAS as
 * rotas, Lambda da API (cria tarefa e grava o teto no ledger) e Lambda worker de pagamento
 * (Strands + Bedrock, assina via KMS com a role de pagamento). O frontend (4d) roda localmente
 * e usa esta API e o login do Cognito; a saída `FrontendConfig` vira o `frontend/config.json`.
 */
export class BuyerStack extends Stack {
  public readonly apiUrl: string;
  public readonly userPool: cognito.UserPool;
  public readonly cliente: cognito.UserPoolClient;

  constructor(scope: Construct, id: string, props: BuyerStackProps) {
    super(scope, id, props);
    const callback = `${props.frontendUrl.replace(/\/$/, '')}/`;
    const origem = callback.slice(0, -1);

    // --- Cognito: sem cadastro público; usuários só por convite (admin-create-user) ---------
    this.userPool = new cognito.UserPool(this, 'Usuarios', {
      selfSignUpEnabled: false,
      signInAliases: { email: true },
      autoVerify: { email: true },
      passwordPolicy: {
        minLength: 12,
        requireLowercase: true,
        requireUppercase: true,
        requireDigits: true,
        requireSymbols: true,
        tempPasswordValidity: Duration.days(3),
      },
      mfa: cognito.Mfa.OPTIONAL,
      mfaSecondFactor: { otp: true, sms: false },
      accountRecovery: cognito.AccountRecovery.EMAIL_ONLY,
      userInvitation: {
        emailSubject: 'Convite: buyer de Logística x402',
        emailBody:
          'Você foi convidado para o buyer de Logística x402. Usuário: {username} · senha ' +
          `temporária: {####}. Acesse ${callback} e troque a senha no primeiro login.`,
      },
      removalPolicy: RemovalPolicy.DESTROY,
    });
    Validations.of(this.userPool).acknowledge({
      id: 'AwsSolutions-COG2',
      reason:
        'MFA TOTP disponível (opcional) para usuários convidados; obrigatório inviabilizaria o ' +
        'teste automatizado 401/200 da Fase 4 via admin-initiate-auth.',
    });
    Validations.of(this.userPool).acknowledge({
      id: 'AwsSolutions-COG8',
      reason: 'Plano Plus do Cognito é pago; demonstração com usuários só por convite.',
    });
    Validations.of(this.userPool).acknowledge({
      id: 'AwsSolutions-COG3',
      reason:
        'Proteção contra ameaças (advanced security) exige o plano Plus pago; o pool não tem ' +
        'cadastro público e só aceita usuários convidados pelo admin.',
    });

    const dominio = this.userPool.addDomain('Dominio', {
      cognitoDomain: { domainPrefix: props.prefixoDominio },
      // Login gerenciado (versão nova): aceita o estilo editorial do site (login-editorial.ts).
      managedLoginVersion: cognito.ManagedLoginVersion.NEWER_MANAGED_LOGIN,
    });

    this.cliente = this.userPool.addClient('Frontend', {
      generateSecret: false,
      preventUserExistenceErrors: true,
      // SRP para o app; ADMIN_USER_PASSWORD só com credencial IAM de admin (teste 200 do README).
      authFlows: { userSrp: true, adminUserPassword: true },
      accessTokenValidity: Duration.hours(1),
      idTokenValidity: Duration.hours(1),
      refreshTokenValidity: Duration.days(1),
      oAuth: {
        flows: { authorizationCodeGrant: true },
        scopes: [cognito.OAuthScope.OPENID, cognito.OAuthScope.EMAIL],
        callbackUrls: [callback],
        logoutUrls: [callback],
      },
      supportedIdentityProviders: [cognito.UserPoolClientIdentityProvider.COGNITO],
    });
    estiloDoLogin(this, this.userPool, this.cliente);

    // --- Worker de pagamento (role da wallet stack, imutável aqui) ------------------------
    const rolePagamento = iam.Role.fromRoleArn(this, 'RolePagamento', props.rolePagamento.roleArn, {
      mutable: false,
    });
    const worker = new lambda.Function(this, 'Pagamento', {
      functionName: NOME_FUNCAO_PAGAMENTO,
      runtime: RUNTIME_PYTHON,
      architecture: ARQUITETURA,
      code: codigoPython(this, ['packages/logistica_core', 'services/buyer']),
      handler: 'buyer.worker.handler',
      role: rolePagamento,
      memorySize: 1024,
      timeout: Duration.minutes(5),
      retryAttempts: 0,
      logGroup: logs.LogGroup.fromLogGroupName(
        this,
        'LogsPagamento',
        `/aws/lambda/${NOME_FUNCAO_PAGAMENTO}`,
      ),
      environment: {
        SELLER_URL: props.sellerUrl,
        BUYER_KMS_KEY_ARN: props.chave.keyArn,
        BUYER_LEDGER_TABLE: props.tabela.tableName,
        BUYER_PAY_TO_PERMITIDOS: props.payToPermitidos.join(','),
        BUYER_BEDROCK_MODEL_ID: props.modeloBedrock,
      },
    });

    // --- API do buyer (sem kms:Sign) -----------------------------------------------------
    const logsApi = grupoDeLogs(this, 'LogsApiBuyer');
    const roleApi = new iam.Role(this, 'RoleApi', {
      assumedBy: new iam.ServicePrincipal('lambda.amazonaws.com'),
      description: 'API do buyer: cria tarefas e lê o ledger. Não assina nada.',
    });
    logsApi.grantWrite(roleApi);
    props.tabela.grantReadWriteData(roleApi);
    const funcaoApi = new lambda.Function(this, 'ApiBuyer', {
      runtime: RUNTIME_PYTHON,
      architecture: ARQUITETURA,
      code: codigoPython(this, ['packages/logistica_core', 'services/buyer']),
      handler: 'buyer.api.handler',
      role: roleApi,
      memorySize: 512,
      timeout: Duration.seconds(15),
      logGroup: logsApi,
      environment: {
        BUYER_LEDGER_TABLE: props.tabela.tableName,
        BUYER_WORKER_FUNCTION: worker.functionName,
        BUDGET_DEFAULT_USDC: props.tetoPadraoUsdc,
      },
    });
    // Só invoca a versão publicada como $LATEST do worker (sem `:*` de versões/aliases).
    roleApi.addToPolicy(
      new iam.PolicyStatement({
        sid: 'DispararWorker',
        actions: ['lambda:InvokeFunction'],
        resources: [worker.functionArn],
      }),
    );

    const autorizador = new HttpUserPoolAuthorizer('Cognito', this.userPool, {
      userPoolClients: [this.cliente],
    });
    const api = new apigwv2.HttpApi(this, 'Api', {
      apiName: 'logistica-x402-buyer',
      description: 'API do buyer: toda rota exige token de acesso do Cognito.',
      createDefaultStage: false,
      defaultAuthorizer: autorizador,
      corsPreflight: {
        allowOrigins: [origem],
        allowMethods: [
          apigwv2.CorsHttpMethod.GET,
          apigwv2.CorsHttpMethod.PUT,
          apigwv2.CorsHttpMethod.POST,
        ],
        allowHeaders: ['authorization', 'content-type'],
        maxAge: Duration.hours(1),
      },
    });
    const integracao = new HttpLambdaIntegration('Integracao', funcaoApi);
    for (const [metodo, caminho] of ROTAS) {
      api.addRoutes({ path: caminho, methods: [metodo], integration: integracao });
    }
    const estagio = estagioPadrao(this, api, { taxa: 5, rajada: 10 });
    this.apiUrl = estagio.url;

    for (const f of [worker, funcaoApi]) {
      Validations.of(f).acknowledge({
        id: 'AwsSolutions-L1',
        reason: 'Python 3.12 fixado pelo projeto (pyproject requires-python e uv.lock).',
      });
    }

    new CfnOutput(this, 'FrontendUrl', { value: callback, description: 'Frontend local' });
    // Só dados públicos: grave em frontend/config.json (README, "Frontend local").
    new CfnOutput(this, 'FrontendConfig', {
      value: Stack.of(this).toJsonString({
        apiUrl: estagio.url,
        cognitoDominio: dominio.baseUrl(),
        clientId: this.cliente.userPoolClientId,
        redirectUri: callback,
      }),
      description: 'Conteúdo do frontend/config.json',
    });
    new CfnOutput(this, 'ApiUrl', { value: estagio.url });
    new CfnOutput(this, 'UserPoolId', { value: this.userPool.userPoolId });
    new CfnOutput(this, 'ClientId', { value: this.cliente.userPoolClientId });
    new CfnOutput(this, 'LoginUrl', { value: dominio.baseUrl() });
  }
}
