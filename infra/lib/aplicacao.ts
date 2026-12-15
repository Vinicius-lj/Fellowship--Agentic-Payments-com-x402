import type { App } from 'aws-cdk-lib';
import { Aws, type Environment } from 'aws-cdk-lib';
import { BuyerStack } from './buyer-stack.js';
import { SellerStack } from './seller-stack.js';
import { WalletStack } from './wallet-stack.js';

export const MODELO_PADRAO = 'global.anthropic.claude-haiku-4-5-20251001-v1:0';

export interface Aplicacao {
  seller: SellerStack;
  wallet: WalletStack;
  buyer: BuyerStack;
}

function contexto(app: App, chave: string): string | undefined {
  const valor: unknown = app.node.tryGetContext(chave);
  return typeof valor === 'string' && valor.trim() ? valor.trim() : undefined;
}

/**
 * Monta as três stacks. Configuração só por contexto do CDK (`cdk.json` ou `-c chave=valor`):
 *
 * - `sellerPayTo` (obrigatório): endereço público que recebe; também é a allowlist do buyer.
 * - `bedrockModelId`: perfil de inferência fixado (padrão `global.anthropic.claude-haiku-4-5-20251001-v1:0`).
 * - `walletKmsKeyArn`: reusar a chave KMS da Fase 3 em vez de criar outra.
 * - `frontendUrl`: origem do frontend local (padrão `http://localhost:5173`).
 * - `tetoPadraoUsdc`: teto por tarefa quando o usuário não mexeu nas Opções avançadas (0,05).
 * - `facilitador`: `x402` (padrão, público x402.org) ou `cdp` (Coinbase, autenticado).
 * - `cdpSegredoNome`: segredo com a API key da CDP (padrão `logistica-x402/cdp-facilitador`).
 * - `pularEmpacotamento=true`: não empacota as Lambdas (synth da CI, sem `uv`).
 */
export function montarAplicacao(app: App, env?: Environment): Aplicacao {
  const payTo = contexto(app, 'sellerPayTo');
  if (!payTo) throw new Error('defina o contexto sellerPayTo (endereço público do seller)');
  const modeloBedrock = contexto(app, 'bedrockModelId') ?? MODELO_PADRAO;
  const chaveExistente = contexto(app, 'walletKmsKeyArn');
  const props = env ? { env } : {};

  const facilitador = contexto(app, 'facilitador') ?? 'x402';
  if (facilitador !== 'x402' && facilitador !== 'cdp') {
    throw new Error(`contexto facilitador=${facilitador} recusado: use x402 ou cdp`);
  }
  const cdpSegredoNome =
    facilitador === 'cdp'
      ? (contexto(app, 'cdpSegredoNome') ?? 'logistica-x402/cdp-facilitador')
      : undefined;
  const seller = new SellerStack(app, 'LogisticaX402Seller', {
    ...props,
    payTo,
    ...(cdpSegredoNome && { cdpSegredoNome }),
  });
  const wallet = new WalletStack(app, 'LogisticaX402Wallet', {
    ...props,
    modeloBedrock,
    ...(chaveExistente && { chaveExistenteArn: chaveExistente }),
  });
  const buyer = new BuyerStack(app, 'LogisticaX402Buyer', {
    ...props,
    sellerUrl: seller.url,
    payToPermitidos: [payTo],
    modeloBedrock,
    tetoPadraoUsdc: contexto(app, 'tetoPadraoUsdc') ?? '0.05',
    chave: wallet.chave,
    tabela: wallet.tabela,
    rolePagamento: wallet.rolePagamento,
    frontendUrl: contexto(app, 'frontendUrl') ?? 'http://localhost:5173',
    prefixoDominio: `logistica-x402-${Aws.ACCOUNT_ID}`,
  });
  return { seller, wallet, buyer };
}
