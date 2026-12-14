import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import {
  existsSync,
  mkdirSync,
  readdirSync,
  readFileSync,
  rmSync,
  statSync,
  cpSync,
} from 'node:fs';
import { homedir } from 'node:os';
import { basename, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import * as lambda from 'aws-cdk-lib/aws-lambda';
import type { Construct } from 'constructs';

/** Raiz do repositório (pyproject.toml + uv.lock + packages/ + services/). */
export const RAIZ_REPO = resolve(fileURLToPath(new URL('../..', import.meta.url)));

export const RUNTIME_PYTHON = lambda.Runtime.PYTHON_3_12;
export const ARQUITETURA = lambda.Architecture.ARM_64;
const PLATAFORMA_UV = 'aarch64-manylinux2014';
const VERSAO_PYTHON = '3.12';

/**
 * Cache dos pacotes, fora do repositório e do `cdk.out`, numa pasta do PRÓPRIO usuário (não no
 * temp compartilhado, onde outro usuário poderia plantar um zip): no Windows
 * `%LOCALAPPDATA%\logistica-x402-lambda` (não sincronizada pelo OneDrive), senão `~/.cache/...`.
 */
export const CACHE_PACOTES = join(
  process.env.LOCALAPPDATA ?? join(homedir(), '.cache'),
  'logistica-x402-lambda',
);

type Executar = (comando: string, args: string[], opcoes: { cwd?: string }) => void;

const executarDeVerdade: Executar = (comando, args, opcoes) => {
  execFileSync(comando, args, { ...opcoes, stdio: 'inherit' });
};

function arquivos(dir: string): string[] {
  return readdirSync(dir, { recursive: true, encoding: 'utf8' })
    .filter((f) => !f.includes('__pycache__') && !f.endsWith('.pyc'))
    .filter((f) => statSync(join(dir, f)).isFile())
    .sort();
}

/** Hash do que entra no pacote: lockfile, plataforma e o código dos módulos. */
export function hashDoPacote(modulos: string[]): string {
  const h = createHash('sha256');
  h.update(`${PLATAFORMA_UV}|${VERSAO_PYTHON}|`);
  for (const f of ['pyproject.toml', 'uv.lock']) h.update(readFileSync(join(RAIZ_REPO, f)));
  for (const m of modulos) {
    const base = join(RAIZ_REPO, m);
    for (const f of arquivos(base)) {
      h.update(relative(RAIZ_REPO, join(base, f)).replaceAll('\\', '/'));
      h.update(readFileSync(join(base, f)));
    }
  }
  return h.digest('hex').slice(0, 24);
}

/**
 * Gera o `.zip` da Lambda com `uv`: exporta o lock (sem dev), instala wheels Linux ARM64, copia
 * os módulos e compacta com o `zipfile` do Python. Tudo fora do `cdk.out`.
 *
 * Por que não o `bundling` do CDK: no Windows ele renomeia a pasta `asset.*-building` com
 * milhares de arquivos recém-escritos, e antivírus/indexador/OneDrive seguram algum deles
 * (`EPERM: operation not permitted, rename`). Um único `.zip` o CDK só copia.
 */
export function empacotarZip(
  modulos: string[],
  executar: Executar = executarDeVerdade,
  cache: string = CACHE_PACOTES,
): string {
  const nome = `${basename(modulos[modulos.length - 1] ?? 'lambda')}-${hashDoPacote(modulos)}`;
  const zip = join(cache, `${nome}.zip`);
  if (existsSync(zip)) return zip;

  const obra = join(cache, `${nome}-${String(process.pid)}`);
  const pacote = join(obra, 'pacote');
  const requisitos = join(obra, 'requisitos.txt');
  rmSync(obra, { recursive: true, force: true, maxRetries: 5 });
  mkdirSync(pacote, { recursive: true });
  try {
    executar(
      'uv',
      ['export', '--quiet', '--frozen', '--no-dev', '--no-emit-project', '-o', requisitos],
      {
        cwd: RAIZ_REPO,
      },
    );
    executar(
      'uv',
      [
        'pip',
        'install',
        '--quiet',
        '--target',
        pacote,
        '--python-platform',
        PLATAFORMA_UV,
        '--python-version',
        VERSAO_PYTHON,
        '--only-binary',
        ':all:',
        '-r',
        requisitos,
      ],
      { cwd: RAIZ_REPO },
    );
    for (const m of modulos) {
      cpSync(join(RAIZ_REPO, m), join(pacote, basename(m)), {
        recursive: true,
        filter: (origem) => !origem.includes('__pycache__'),
      });
    }
    // `python -m zipfile -c destino itens...` grava cada item pelo nome base: conteúdo na raiz.
    const itens = readdirSync(pacote).map((i) => join(pacote, i));
    executar(
      'uv',
      [
        'run',
        '--no-project',
        '--python',
        VERSAO_PYTHON,
        'python',
        '-m',
        'zipfile',
        '-c',
        zip,
        ...itens,
      ],
      { cwd: obra },
    );
  } catch (erro) {
    rmSync(zip, { force: true });
    throw erro;
  } finally {
    rmSync(obra, { recursive: true, force: true, maxRetries: 5 });
  }
  return zip;
}

/**
 * Código de uma Lambda Python: dependências travadas no `uv.lock` + os módulos pedidos
 * (ex.: `services/seller`), num `.zip` gerado por `empacotarZip`.
 *
 * Com o contexto `pularEmpacotamento=true` (testes e `npm run synth` da CI, sem `uv`), aponta
 * só para o código Python do repositório, sem instalar dependências.
 */
export function codigoPython(scope: Construct, modulos: string[]): lambda.Code {
  if (scope.node.tryGetContext('pularEmpacotamento') === 'true') {
    return lambda.Code.fromAsset(RAIZ_REPO, {
      exclude: ['*', '!packages', '!packages/**', '!services', '!services/**', '**/__pycache__'],
    });
  }
  return lambda.Code.fromAsset(empacotarZip(modulos));
}
