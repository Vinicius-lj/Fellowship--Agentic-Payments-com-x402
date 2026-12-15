import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { beforeAll, describe, expect, it } from 'vitest';

const BRUTO = JSON.parse(
  readFileSync(join(import.meta.dirname, './fixtures/catalogo.json'), 'utf8'),
);
let UI;
let cat;

beforeAll(async () => {
  await import('../logica.js');
  UI = globalThis.LogisticaUI;
  cat = UI.lerCatalogo(BRUTO);
});

describe('catálogo', () => {
  it('lê todas as cidades do catálogo, incluindo as novas (Fortaleza)', () => {
    expect(Object.keys(cat.cidades)).toEqual(Object.keys(BRUTO.cidades));
    expect(cat.cidades.FOR).toBe('Fortaleza/CE');
    for (const c of ['SAO', 'RIO', 'BHZ', 'CWB', 'POA', 'REC', 'MAO', 'SSA', 'BSB', 'FLN']) {
      expect(cat.cidades[c]).toBeTruthy();
    }
    expect(cat.payTo).toBe(BRUTO.pay_to);
    expect(cat.rede).toBe('eip155:84532');
  });

  it('origens são só as cidades que têm rota saindo', () => {
    const o = UI.origens(cat);
    expect(o).toContain('SAO');
    expect(o).toContain('FOR');
    expect(o).not.toContain('MAO'); // Manaus só é destino
  });

  it('destinos respeitam o sentido da rota', () => {
    expect(UI.destinos(cat, 'REC')).toEqual(['FOR']);
    expect(UI.destinos(cat, 'FOR')).toEqual(['REC']);
    expect(UI.destinos(cat, 'SAO')).toEqual(
      expect.arrayContaining([
        'RIO',
        'BHZ',
        'CWB',
        'POA',
        'REC',
        'MAO',
        'FOR',
        'SSA',
        'BSB',
        'FLN',
      ]),
    );
    expect(UI.destinos(cat, 'SAO')).not.toContain('SAO');
    expect(UI.destinos(cat, 'XXX')).toEqual([]);
  });

  it('recusa catálogo sem cidades, sem rotas ou com rotas para cidades desconhecidas', () => {
    expect(() => UI.lerCatalogo(null)).toThrow();
    expect(() => UI.lerCatalogo({ cidades: {} })).toThrow();
    expect(() =>
      UI.lerCatalogo({ cidades: { SAO: 'São Paulo' }, rotas: [{ origem: 'SAO', destino: 'XYZ' }] }),
    ).toThrow();
  });

  it('ignora códigos de cidade fora do padrão e ofertas sem id', () => {
    const c = UI.lerCatalogo({
      cidades: { SAO: 'São Paulo/SP', RIO: 'Rio/RJ', 'bad<x>': 'x' },
      rotas: [{ origem: 'SAO', destino: 'RIO', distancia_km: 430 }],
      ofertas: [{ id: 'rede-economica', preco_usdc: '0.01' }, { nada: true }],
    });
    expect(Object.keys(c.cidades)).toEqual(['SAO', 'RIO']);
    expect(c.ofertas).toHaveLength(1);
    expect(UI.resumoRota(c, 'SAO', 'RIO').economica).toBeNull();
  });

  it('resume a rota com cobertura e preços do catálogo grátis', () => {
    const r = UI.resumoRota(cat, 'SAO', 'FOR');
    expect(r.id).toBe('SAO-FOR');
    expect(r.distanciaKm).toBe(3010);
    expect(r.economica.transportadoras).toContain('Transportadora Ipê');
    expect(r.expressa).toBeNull(); // a expressa não atende SAO→FOR
    expect(r.precos).toEqual({
      'rede-economica': '0.01',
      'rede-expressa': '0.03',
      'historico-pontualidade': '0.02',
    });
    expect(UI.resumoRota(cat, 'REC', 'FOR').expressa.transportadoras).toEqual(['Expresso Colibri']);
    expect(UI.resumoRota(cat, 'RIO', 'SAO')).toBeNull();
  });

  it('números da abertura vêm do catálogo', () => {
    expect(UI.numeros(cat)).toEqual({ precoMin: '0.01', cidades: 11, rotas: 18 });
    expect(UI.numeros(UI.lerCatalogo({ ...BRUTO, ofertas: [] })).precoMin).toBeNull();
  });

  it('rótulos de cidade e de oferta', () => {
    expect(UI.rotuloCidade(cat, 'FOR')).toBe('Fortaleza/CE (FOR)');
    expect(UI.rotuloCidade(cat, 'ZZZ')).toBe('ZZZ');
    expect(UI.nomeOferta(cat, 'historico-pontualidade')).toBe('Histórico de Pontualidade');
    expect(UI.nomeOferta(cat, 'outra')).toBe('outra');
  });
});

