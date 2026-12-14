import { beforeEach, describe, expect, it, vi } from 'vitest';

async function carregar() {
  vi.resetModules();
  await import('../tema.js');
}

describe('tema.js (antes de pintar)', () => {
  beforeEach(() => {
    localStorage.clear();
    delete document.documentElement.dataset.tema;
  });

  it('aplica o tema salvo', async () => {
    localStorage.setItem('tema', 'escuro');
    await carregar();
    expect(document.documentElement.dataset.tema).toBe('escuro');
  });

  it('sem escolha salva (ou valor estranho) segue o sistema', async () => {
    localStorage.setItem('tema', 'roxo');
    await carregar();
    expect(document.documentElement.dataset.tema).toBeUndefined();
  });

  it('localStorage bloqueado não quebra a página', async () => {
    const espiao = vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('bloqueado');
    });
    await carregar();
    expect(document.documentElement.dataset.tema).toBeUndefined();
    espiao.mockRestore();
  });
});
