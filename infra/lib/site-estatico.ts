import { Duration, RemovalPolicy, Stack, Validations } from 'aws-cdk-lib';
import * as cloudfront from 'aws-cdk-lib/aws-cloudfront';
import { S3BucketOrigin } from 'aws-cdk-lib/aws-cloudfront-origins';
import * as s3 from 'aws-cdk-lib/aws-s3';
import { Construct } from 'constructs';

/**
 * `s3.Bucket` declara `isWebsite?: boolean` e `IBucket` exige `boolean`: com
 * `exactOptionalPropertyTypes` (tsconfig) o TypeScript recusa a atribuição, embora seja o mesmo
 * objeto em tempo de execução. A conversão fica só aqui.
 */
function comoIBucket(bucket: s3.Bucket): s3.IBucket {
  return bucket as unknown as s3.IBucket;
}

/**
 * 4d. Hospedagem do frontend estático: bucket S3 privado servido só pelo CloudFront (Origin
 * Access Control), com logs de acesso e cabeçalhos de segurança. Fica na stack do buyer, que
 * publica os arquivos e o `config.json` (URL da API e cliente do Cognito) no mesmo deploy.
 */
export class SiteEstatico extends Construct {
  public readonly bucket: s3.Bucket;
  public readonly bucketSite: s3.IBucket;
  public readonly distribuicao: cloudfront.Distribution;
  public readonly url: string;

  constructor(scope: Construct, id: string) {
    super(scope, id);
    const regiao = Stack.of(this).region;

    const logs = new s3.Bucket(this, 'Logs', {
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      encryption: s3.BucketEncryption.S3_MANAGED,
      enforceSSL: true,
      // CloudFront (logs padrão) ainda grava via ACL no bucket de logs.
      objectOwnership: s3.ObjectOwnership.OBJECT_WRITER,
      lifecycleRules: [{ expiration: Duration.days(30) }],
      removalPolicy: RemovalPolicy.DESTROY,
      autoDeleteObjects: false,
    });
    Validations.of(logs).acknowledge({
      id: 'AwsSolutions-S1',
      reason:
        'Este é o próprio bucket de logs de acesso (S3 e CloudFront); logar nele criaria laço.',
    });

    this.bucket = new s3.Bucket(this, 'Site', {
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      encryption: s3.BucketEncryption.S3_MANAGED,
      enforceSSL: true,
      versioned: false,
      serverAccessLogsBucket: comoIBucket(logs),
      serverAccessLogsPrefix: 's3-site/',
      removalPolicy: RemovalPolicy.DESTROY,
    });

    this.bucketSite = comoIBucket(this.bucket);

    const cabecalhos = new cloudfront.ResponseHeadersPolicy(this, 'CabecalhosSeguranca', {
      securityHeadersBehavior: {
        contentTypeOptions: { override: true },
        frameOptions: { frameOption: cloudfront.HeadersFrameOption.DENY, override: true },
        referrerPolicy: {
          referrerPolicy: cloudfront.HeadersReferrerPolicy.NO_REFERRER,
          override: true,
        },
        strictTransportSecurity: {
          accessControlMaxAge: Duration.days(365),
          includeSubdomains: true,
          override: true,
        },
        contentSecurityPolicy: {
          // Só scripts e estilos do próprio site; chamadas só para a API e o Cognito (https).
          contentSecurityPolicy:
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; " +
            `connect-src 'self' https://*.execute-api.${regiao}.amazonaws.com https://*.amazoncognito.com; ` +
            "frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
          override: true,
        },
      },
    });

    this.distribuicao = new cloudfront.Distribution(this, 'Distribuicao', {
      comment: 'Frontend do buyer de Logística x402',
      defaultRootObject: 'index.html',
      httpVersion: cloudfront.HttpVersion.HTTP2_AND_3,
      priceClass: cloudfront.PriceClass.PRICE_CLASS_100,
      enableLogging: true,
      logBucket: comoIBucket(logs),
      logFilePrefix: 'cloudfront/',
      defaultBehavior: {
        origin: S3BucketOrigin.withOriginAccessControl(comoIBucket(this.bucket)),
        viewerProtocolPolicy: cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
        cachePolicy: cloudfront.CachePolicy.CACHING_DISABLED,
        responseHeadersPolicy: cabecalhos,
      },
    });
    Validations.of(this.distribuicao).acknowledge({
      id: 'AwsSolutions-CFR1',
      reason: 'Site de demonstração do desafio, sem requisito de restrição geográfica.',
    });
    Validations.of(this.distribuicao).acknowledge({
      id: 'AwsSolutions-CFR2',
      reason:
        'Sem WAF para manter o custo da demonstração em zero; o site é estático e toda ação ' +
        'exige token do Cognito na API, que tem limite de requisições.',
    });
    Validations.of(this.distribuicao).acknowledge({
      id: 'AwsSolutions-CFR4',
      reason:
        'Usa o domínio e o certificado padrão *.cloudfront.net, que aceitam TLSv1 no viewer; ' +
        'a política mínima TLS_V1_2_2021 só vale com certificado próprio (sem domínio no desafio).',
    });

    this.url = `https://${this.distribuicao.distributionDomainName}`;
  }
}
