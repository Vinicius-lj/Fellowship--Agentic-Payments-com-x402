import { existsSync, mkdirSync, mkdtempSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { join } from 'node:path';
import { App, type Stack } from 'aws-cdk-lib';
import { Match, Template } from 'aws-cdk-lib/assertions';
import { afterEach, beforeAll, describe, expect, it } from 'vitest';
import { montarAplicacao } from '../lib/aplicacao.js';
import { empacotarZip, hashDoPacote } from '../lib/codigo-python.js';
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

  it('uses the public facilitator and no secret by default', () => {
    seller.hasResourceProperties('AWS::Lambda::Function', {
      Environment: {
        Variables: Match.objectLike({ X402_FACILITATOR_URL: 'https://x402.org/facilitator' }),
      },
    });
    const env = Object.values(seller.findResources('AWS::Lambda::Function'))
      .map((f) => JSON.stringify(f))
      .join();
    expect(env).not.toContain('X402_CDP_SECRET_ID');
  });

  it('with facilitador=cdp reads only the named secret and points at the CDP facilitator', () => {
    const cdp = buildApp({ context: { facilitador: 'cdp' } });
    const t = Template.fromStack(cdp.seller);
    t.hasResourceProperties('AWS::Lambda::Function', {
      Environment: {
        Variables: Match.objectLike({
          X402_FACILITATOR_URL: 'https://api.cdp.coinbase.com/platform/v2/x402',
          X402_CDP_SECRET_ID: 'logistica-x402/cdp-facilitador',
        }),
      },
    });
    const ds = declaracoes(cdp.seller);
    const segredo = ds.filter((d) => acoes(d).some((a) => a.startsWith('secretsmanager:')));
    const [leitura] = segredo;
    expect(segredo).toHaveLength(1);
    if (!leitura) throw new Error('sem declaração de leitura do segredo');
    expect(acoes(leitura).sort()).toEqual([
      'secretsmanager:DescribeSecret',
      'secretsmanager:GetSecretValue',
    ]);
    expect(JSON.stringify(leitura.Resource)).toContain(
      ':secret:logistica-x402/cdp-facilitador-??????',
    );
    expect(ds.flatMap(acoes).every((a) => /^(logs|secretsmanager):/.test(a))).toBe(true);
    // A API key não passa pelo template, só o nome do segredo.
    expect(JSON.stringify(t.toJSON())).not.toMatch(/api_key_secret|SecretString/);
  });

  it('refuses an unknown facilitator', () => {
    expect(() => buildApp({ context: { facilitador: 'outro' } })).toThrow(/facilitador=outro/);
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
    expect(JSON.stringify(bedrock)).toContain(
      'inference-profile/global.anthropic.claude-haiku-4-5-20251001-v1:0',
    );
    expect(JSON.stringify(bedrock)).toContain(
      'foundation-model/anthropic.claude-haiku-4-5-20251001-v1:0',
    );
    const viaPerfil = bedrock.find((d) => d.Condition !== undefined);
    expect(JSON.stringify(viaPerfil?.Condition)).toContain('bedrock:InferenceProfileArn');
  });

  it('lets only Bedrock activate the model in AWS Marketplace on behalf of the payment role', () => {
    const marketplace = declaracoes(r.wallet).filter((d) =>
      acoes(d).some((a) => a.startsWith('aws-marketplace:')),
    );
    expect(marketplace).toHaveLength(1);
    const [unica] = marketplace;
    expect(acoes(unica ?? { Action: [], Resource: null }).sort()).toEqual([
      'aws-marketplace:Subscribe',
      'aws-marketplace:ViewSubscriptions',
    ]);
    expect(unica?.Condition).toEqual({
      StringEquals: { 'aws:CalledViaLast': 'bedrock.amazonaws.com' },
    });
    const outras = [r.seller, r.buyer].flatMap(declaracoes);
    expect(JSON.stringify(outras)).not.toContain('aws-marketplace:');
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

describe('Frontend local (4d)', () => {
  it('deploys no S3 site, no CloudFront and no BucketDeployment', () => {
    for (const tipo of [
      'AWS::S3::Bucket',
      'AWS::CloudFront::Distribution',
      'Custom::CDKBucketDeployment',
    ]) {
      buyer.resourceCountIs(tipo, 0);
    }
  });

  it('points the Cognito login back to the local frontend', () => {
    buyer.hasResourceProperties('AWS::Cognito::UserPoolClient', {
      CallbackURLs: ['http://localhost:5173/'],
      LogoutURLs: ['http://localhost:5173/'],
    });
  });

  it('exposes only public values for frontend/config.json', () => {
    const saida = JSON.stringify(buyer.findOutputs('FrontendConfig'));
    for (const campo of ['apiUrl', 'cognitoDominio', 'clientId', 'redirectUri']) {
      expect(saida).toContain(campo);
    }
    expect(saida).not.toMatch(/secret|senha|kms/i);
  });

  it('styles the managed login like the site, for the frontend client only', () => {
    buyer.hasResourceProperties('AWS::Cognito::UserPoolDomain', {
      ManagedLoginVersion: 2,
    });
    buyer.resourceCountIs('AWS::Cognito::ManagedLoginBranding', 1);
    const [estilo] = Object.values(buyer.findResources('AWS::Cognito::ManagedLoginBranding'));
    const props = (estilo as { Properties: Record<string, unknown> }).Properties;
    expect(props.UseCognitoProvidedValues).toBe(false);
    expect(JSON.stringify(props.ClientId)).toMatch(/"Ref":"UsuariosFrontend/);
    const texto = JSON.stringify(props.Settings);
    expect(texto).toContain('f6f1e7ff'); // papel
    expect(texto).toContain('b5532aff'); // terracota
    const imagens = props.Assets as { Category: string; ColorMode: string; Bytes: string }[];
    expect(imagens.map((i) => `${i.Category}/${i.ColorMode}`).sort()).toEqual([
      'FAVICON_SVG/DYNAMIC',
      'FORM_LOGO/DARK',
      'FORM_LOGO/LIGHT',
      'PAGE_BACKGROUND/DARK',
      'PAGE_BACKGROUND/LIGHT',
    ]);
    for (const i of imagens) {
      expect(Buffer.from(i.Bytes, 'base64').toString('utf8')).toMatch(/^<svg /);
    }
  });

  // Regras do Cognito para as imagens do login gerenciado: a validação só acontece no deploy.
  it('keeps the login images within the Cognito asset rules', () => {
    const [estilo] = Object.values(buyer.findResources('AWS::Cognito::ManagedLoginBranding'));
    const props = (estilo as { Properties: Record<string, unknown> }).Properties;
    const imagens = props.Assets as { Category: string; Bytes: string }[];
    // Pedido de criação/atualização do estilo: no máximo 2 MB.
    expect(JSON.stringify(props).length).toBeLessThan(2 * 1024 * 1024);
    const elementos = new Set(['svg', 'g', 'path', 'rect', 'circle', 'text', 'tspan', 'title']);
    const atributos = new Set(
      (
        'xmlns width height viewBox preserveAspectRatio x y dx cx cy r rx d fill stroke ' +
        'stroke-width stroke-opacity stroke-dasharray stroke-linecap stroke-linejoin transform ' +
        'font-family font-size font-weight'
      ).split(' '),
    );
    for (const i of imagens) {
      const svg = Buffer.from(i.Bytes, 'base64').toString('utf8');
      expect(svg).not.toContain('<!--');
      for (const [, tag] of svg.matchAll(/<([a-zA-Z]+)/g)) expect(elementos).toContain(tag);
      for (const [, nome] of svg.matchAll(/\s([a-zA-Z-]+)=/g)) expect(atributos).toContain(nome);
      const [, largura, altura] = /width="([\d.]+)" height="([\d.]+)"/.exec(svg) ?? [];
      const viewBox = /viewBox="0 0 ([\d.]+) ([\d.]+)"/.exec(svg);
      expect(viewBox?.slice(1)).toEqual([largura, altura]);
      const proporcao = Number(largura) / Number(altura);
      if (i.Category === 'FORM_LOGO') {
        // "Assets of SubType LOGO must have a width:height ratio between 1:1 and 4:1".
        expect(proporcao).toBeGreaterThanOrEqual(1);
        expect(proporcao).toBeLessThanOrEqual(4);
      }
      if (i.Category.startsWith('FAVICON')) expect(proporcao).toBe(1);
    }
  });

  it('accepts another local port through context', () => {
    const outra = Template.fromStack(
      buildApp({ context: { frontendUrl: 'http://localhost:8080/' } }).buyer,
    );
    outra.hasResourceProperties('AWS::Cognito::UserPoolClient', {
      CallbackURLs: ['http://localhost:8080/'],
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
          BUYER_BEDROCK_MODEL_ID: 'global.anthropic.claude-haiku-4-5-20251001-v1:0',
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

  it('allows CORS only from the local frontend and throttles requests', () => {
    buyer.hasResourceProperties('AWS::ApiGatewayV2::Api', {
      CorsConfiguration: Match.objectLike({
        AllowOrigins: ['http://localhost:5173'],
        AllowHeaders: ['authorization', 'content-type'],
      }),
    });
    buyer.hasResourceProperties('AWS::ApiGatewayV2::Stage', {
      DefaultRouteSettings: { ThrottlingRateLimit: 5, ThrottlingBurstLimit: 10 },
    });
  });
});

// Pasta de trabalho dos testes dentro de infra/ (ignorada pelo Git), não no temp do sistema.
const PASTA_TESTE = join(fileURLToPath(new URL('..', import.meta.url)), '.cache-testes');

describe('codigoPython (empacotamento local)', () => {
  beforeAll(() => {
    mkdirSync(PASTA_TESTE, { recursive: true });
  });

  const temporarios: string[] = [];
  afterEach(() => {
    for (const t of temporarios.splice(0)) rmSync(t, { recursive: true, force: true });
  });

  it('exports the lock, installs ARM64 wheels, copies the modules and zips outside cdk.out', () => {
    const cache = mkdtempSync(join(PASTA_TESTE, 'cache-'));
    temporarios.push(cache);
    const chamadas: string[][] = [];
    let pacote = '';

    const zip = empacotarZip(
      ['packages/logistica_core', 'services/seller'],
      (c, a) => {
        chamadas.push([c, ...a]);
        if (a.includes('zipfile')) {
          pacote = join(a[a.length - 1] ?? '', '..');
          expect(readdirSync(pacote).sort()).toEqual(['logistica_core', 'seller']);
          writeFileSync(a[a.indexOf('-c') + 1] ?? '', 'zip');
        }
      },
      cache,
    );

    expect(zip.startsWith(cache)).toBe(true);
    expect(zip).toMatch(/seller-[0-9a-f]{24}\.zip$/);
    expect(chamadas[0]).toEqual(expect.arrayContaining(['export', '--frozen', '--no-dev']));
    expect(chamadas[1]).toEqual(
      expect.arrayContaining(['--python-platform', 'aarch64-manylinux2014', '--only-binary']),
    );
    expect(existsSync(pacote)).toBe(false); // pasta de trabalho apagada
    // Segunda chamada reaproveita o zip (mesmo lock e código): nada é executado.
    expect(
      empacotarZip(
        ['packages/logistica_core', 'services/seller'],
        () => {
          throw new Error('não deveria reconstruir');
        },
        cache,
      ),
    ).toBe(zip);
  });

  it('does not leave a partial zip when a step fails', () => {
    const cache = mkdtempSync(join(PASTA_TESTE, 'cache-'));
    temporarios.push(cache);
    expect(() =>
      empacotarZip(
        ['services/seller'],
        () => {
          throw new Error('uv: command not found');
        },
        cache,
      ),
    ).toThrow(/uv/);
    expect(readdirSync(cache)).toEqual([]);
  });

  it('changes the package hash when the code changes', () => {
    expect(hashDoPacote(['services/seller'])).not.toBe(hashDoPacote(['services/buyer']));
  });
});
