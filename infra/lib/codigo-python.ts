import { execFileSync } from 'node:child_process';
import { cpSync, mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { basename, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { AssetHashType, DockerImage } from 'aws-cdk-lib';
import * as lambda from 'aws-cdk-lib/aws-lambda';

/** Raiz do repositório (pyproject.toml + uv.lock + packages/ + services/). */
export const RAIZ_REPO = resolve(fileURLToPath(new URL('../..', import.meta.url)));

export const RUNTIME_PYTHON = lambda.Runtime.PYTHON_3_12;
export const ARQUITETURA = lambda.Architecture.ARM_64;
const PLATAFORMA_UV = 'aarch64-manylinux2014';
/** Mesma versão do uv usada localmente; só entra em jogo no fallback com Docker. */
const UV_DOCKER = '0.11.32';

type Executar = (comando: string, args: string[], opcoes: { cwd?: string }) => void;

const executarDeVerdade: Executar = (comando, args, opcoes) => {
  execFileSync(comando, args, { ...opcoes, stdio: 'inherit' });
};

/**
 * Empacotamento local com `uv`: exporta o lock (sem dev), instala wheels Linux ARM64 em `saida`
 * e copia os módulos. Devolve `false` se não houver `uv` (o CDK tenta o Docker).
 */
export function empacotarLocal(
  saida: string,
  modulos: string[],
  executar: Executar = executarDeVerdade,
): boolean {
  try {
    executar('uv', ['--version'], {});
  } catch {
    return false;
  }
  const temp = mkdtempSync(join(tmpdir(), 'lambda-req-'));
  const requisitos = join(temp, 'requisitos.txt');
  try {
    executar('uv', ['export', '--frozen', '--no-dev', '--no-emit-project', '-o', requisitos], {
      cwd: RAIZ_REPO,
    });
    executar(
      'uv',
      [
        'pip',
        'install',
        '--target',
        saida,
        '--python-platform',
        PLATAFORMA_UV,
        '--python-version',
        '3.12',
        '--only-binary',
        ':all:',
        '-r',
        requisitos,
      ],
      { cwd: RAIZ_REPO },
    );
  } finally {
    rmSync(temp, { recursive: true, force: true });
  }
  for (const m of modulos) {
    cpSync(join(RAIZ_REPO, m), join(saida, basename(m)), {
      recursive: true,
      filter: (origem) => !origem.includes('__pycache__'),
    });
  }
  return true;
}

/**
 * Pacote de código de uma Lambda Python: dependências travadas no `uv.lock` (sem as de dev),
 * baixadas como wheels para Linux ARM64, mais os módulos pedidos (ex.: `services/seller`).
 *
 * O empacotamento roda localmente com `uv` (funciona no Git Bash do Windows, sem Docker). Se o
 * `uv` não estiver no PATH, cai para a imagem oficial de build do Lambda com Docker. Testes e o
 * `npm run synth` da CI pulam esta etapa (contexto `aws:cdk:bundling-stacks` vazio).
 */
export function codigoPython(modulos: string[]): lambda.Code {
  const copiar = modulos.map((m) => `cp -r /asset-input/${m} /asset-output/`).join(' && ');
  return lambda.Code.fromAsset(RAIZ_REPO, {
    // O hash vem só do que vai para o pacote: lockfile e código Python.
    assetHashType: AssetHashType.SOURCE,
    exclude: [
      '*',
      '!pyproject.toml',
      '!uv.lock',
      '!packages',
      '!packages/**',
      '!services',
      '!services/**',
      '**/__pycache__',
      '**/*.pyc',
    ],
    bundling: {
      image: DockerImage.fromRegistry(`ghcr.io/astral-sh/uv:${UV_DOCKER}-python3.12-bookworm`),
      command: [
        'bash',
        '-c',
        [
          'uv export --frozen --no-dev --no-emit-project -o /tmp/requisitos.txt',
          `uv pip install --target /asset-output --python-platform ${PLATAFORMA_UV} --python-version 3.12 --only-binary :all: -r /tmp/requisitos.txt`,
          copiar,
        ].join(' && '),
      ],
      local: { tryBundle: (saida) => empacotarLocal(saida, modulos) },
    },
  });
}
