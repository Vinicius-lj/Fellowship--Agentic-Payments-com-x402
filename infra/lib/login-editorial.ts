// Estilo do login gerenciado do Cognito (managed login) igual ao do site: papel, tinta verde
// escura, acento terracota e o mapa das rotas. Só aparência: não muda fluxo, escopos nem quem
// pode entrar (o pool continua só por convite).
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import * as cognito from 'aws-cdk-lib/aws-cognito';
import type { Construct } from 'constructs';
import { RAIZ_REPO } from './codigo-python.js';

const PASTA = join(RAIZ_REPO, 'infra', 'login');

/** Paleta do frontend (frontend/estilo.css), em RRGGBBAA como o Cognito pede. */
export const PALETA = {
  claro: {
    fundo: 'f6f1e7ff',
    superficie: 'fbf8f1ff',
    texto: '1d2b22ff',
    textoSuave: '55604fff',
    borda: 'ddd4c3ff',
    bordaForte: 'cfc3abff',
    acento: 'b5532aff',
    acentoForte: '94401dff',
    acentoSuave: 'f3e1d6ff',
    tinta: '1d2b22ff',
    tintaTexto: 'f6f1e7ff',
    erro: 'a3341cff',
    erroSuave: 'f8e3dcff',
    ok: '2f6b45ff',
    okSuave: 'e3eddfff',
    alerta: '8f5c0eff',
    alertaSuave: 'f6ead3ff',
  },
  escuro: {
    fundo: '161511ff',
    superficie: '1f1d18ff',
    texto: 'efe8daff',
    textoSuave: 'a9a291ff',
    borda: '3a352bff',
    bordaForte: '4a4436ff',
    acento: 'e2804fff',
    acentoForte: 'f09a6eff',
    acentoSuave: '3b2419ff',
    tinta: 'efe8daff',
    tintaTexto: '161511ff',
    erro: 'f0937aff',
    erroSuave: '3a1c14ff',
    ok: '86bd95ff',
    okSuave: '1d2c21ff',
    alerta: 'e3b862ff',
    alertaSuave: '2f2613ff',
  },
} as const;

type Paleta = (typeof PALETA)[keyof typeof PALETA];

function porModo<T>(f: (p: Paleta) => T): { lightMode: T; darkMode: T } {
  return { lightMode: f(PALETA.claro), darkMode: f(PALETA.escuro) };
}

/** Configuração do editor de marca do managed login (só cores, layout e imagens). */
export function configuracaoLogin(): Record<string, unknown> {
  return {
    categories: {
      global: {
        colorSchemeMode: 'DYNAMIC',
        spacingDensity: 'REGULAR',
        pageHeader: { enabled: false },
        pageFooter: { enabled: false },
      },
      form: {
        displayGraphics: true,
        location: { horizontal: 'START', vertical: 'CENTER' },
      },
    },
    componentClasses: {
      buttons: { borderRadius: 20 },
      input: {
        borderRadius: 10,
        ...porModo((p) => ({
          defaults: { backgroundColor: p.superficie, borderColor: p.bordaForte },
          placeholderColor: p.textoSuave,
        })),
      },
      inputLabel: porModo((p) => ({ textColor: p.texto })),
      inputDescription: porModo((p) => ({ textColor: p.textoSuave })),
      divider: porModo((p) => ({ borderColor: p.borda })),
      focusState: porModo((p) => ({ borderColor: p.acento })),
      link: porModo((p) => ({
        defaults: { textColor: p.acento },
        hover: { textColor: p.acentoForte },
      })),
      optionControls: porModo((p) => ({
        defaults: { backgroundColor: p.superficie, borderColor: p.bordaForte },
        selected: { backgroundColor: p.acento, foregroundColor: p.tintaTexto },
      })),
      statusIndicator: porModo((p) => ({
        error: { backgroundColor: p.erroSuave, borderColor: p.erro, indicatorColor: p.erro },
        success: { backgroundColor: p.okSuave, borderColor: p.ok, indicatorColor: p.ok },
        warning: {
          backgroundColor: p.alertaSuave,
          borderColor: p.alerta,
          indicatorColor: p.alerta,
        },
        pending: { indicatorColor: p.textoSuave },
      })),
    },
    components: {
      pageBackground: {
        image: { enabled: true },
        ...porModo((p) => ({ color: p.fundo })),
      },
      form: {
        borderRadius: 16,
        backgroundImage: { enabled: false },
        logo: { enabled: true, location: 'START', position: 'TOP', formInclusion: 'IN' },
        ...porModo((p) => ({ backgroundColor: p.superficie, borderColor: p.borda })),
      },
      pageText: porModo((p) => ({
        headingColor: p.texto,
        bodyColor: p.textoSuave,
        descriptionColor: p.textoSuave,
      })),
      primaryButton: porModo((p) => ({
        defaults: { backgroundColor: p.tinta, textColor: p.tintaTexto },
        hover: { backgroundColor: p.acento, textColor: p.tintaTexto },
        active: { backgroundColor: p.acentoForte, textColor: p.tintaTexto },
        disabled: { backgroundColor: p.borda, borderColor: p.borda },
      })),
      secondaryButton: porModo((p) => ({
        defaults: { backgroundColor: p.superficie, borderColor: p.tinta, textColor: p.tinta },
        hover: { backgroundColor: p.acentoSuave, borderColor: p.acento, textColor: p.acento },
        active: {
          backgroundColor: p.acentoSuave,
          borderColor: p.acentoForte,
          textColor: p.acentoForte,
        },
      })),
      alert: {
        borderRadius: 12,
        ...porModo((p) => ({ error: { backgroundColor: p.erroSuave, borderColor: p.erro } })),
      },
      favicon: { enabledTypes: ['SVG'] },
    },
  };
}

function svg(arquivo: string): string {
  return readFileSync(join(PASTA, arquivo)).toString('base64');
}

/** Imagens: fundo com o mapa das rotas, logo e favicon, nas versões clara e escura. */
export function imagensLogin(): cognito.CfnManagedLoginBranding.AssetTypeProperty[] {
  const imagem = (category: string, colorMode: string, arquivo: string) => ({
    category,
    colorMode,
    extension: 'SVG',
    bytes: svg(arquivo),
  });
  return [
    imagem('PAGE_BACKGROUND', 'LIGHT', 'fundo-claro.svg'),
    imagem('PAGE_BACKGROUND', 'DARK', 'fundo-escuro.svg'),
    imagem('FORM_LOGO', 'LIGHT', 'logo-claro.svg'),
    imagem('FORM_LOGO', 'DARK', 'logo-escuro.svg'),
    imagem('FAVICON_SVG', 'DYNAMIC', 'favicon.svg'),
  ];
}

/** Aplica o estilo editorial ao login gerenciado do app client do frontend. */
export function estiloDoLogin(
  escopo: Construct,
  userPool: cognito.IUserPool,
  cliente: cognito.IUserPoolClient,
): cognito.CfnManagedLoginBranding {
  return new cognito.CfnManagedLoginBranding(escopo, 'EstiloLogin', {
    userPoolId: userPool.userPoolId,
    clientId: cliente.userPoolClientId,
    useCognitoProvidedValues: false,
    settings: configuracaoLogin(),
    assets: imagensLogin(),
  });
}
