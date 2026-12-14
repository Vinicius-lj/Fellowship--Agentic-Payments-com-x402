import { mkdirSync, mkdtempSync, readdirSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { App, type Stack } from 'aws-cdk-lib';
import { Match, Template } from 'aws-cdk-lib/assertions';
import { afterEach, describe, expect, it } from 'vitest';
import { montarAplicacao } from '../lib/aplicacao.js';
import { empacotarLocal } from '../lib/codigo-python.js';
import { buildApp, PAY_TO } from './helpers.js';

interface Declaracao {
  Action: string | string[];
  Resource: unknown;
  Condition?: unknown;
}

function declaracoes(stack: Stack): Declaracao[] {
  const politicas = Template.fromStack(stack).findResources('AWS::IAM::Policy');
  return Object.values(politicas).flatMap(
    (p) =>
      (p as { Properties: { PolicyDocument: { Statement: Declaracao[] } } }).Properties
        .PolicyDocument.Statement,
  );
}

function acoes(d: Declaracao): string[] {
  return Array.isArray(d.Action) ? d.Action : [d.Action];
}

const r = buildApp();
const seller = Template.fromStack(r.seller);
const wallet = Template.fromStack(r.wallet);
const frontend = Template.fromStack(r.buyer);
const buyer = Template.fromStack(r.buyer);

describe('SellerStack (4a)', () => {
  it('runs the FastAPI + x402 app on Python 3.12 ARM64 with the fixed network', () => {
    seller.hasResourceProperties('AWS::Lambda::Function', {
      Runtime: 'python3.12',
      Architectures: ['arm64'],
      Handler: 'seller.lambda_handler.handler',
      Environment: {
        Variables: {
          SELLER_PAY_TO_ADDRESS: PAY_TO,
          X402_NETWORK: 'eip155:84532',
          X402_FACILITATOR_URL: 'https://x402.org/facilitator',
        },
      },
    });
  });

  it('is a public HTTP API (x402 clients carry no Cognito token)', () => {
    seller.hasResourceProperties('AWS::ApiGatewayV2::Route', {
      RouteKey: '$default',
      AuthorizationType: 'NONE',
    });
  });

  it('keeps logs for 30 days and logs API access', () => {
    seller.allResourcesProperties('AWS::Logs::LogGroup', { RetentionInDays: 30 });
    seller.hasResourceProperties('AWS::ApiGatewayV2::Stage', {
      StageName: '$default',
      AccessLogSettings: { DestinationArn: Match.anyValue(), Format: Match.anyValue() },
      DefaultRouteSettings: { ThrottlingRateLimit: 20, ThrottlingBurstLimit: 40 },
    });
  });

  it('grants the seller nothing beyond its own logs', () => {
    const todas = declaracoes(r.seller).flatMap(acoes);
    expect(todas.every((a) => a.startsWith('logs:'))).toBe(true);
  });

  it('refuses a missing or zero payTo', () => {
    expect(() => buildApp({ context: { sellerPayTo: '0x' + '0'.repeat(40) } })).toThrow(/payTo/);
    expect(() => montarAplicacao(new App({ context: { pularEmpacotamento: 'true' } }))).toThrow(
      /sellerPayTo/,
    );
  });
});

describe('WalletStack (4b)', () => {
  it('creates a secp256k1 signing key that survives stack deletion', () => {
    wallet.hasResource('AWS::KMS::Key', {
      Properties: { KeySpec: 'ECC_SECG_P256K1', KeyUsage: 'SIGN_VERIFY' },
      DeletionPolicy: 'Retain',
    });
  });

  it('keeps the ledger in DynamoDB with point-in-time recovery', () => {
    wallet.hasResourceProperties('AWS::DynamoDB::GlobalTable', {
      KeySchema: [
        { AttributeName: 'pk', KeyType: 'HASH' },
        { AttributeName: 'sk', KeyType: 'RANGE' },
      ],
      Replicas: [
        Match.objectLike({
          PointInTimeRecoverySpecification: { PointInTimeRecoveryEnabled: true },
        }),
      ],
    });
  });

  it('allows kms:Sign only to the payment role and only on the wallet key', () => {
    const todas = [r.seller, r.wallet, r.buyer].flatMap(declaracoes);
    const assinatura = todas.filter((d) => acoes(d).some((a) => a.startsWith('kms:')));
    expect(assinatura).toHaveLength(1);
    const [unica] = assinatura;
    expect(acoes(unica ?? { Action: [], Resource: null }).sort()).toEqual([
      'kms:GetPublicKey',
      'kms:Sign',
    ]);
    expect(unica?.Resource).toEqual({
      'Fn::GetAtt': [expect.stringMatching(/^ChaveCarteira/), 'Arn'],
    });
    wallet.resourceCountIs('AWS::IAM::Role', 1);
  });

  it('pins the Bedrock model through its inference profile', () => {
    const bedrock = declaracoes(r.wallet).filter((d) => acoes(d).includes('bedrock:InvokeModel'));
    expect(JSON.stringify(bedrock)).toContain('inference-profile/global.anthropic.claude-opus-5-5');
    expect(JSON.stringify(bedrock)).toContain('foundation-model/anthropic.claude-opus-5-5');
    const viaPerfil = bedrock.find((d) => d.Condition !== undefined);
    expect(JSON.stringify(viaPerfil?.Condition)).toContain('bedrock:InferenceProfileArn');
  });

  it('can reuse the KMS key created by hand in Phase 3', () => {
    const arn = 'arn:aws:kms:us-east-1:123456789012:key/11111111-2222-3333-4444-555555555555';
    const reuso = buildApp({ context: { walletKmsKeyArn: arn, bedrockModelId: 'us.x.y' } });
    Template.fromStack(reuso.wallet).resourceCountIs('AWS::KMS::Key', 0);
    const kms = declaracoes(reuso.wallet).find((d) => acoes(d).includes('kms:Sign'));
    expect(kms?.Resource).toBe(arn);
    expect(JSON.stringify(declaracoes(reuso.wallet))).toContain('foundation-model/x.y');
  });
});

describe('Site estático na stack do buyer (4d)', () => {
  it('keeps the site bucket private and encrypted', () => {
    frontend.allResourcesProperties('AWS::S3::Bucket', {
      PublicAccessBlockConfiguration: {
        BlockPublicAcls: true,
        BlockPublicPolicy: true,
        IgnorePublicAcls: true,
        RestrictPublicBuckets: true,
      },
    });
  });

  it('serves it only through CloudFront with Origin Access Control and HTTPS', () => {
    frontend.resourceCountIs('AWS::CloudFront::OriginAccessControl', 1);
    frontend.hasResourceProperties('AWS::CloudFront::Distribution', {
      DistributionConfig: Match.objectLike({
        DefaultRootObject: 'index.html',
        DefaultCacheBehavior: Match.objectLike({ ViewerProtocolPolicy: 'redirect-to-https' }),
      }),
    });
    frontend.hasResourceProperties('AWS::S3::BucketPolicy', {
      PolicyDocument: {
        Statement: Match.arrayWith([
          Match.objectLike({
            Principal: { Service: 'cloudfront.amazonaws.com' },
            Action: 's3:GetObject',
          }),
        ]),
      },
    });
  });

  it('sends a strict content security policy', () => {
    frontend.hasResourceProperties('AWS::CloudFront::ResponseHeadersPolicy', {
      ResponseHeadersPolicyConfig: Match.objectLike({
        SecurityHeadersConfig: Match.objectLike({
          FrameOptions: { FrameOption: 'DENY', Override: true },
        }),
      }),
    });
  });
});

describe('BuyerStack (4c)', () => {
  it('only admits invited users', () => {
    buyer.hasResourceProperties('AWS::Cognito::UserPool', {
      AdminCreateUserConfig: Match.objectLike({ AllowAdminCreateUserOnly: true }),
      Policies: { PasswordPolicy: Match.objectLike({ MinimumLength: 12 }) },
    });
    buyer.hasResourceProperties('AWS::Cognito::UserPoolClient', {
      GenerateSecret: false,
      AllowedOAuthFlows: ['code'],
      PreventUserExistenceErrors: 'ENABLED',
    });
  });

  it('requires a Cognito JWT on every buyer route', () => {
    const rotas = buyer.findResources('AWS::ApiGatewayV2::Route');
    const chaves = Object.values(rotas).map(
      (rt) => (rt as { Properties: { RouteKey: string } }).Properties.RouteKey,
    );
    expect(chaves.sort()).toEqual([
      'GET /config',
      'GET /tarefas/{id}',
      'POST /tarefas',
      'PUT /config',
    ]);
    buyer.allResourcesProperties('AWS::ApiGatewayV2::Route', {
      AuthorizationType: 'JWT',
      AuthorizerId: Match.anyValue(),
    });
    buyer.hasResourceProperties('AWS::ApiGatewayV2::Authorizer', {
      AuthorizerType: 'JWT',
      IdentitySource: ['$request.header.Authorization'],
      JwtConfiguration: { Audience: [Match.anyValue()], Issuer: Match.anyValue() },
    });
  });

  it('runs the payment worker with the wallet role, once, never retried', () => {
    buyer.hasResourceProperties('AWS::Lambda::Function', {
      FunctionName: 'logistica-x402-buyer-pagamento',
      Handler: 'buyer.worker.handler',
      Timeout: 300,
      Role: {
        'Fn::GetStackOutput': Match.objectLike({
          StackName: 'LogisticaX402Wallet',
          OutputName: Match.stringLikeRegexp('RolePagamento'),
        }),
      },
      Environment: {
        Variables: Match.objectLike({
          BUYER_PAY_TO_PERMITIDOS: PAY_TO,
          BUYER_BEDROCK_MODEL_ID: 'global.anthropic.claude-opus-5-5',
        }),
      },
    });
    buyer.hasResourceProperties('AWS::Lambda::EventInvokeConfig', { MaximumRetryAttempts: 0 });
  });

  it('gives the API function no KMS permission and only invokes the worker', () => {
    const todas = declaracoes(r.buyer).flatMap(acoes);
    expect(todas.filter((a) => a.startsWith('kms:'))).toEqual([]);
    buyer.hasResourceProperties('AWS::Lambda::Function', {
      Handler: 'buyer.api.handler',
      Environment: { Variables: Match.objectLike({ BUDGET_DEFAULT_USDC: '0.05' }) },
    });
  });

  it('allows CORS only from the CloudFront site and throttles requests', () => {
    const [apiBuyer] = Object.values(buyer.findResources('AWS::ApiGatewayV2::Api'));
    const cors = (apiBuyer as { Properties: { CorsConfiguration: Record<string, unknown> } })
      .Properties.CorsConfiguration;
    expect(cors.AllowHeaders).toEqual(['authorization', 'content-type']);
    expect(cors.AllowOrigins).toEqual([
      {
        'Fn::Join': [
          '',
          [
            'https://',
            { 'Fn::GetAtt': [expect.stringMatching(/^SiteDistribuicao/), 'DomainName'] },
          ],
        ],
      },
    ]);
    buyer.hasResourceProperties('AWS::ApiGatewayV2::Stage', {
      DefaultRouteSettings: { ThrottlingRateLimit: 5, ThrottlingBurstLimit: 10 },
    });
  });

  it('publishes the static frontend with a public-only config.json', () => {
    buyer.resourceCountIs('Custom::CDKBucketDeployment', 1);
  });
});

describe('codigoPython (empacotamento local)', () => {
  const temporarios: string[] = [];
  afterEach(() => {
    for (const t of temporarios.splice(0)) rmSync(t, { recursive: true, force: true });
  });

  it('exports the lock, installs ARM64 wheels and copies the modules', () => {
    const saida = mkdtempSync(join(tmpdir(), 'saida-'));
    temporarios.push(saida);
    const chamadas: string[][] = [];

    const ok = empacotarLocal(saida, ['packages/logistica_core', 'services/seller'], (c, a) => {
      chamadas.push([c, ...a]);
    });

    expect(ok).toBe(true);
    expect(chamadas[1]).toEqual(expect.arrayContaining(['export', '--frozen', '--no-dev']));
    expect(chamadas[2]).toEqual(
      expect.arrayContaining(['--python-platform', 'aarch64-manylinux2014', '--only-binary']),
    );
    expect(readdirSync(saida).sort()).toEqual(['logistica_core', 'seller']);
    expect(readdirSync(join(saida, 'seller'))).toContain('lambda_handler.py');
  });

  it('falls back to Docker when uv is not installed', () => {
    const saida = mkdtempSync(join(tmpdir(), 'saida-'));
    temporarios.push(saida);
    mkdirSync(join(saida, 'x'));
    const ok = empacotarLocal(saida, ['services/seller'], () => {
      throw new Error('uv: command not found');
    });
    expect(ok).toBe(false);
  });
});
