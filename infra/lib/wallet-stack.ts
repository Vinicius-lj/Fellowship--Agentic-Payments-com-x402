import { Aws, CfnOutput, RemovalPolicy, Stack, Validations, type StackProps } from 'aws-cdk-lib';
import * as dynamodb from 'aws-cdk-lib/aws-dynamodb';
import * as iam from 'aws-cdk-lib/aws-iam';
import * as kms from 'aws-cdk-lib/aws-kms';
import type { Construct } from 'constructs';
import { grupoDeLogs } from './comum.js';

/** Nome fixo da função de pagamento: a role abaixo só escreve no log group dela. */
export const NOME_FUNCAO_PAGAMENTO = 'logistica-x402-buyer-pagamento';

export interface WalletStackProps extends StackProps {
  /** Modelo do Bedrock fixado (perfil de inferência), ex.: `global.anthropic.claude-haiku-4-5-20251001-v1:0`. */
  readonly modeloBedrock: string;
  /**
   * Opcional: ARN de uma chave KMS secp256k1 já existente (ex.: a criada à mão na Fase 3, cuja
   * carteira já tem USDC de teste). Sem ele, a stack cria uma chave nova.
   */
  readonly chaveExistenteArn?: string;
}

/**
 * 4b. Carteira do buyer: chave KMS secp256k1 (a chave privada nunca sai do KMS), tabela do
 * ledger de orçamento e a ROLE DE PAGAMENTO, única identidade com `kms:Sign` nessa chave.
 */
export class WalletStack extends Stack {
  public readonly chave: kms.IKey;
  public readonly tabela: dynamodb.TableV2;
  public readonly rolePagamento: iam.Role;

  constructor(scope: Construct, id: string, props: WalletStackProps) {
    super(scope, id, props);

    if (props.chaveExistenteArn) {
      this.chave = kms.Key.fromKeyArn(this, 'ChaveCarteira', props.chaveExistenteArn);
    } else {
      const chave = new kms.Key(this, 'ChaveCarteira', {
        keySpec: kms.KeySpec.ECC_SECG_P256K1,
        keyUsage: kms.KeyUsage.SIGN_VERIFY,
        description: 'Carteira do buyer x402 (Base Sepolia). Assinatura só pela role de pagamento.',
        alias: 'alias/logistica-x402-buyer',
        // Apagar a chave = perder a carteira (e o USDC de teste nela). Sai do stack, fica na conta.
        removalPolicy: RemovalPolicy.RETAIN,
      });
      Validations.of(chave).acknowledge({
        id: 'AwsSolutions-KMS5',
        reason:
          'Chave assimétrica ECC_SECG_P256K1 (SIGN_VERIFY): o KMS não oferece rotação automática ' +
          'para chaves assimétricas, e rotacionar trocaria o endereço da carteira.',
      });
      this.chave = chave;
    }

    this.tabela = new dynamodb.TableV2(this, 'Ledger', {
      partitionKey: { name: 'pk', type: dynamodb.AttributeType.STRING },
      sortKey: { name: 'sk', type: dynamodb.AttributeType.STRING },
      billing: dynamodb.Billing.onDemand(),
      pointInTimeRecoverySpecification: { pointInTimeRecoveryEnabled: true },
      deletionProtection: false,
      removalPolicy: RemovalPolicy.DESTROY,
    });

    const logsPagamento = grupoDeLogs(
      this,
      'LogsPagamento',
      `/aws/lambda/${NOME_FUNCAO_PAGAMENTO}`,
    );

    this.rolePagamento = new iam.Role(this, 'RolePagamento', {
      assumedBy: new iam.ServicePrincipal('lambda.amazonaws.com'),
      description: 'Worker de pagamento do buyer: única role com kms:Sign na chave da carteira.',
    });
    this.rolePagamento.addToPolicy(
      new iam.PolicyStatement({
        sid: 'AssinarComACarteira',
        actions: ['kms:Sign', 'kms:GetPublicKey'],
        resources: [this.chave.keyArn],
      }),
    );
    this.tabela.grantReadWriteData(this.rolePagamento);
    logsPagamento.grantWrite(this.rolePagamento);

    // Bedrock com o modelo fixado. Perfis `global.`/`us.` roteiam para outras regiões, por isso
    // o modelo de base aparece com região curinga, preso ao perfil pela condição.
    const perfilArn = `arn:${Aws.PARTITION}:bedrock:${Aws.REGION}:${Aws.ACCOUNT_ID}:inference-profile/${props.modeloBedrock}`;
    const modeloBase = props.modeloBedrock.replace(/^(global|us|eu|apac)\./, '');
    this.rolePagamento.addToPolicy(
      new iam.PolicyStatement({
        sid: 'BedrockPerfilFixado',
        actions: ['bedrock:InvokeModel', 'bedrock:InvokeModelWithResponseStream'],
        resources: [perfilArn],
      }),
    );
    this.rolePagamento.addToPolicy(
      new iam.PolicyStatement({
        sid: 'BedrockModeloViaPerfil',
        actions: ['bedrock:InvokeModel', 'bedrock:InvokeModelWithResponseStream'],
        resources: [
          `arn:${Aws.PARTITION}:bedrock:*::foundation-model/${modeloBase}`,
          `arn:${Aws.PARTITION}:bedrock:::foundation-model/${modeloBase}`,
        ],
        conditions: { StringEquals: { 'bedrock:InferenceProfileArn': perfilArn } },
      }),
    );
    Validations.of(this.rolePagamento).acknowledge({
      id: `AwsSolutions-IAM5[Resource::arn:<AWS::Partition>:bedrock:*::foundation-model/${modeloBase}]`,
      reason:
        'Perfil de inferência entre regiões: o Bedrock escolhe a região do modelo de base. ' +
        'O acesso só vale via o perfil fixado (condição bedrock:InferenceProfileArn).',
    });
    // Na primeira chamada a um modelo de terceiros, o Bedrock assina a oferta no AWS Marketplace
    // em nome de quem chama. Sem estas ações a invocação falha com AccessDeniedException. A
    // condição só vale quando é o próprio Bedrock que faz a chamada ao Marketplace.
    this.rolePagamento.addToPolicy(
      // nosemgrep: cdk-iam-wildcard-resource -- ações do Marketplace não têm ARN de recurso; a condição aws:CalledViaLast limita ao Bedrock.
      new iam.PolicyStatement({
        sid: 'BedrockAtivarModeloNoMarketplace',
        actions: ['aws-marketplace:ViewSubscriptions', 'aws-marketplace:Subscribe'],
        resources: ['*'],
        conditions: { StringEquals: { 'aws:CalledViaLast': 'bedrock.amazonaws.com' } },
      }),
    );
    Validations.of(this.rolePagamento).acknowledge({
      id: 'AwsSolutions-IAM5[Resource::*]',
      reason:
        'aws-marketplace:ViewSubscriptions/Subscribe não têm ARN de recurso. Só valem quando o ' +
        'Bedrock chama o Marketplace (aws:CalledViaLast) para ativar o modelo fixado.',
    });

    new CfnOutput(this, 'ChaveKmsArn', { value: this.chave.keyArn });
    new CfnOutput(this, 'TabelaLedger', { value: this.tabela.tableName });
  }
}
