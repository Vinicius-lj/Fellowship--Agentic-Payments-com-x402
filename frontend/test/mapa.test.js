import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { beforeAll, describe, expect, it } from 'vitest';

const BRUTO = JSON.parse(
  readFileSync(join(import.meta.dirname, './fixtures/catalogo.json'), 'utf8'),
);
let Mapa;
let cat;

beforeAll(async () => {
  await import('../logica.js');
  await import('../mapa.js');
  Mapa = globalThis.MapaBrasil;
  cat = globalThis.LogisticaUI.lerCatalogo(BRUTO);
});

describe('mapa do Brasil', () => {
  it('tem posição para todas as cidades e rotas do catálogo, Fortaleza incluída', () => {
    const { rotas, cidades } = Mapa.cena(cat);
    expect(cidades.map((c) => c.codigo)).toEqual(Object.keys(BRUTO.cidades));
    expect(rotas).toHaveLength(BRUTO.rotas.length);
    const fortaleza = Mapa.posicao('FOR');
    // Fortaleza fica ao norte e a leste de São Paulo.
    expect(fortaleza.y).toBeLessThan(Mapa.posicao('SAO').y);
    expect(fortaleza.x).toBeGreaterThan(Mapa.posicao('SAO').x);
  });

  it('marca a rota selecionada (por último) e as que saem da origem', () => {
    const { rotas, cidades } = Mapa.cena(cat, { origem: 'SAO', destino: 'FOR' });
    expect(rotas.at(-1)).toMatchObject({ id: 'SAO-FOR', estado: 'selecionada' });
    expect(rotas.filter((r) => r.estado === 'selecionada')).toHaveLength(1);
    expect(rotas.find((r) => r.id === 'SAO-RIO').estado).toBe('disponivel');
    expect(rotas.find((r) => r.id === 'RIO-BHZ').estado).toBe('normal');
    expect(cidades.find((c) => c.codigo === 'SAO').estado).toBe('origem');
    expect(cidades.find((c) => c.codigo === 'FOR').estado).toBe('destino');
  });

  it('ida e volta (REC→FOR e FOR→REC) desenham curvas diferentes', () => {
    const ida = Mapa.curva(Mapa.posicao('REC'), Mapa.posicao('FOR'));
    const volta = Mapa.curva(Mapa.posicao('FOR'), Mapa.posicao('REC'));
    expect(ida).not.toBe(volta);
    expect(ida).toMatch(/^M[\d. ]+Q[\d. ]+$/);
  });

  it('cidade nova sem posição fica fora do mapa, sem quebrar', () => {
    const novo = globalThis.LogisticaUI.lerCatalogo({
      cidades: { SAO: 'São Paulo/SP', XYZ: 'Nova/ZZ' },
      rotas: [{ origem: 'SAO', destino: 'XYZ', distancia_km: 1 }],
    });
    const { rotas, cidades } = Mapa.cena(novo);
    expect(cidades.map((c) => c.codigo)).toEqual(['SAO']);
    expect(rotas).toEqual([]);
  });

  it('desenha no SVG só com elementos (sem HTML) e descreve a rota', () => {
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    Mapa.desenhar(svg, cat, { origem: 'REC', destino: 'FOR' });
    expect(svg.getAttribute('viewBox')).toBe('0 0 392 400');
    expect(svg.querySelectorAll('.mapa-rota')).toHaveLength(BRUTO.rotas.length);
    expect(svg.querySelector('.mapa-rota.selecionada').dataset.rota).toBe('REC-FOR');
    expect(svg.querySelector('[data-cidade=FOR] title').textContent).toBe('Fortaleza/CE (FOR)');
    expect(svg.getAttribute('aria-label')).toContain('Recife/PE → Fortaleza/CE');
    Mapa.desenhar(svg, cat);
    expect(svg.getAttribute('aria-label')).toContain('11 cidades e 18 rotas');
    Mapa.desenhar(svg, null);
    expect(svg.children).toHaveLength(1); // só o contorno
  });
});