describe('formatação', () => {
  it('USDC com vírgula, sem misturar com R$', () => {
    expect(UI.usdc('0.05')).toBe('0,05');
    expect(UI.usdc(0)).toBe('0');
    expect(UI.usdc(null)).toBe('—');
    expect(UI.usdc('')).toBe('—');
  });

  it('só gera link do explorador para hash válido', () => {
    const tx = `0x${'ab'.repeat(32)}`;
    expect(UI.linkTx(tx)).toBe(`https://sepolia.basescan.org/tx/${tx}`);
    expect(UI.linkTx('javascript:alert(1)')).toBeNull();
    expect(UI.linkTx(undefined)).toBeNull();
    expect(UI.encurtar(tx)).toBe('0xababab…ababab');
    expect(UI.encurtar('0x12')).toBe('0x12');
  });

  it('percentual do teto limitado a 0–100 e 0 quando o teto é 0', () => {
    expect(UI.percentual('0.03', '0.05')).toBe(60);
    expect(UI.percentual('0.09', '0.05')).toBe(100);
    expect(UI.percentual('0', '0')).toBe(0);
    expect(UI.percentual('x', '0.05')).toBe(0);
  });

  it('status e etapas', () => {
    expect(UI.etapa('pendente')).toBe(0);
    expect(UI.etapa('executando')).toBe(1);
    expect(UI.etapa('concluida')).toBe(2);
    expect(UI.etapa('erro')).toBe(2);
    expect(UI.rotuloStatus('concluida')).toBe('Concluída');
    expect(UI.rotuloStatus('outro')).toBe('outro');
    expect(UI.rotuloStatus(undefined)).toBe('');
  });

  it('datas padrão: hoje e a próxima sexta 12h', () => {
    const segunda = new Date(2026, 11, 14, 9, 30);
    expect(UI.dataLocal(segunda)).toBe('2026-12-14');
    expect(UI.proximaSexta(segunda)).toBe('2026-12-18T12:00');
    expect(UI.proximaSexta(new Date(2026, 11, 18, 8))).toBe('2026-12-25T12:00');
    expect(UI.proximaSexta(new Date(2026, 11, 31))).toBe('2027-01-01T12:00');
  });

  it('painel pelo hash', () => {
    expect(UI.painelDoHash('#dev')).toBe('dev');
    expect(UI.painelDoHash('#dev-python')).toBe('dev');
    expect(UI.painelDoHash('#devolver')).toBe('cotar');
    expect(UI.painelDoHash('')).toBe('cotar');
    expect(UI.painelDoHash(undefined)).toBe('cotar');
  });
});

describe('pedido e tarefa', () => {
  it('o corpo do pedido nunca leva teto, valor nem destinatário', () => {
    const p = UI.montarPedido({
      texto: 'até sexta',
      modo: 'qualquer',
      origem: 'SAO',
      destino: 'FOR',
      peso_kg: '10',
      volume_m3: '0.05',
      prazo: '2026-12-28T18:00',
      tolerancia_brl: '',
      teto_usdc: '9',
      pay_to: '0xdead',
    });
    expect(p).toEqual({
      texto: 'até sexta',
      modo: 'regras',
      origem: 'SAO',
      destino: 'FOR',
      peso_kg: '10',
      volume_m3: '0.05',
      prazo: '2026-12-28T18:00',
      tolerancia_brl: '0',
    });
    expect(UI.montarPedido({ modo: 'agente', data_coleta: '2026-12-14' })).toMatchObject({
      modo: 'agente',
      data_coleta: '2026-12-14',
    });
  });

  it('mantém as compras na ordem do backend e nomeia pelo catálogo', () => {
    const tx = (n) => `0x${String(n).repeat(64)}`;
    const v = UI.resumoTarefa(
      {
        status: 'concluida',
        teto_usdc: '0.05',
        gasto_usdc: '0.05',
        resultado: { escolha: 'Rodoviário Araucária', motivo: 'pontualidade', dado_decisivo: 'x' },
        compras: [
          { oferta: 'rede-economica', valor_usdc: '0.01', transacao: tx(1) },
          { oferta: 'historico-pontualidade', valor_usdc: '0.02', transacao: tx(2) },
          { oferta: 'historico-pontualidade', valor_usdc: '0.02', transacao: 'pendente' },
        ],
        bloqueios: [{ oferta: 'rede-expressa', motivo: 'teto' }],
      },
      cat,
    );
    expect(v.compras.map((c) => [c.ordem, c.oferta])).toEqual([
      [1, 'rede-economica'],
      [2, 'historico-pontualidade'],
      [3, 'historico-pontualidade'],
    ]);
    expect(v.compras[0].nome).toBe('Rede Econômica');
    expect(v.compras[2].link).toBeNull();
    expect(v.bloqueios[0].nome).toBe('Rede Expressa');
    expect(v.pct).toBe(100);
    expect(v.etapa).toBe(2);
  });

  it('tarefa concluída sem escolha nem resposta mostra "nenhuma"; sem catálogo usa o id', () => {
    const v = UI.resumoTarefa({ status: 'concluida', resultado: { motivo: 'nenhuma chega' } });
    expect(v.escolha).toBe('Nenhuma transportadora escolhida');
    expect(v.dadoDecisivo).toBe('Nenhum');
    const p = UI.resumoTarefa({
      status: 'pendente',
      compras: [{ oferta: 'rede-economica', valor_usdc: '0.01' }],
      bloqueios: [{ oferta: 'rede-expressa', motivo: 'm' }],
      resultado: { observacoes: ['a', 1] },
    });
    expect(p.escolha).toBeNull();
    expect(p.dadoDecisivo).toBeNull();
    expect(p.compras[0].nome).toBe('rede-economica');
    expect(p.bloqueios[0].nome).toBe('rede-expressa');
    expect(p.observacoes).toEqual(['a', '1']);
    expect(p.gasto).toBe('0');
  });

  it('URL do login hospedado do Cognito com PKCE S256', () => {
    const url = new URL(
      UI.urlLogin(
        {
          cognitoDominio: 'https://exemplo.auth.us-east-1.amazoncognito.com',
          clientId: 'cliente',
          redirectUri: 'http://localhost:5173/',
        },
        'estado1',
        'desafio1',
      ),
    );
    expect(url.origin + url.pathname).toBe(
      'https://exemplo.auth.us-east-1.amazoncognito.com/oauth2/authorize',
    );
    expect(Object.fromEntries(url.searchParams)).toEqual({
      response_type: 'code',
      client_id: 'cliente',
      redirect_uri: 'http://localhost:5173/',
      scope: 'openid email',
      state: 'estado1',
      code_challenge_method: 'S256',
      code_challenge: 'desafio1',
      lang: 'pt-BR',
    });
  });
});

describe('lerTexto', () => {
  const agora = new Date(2026, 11, 15, 10, 0); // terça, 15/12/2026

  it('reconhece prazo com data e hora, valor a mais, peso, volume e coleta', () => {
    expect(
      UI.lerTexto(
        'Entregar até 30/12 as 12h, aceito pagar até R$ 15,50 a mais. 12,5 kg, 0,2 m3, coleta em 16/12',
        null,
        agora,
      ),
    ).toEqual({
      prazo: '2026-12-30T12:00',
      tolerancia_brl: '15.50',
      peso_kg: '12.5',
      volume_m3: '0.2',
      data_coleta: '2026-12-16',
    });
  });

  it('dia da semana vira a próxima ocorrência; sem hora, 18h; data passada vai para o ano seguinte', () => {
    expect(UI.lerTexto('até sexta 9h30', null, agora).prazo).toBe('2026-12-18T09:30');
    expect(UI.lerTexto('até terça', null, agora).prazo).toBe('2026-12-22T18:00');
    expect(UI.lerTexto('até 10/01', null, agora).prazo).toBe('2027-01-10T18:00');
    expect(UI.lerTexto('até 31/02', null, agora)).toEqual({});
    expect(UI.lerTexto('até 20/12 às 25h', null, agora).prazo).toBe('2026-12-20T18:00');
  });

  it('acha origem e destino pela ordem no texto, só se a rota existe no catálogo', () => {
    expect(UI.lerTexto('de São Paulo para Curitiba', cat, agora)).toEqual({
      origem: 'SAO',
      destino: 'CWB',
    });
    expect(UI.lerTexto('SAO -> FOR', cat, agora)).toEqual({ origem: 'SAO', destino: 'FOR' });
    expect(UI.lerTexto('de Curitiba para Manaus', cat, agora)).toEqual({});
    expect(UI.lerTexto('só Recife', cat, agora)).toEqual({});
  });
});

describe('limparMarkdown', () => {
  it('tira negrito, títulos e marcadores e junta linhas em branco', () => {
    expect(UI.limparMarkdown('## Título\n\n\n\n- **Ipê**: R$ 10\n`x`')).toBe(
      'Título\n\nIpê: R$ 10\nx',
    );
    expect(UI.limparMarkdown(undefined)).toBeNull();
  });
});
