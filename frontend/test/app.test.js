import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const HTML = readFileSync(join(import.meta.dirname, '../index.html'), 'utf8');
const CATALOGO = JSON.parse(
  readFileSync(join(import.meta.dirname, './fixtures/catalogo.json'), 'utf8'),
);
const CONFIG = {
  apiUrl: 'https://abc123defg.execute-api.us-east-1.amazonaws.com/',
  cognitoDominio: 'https://exemplo.auth.us-east-1.amazoncognito.com',
  clientId: 'cliente',
  redirectUri: 'http://localhost:5173/',
};
const TX1 = `0x${'1'.repeat(64)}`;
const TX2 = `0x${'2'.repeat(64)}`;
const TX3 = `0x${'3'.repeat(64)}`;

function jwt(claims) {
  const b64 = (o) => Buffer.from(JSON.stringify(o)).toString('base64url');
  return `${b64({ alg: 'none' })}.${b64(claims)}.x`;
}

function resposta(status, corpo) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => {
      if (corpo === undefined) throw new Error('sem corpo');
      return structuredClone(corpo);
    },
  };
}

/** fetch falso: arquivos locais + API do buyer + token do Cognito. Registra as chamadas. */
function fetchFalso(rotas) {
  const chamadas = [];
  const fn = vi.fn(async (alvo, opcoes = {}) => {
    const url = String(alvo);
    const metodo = opcoes.method ?? 'GET';
    chamadas.push({ url, metodo, opcoes });
    const chave = url.startsWith(CONFIG.apiUrl)
      ? `${metodo} /${url.slice(CONFIG.apiUrl.length)}`
      : url.startsWith(CONFIG.cognitoDominio)
        ? `${metodo} cognito${new URL(url).pathname}`
        : url;
    const handler = rotas[chave];
    if (!handler) return resposta(404, {});
    return typeof handler === 'function' ? handler(opcoes, chamadas) : handler;
  });
  fn.chamadas = chamadas;
  return fn;
}

async function abrir({ rotas = {}, logado = true, url = 'http://localhost:5173/' } = {}) {
  window.history.replaceState({}, '', url);
  document.documentElement.innerHTML = HTML.replace(/^<!doctype html>\s*<html[^>]*>/i, '').replace(
    /<\/html>\s*$/i,
    '',
  );
  if (logado) {
    sessionStorage.setItem('acesso', 'token-de-acesso');
    sessionStorage.setItem('id', jwt({ email: 'convidado@exemplo.com' }));
  }
  const fetch = fetchFalso({
    'config.json': resposta(200, CONFIG),
    'catalogo.json': resposta(200, CATALOGO),
    'GET /config': resposta(200, { teto_usdc: '0.05', padrao: true, teto_maximo_usdc: '1' }),
    ...rotas,
  });
  vi.stubGlobal('fetch', fetch);
  vi.resetModules();
  await import('../logica.js');
  await import('../mapa.js');
  await import('../app.js');
  await globalThis.freteX402Pronto;
  return fetch;
}

const $ = (id) => document.getElementById(id);
const valores = (sel) => [...sel.options].map((o) => o.value);
const origem = () => document.querySelector('#pedido [name=origem]');
const destino = () => document.querySelector('#pedido [name=destino]');

function escolher(sel, valor) {
  sel.value = valor;
  sel.dispatchEvent(new Event('change'));
}

async function esperar(cond) {
  for (let i = 0; i < 50; i++) {
    if (cond()) return;
    await new Promise((ok) => setTimeout(ok, 0));
  }
  throw new Error('condição não atingida');
}

beforeEach(() => {
  sessionStorage.clear();
  localStorage.clear();
  delete document.documentElement.dataset.tema;
  window.scrollTo = vi.fn();
  Element.prototype.scrollIntoView = vi.fn();
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe('sem login', () => {
  it('mostra a apresentação e o botão Entrar, sem área de cotação nem chamada à API', async () => {
    const fetch = await abrir({ logado: false });
    expect($('boas-vindas').hidden).toBe(false);
    expect($('area').hidden).toBe(true);
    expect($('entrar').hidden).toBe(false);
    expect($('sair').hidden).toBe(true);
    expect(fetch.chamadas.some((c) => c.url.startsWith(CONFIG.apiUrl))).toBe(false);
    // Abertura: mapa e números lidos do catálogo.
    expect($('mapa-heroi').querySelectorAll('.mapa-cidade')).toHaveLength(11);
    expect($('numeros').hidden).toBe(false);
    expect($('num-cidades').textContent).toBe('11');
    expect($('num-rotas').textContent).toBe('18');
    expect($('num-preco').textContent).toBe('0,01');
  });

  it('a documentação para desenvolvedores abre sem login, pelo hash', async () => {
    await abrir({ logado: false, url: 'http://localhost:5173/#dev' });
    expect($('painel-dev').hidden).toBe(false);
    expect($('painel-cotar').hidden).toBe(true);
    expect($('aba-dev').getAttribute('aria-selected')).toBe('true');
    expect($('aba-cotar').getAttribute('aria-selected')).toBe('false');
    // Dados da rede e preços vêm do catálogo; cidades também.
    expect(document.querySelector('[data-catalogo=payTo]').textContent).toBe(CATALOGO.pay_to);
    expect(document.querySelector('[data-preco=rede-expressa]').textContent).toBe('0,03');
    const cidades = [...$('cidades-dev').children].map((li) => li.textContent);
    expect(cidades).toContain('FORFortaleza/CE');
    expect(cidades).toHaveLength(Object.keys(CATALOGO.cidades).length);
  });

  it('troca de aba ao mudar o hash e rola até a seção pedida', async () => {
    await abrir({ logado: false });
    expect($('painel-cotar').hidden).toBe(false);
    window.location.hash = '#dev-python';
    window.dispatchEvent(new HashChangeEvent('hashchange'));
    expect($('painel-dev').hidden).toBe(false);
    expect(Element.prototype.scrollIntoView).toHaveBeenCalled();
    window.location.hash = '#cotar';
    window.dispatchEvent(new HashChangeEvent('hashchange'));
    expect($('painel-cotar').hidden).toBe(false);
  });

  it('cada bloco de código ganha um botão Copiar', async () => {
    await abrir({ logado: false });
    const escrever = vi.fn(async () => {});
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText: escrever },
      configurable: true,
    });
    const blocos = document.querySelectorAll('.codigo');
    expect(blocos.length).toBeGreaterThan(5);
    const botao = blocos[0].querySelector('button.copiar');
    botao.click();
    await esperar(() => botao.textContent === 'Copiado');
    expect(escrever).toHaveBeenCalledWith(blocos[0].querySelector('pre').textContent);
  });

  it('copiar recusado pelo navegador avisa para copiar à mão', async () => {
    await abrir({ logado: false });
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText: vi.fn(async () => Promise.reject(new Error('negado'))) },
      configurable: true,
    });
    const botao = document.querySelector('.codigo button.copiar');
    botao.click();
    await esperar(() => botao.textContent === 'Selecione e copie');
  });

  it('sem config.json avisa, desativa o login e mantém a documentação', async () => {
    await abrir({ logado: false, rotas: { 'config.json': resposta(404) } });
    expect($('aviso').hidden).toBe(false);
    expect($('aviso').textContent).toMatch(/config\.json/);
    expect($('entrar').disabled).toBe(true);
    expect($('cidades-dev').children.length).toBeGreaterThan(0);
  });

  it('alterna o tema e lembra a escolha', async () => {
    await abrir({ logado: false });
    window.matchMedia = vi.fn(() => ({ matches: false }));
    $('tema').click();
    expect(document.documentElement.dataset.tema).toBe('escuro');
    expect(localStorage.getItem('tema')).toBe('escuro');
    $('tema').click();
    expect(document.documentElement.dataset.tema).toBe('claro');
    expect(localStorage.getItem('tema')).toBe('claro');
  });
});

describe('login no Cognito', () => {
  it('troca o código pelo token quando o estado confere', async () => {
    sessionStorage.setItem('estado', 'e1');
    sessionStorage.setItem('pkce', 'v1');
    const fetch = await abrir({
      logado: false,
      url: 'http://localhost:5173/?code=c1&state=e1',
      rotas: {
        'POST cognito/oauth2/token': resposta(200, {
          access_token: 'novo',
          id_token: jwt({ email: 'a@exemplo.com' }),
        }),
      },
    });
    const token = fetch.chamadas.find((c) => c.url.endsWith('/oauth2/token'));
    expect(Object.fromEntries(token.opcoes.body)).toMatchObject({
      grant_type: 'authorization_code',
      code: 'c1',
      code_verifier: 'v1',
    });
    expect(sessionStorage.getItem('acesso')).toBe('novo');
    expect($('usuario').textContent).toBe('a@exemplo.com');
    expect($('area').hidden).toBe(false);
    expect(window.location.search).toBe('');
  });

  it('recusa o retorno com estado diferente (sem chamar o Cognito)', async () => {
    sessionStorage.setItem('estado', 'certo');
    sessionStorage.setItem('pkce', 'v1');
    const fetch = await abrir({ logado: false, url: 'http://localhost:5173/?code=c1&state=outro' });
    expect($('aviso').textContent).toMatch(/estado inválido/);
    expect(fetch.chamadas.some((c) => c.url.includes('/oauth2/token'))).toBe(false);
    expect(sessionStorage.getItem('acesso')).toBeNull();
  });

  it('avisa quando o Cognito recusa o código', async () => {
    sessionStorage.setItem('estado', 'e1');
    sessionStorage.setItem('pkce', 'v1');
    await abrir({
      logado: false,
      url: 'http://localhost:5173/?code=c1&state=e1',
      rotas: { 'POST cognito/oauth2/token': resposta(400, {}) },
    });
    expect($('aviso').textContent).toMatch(/login falhou \(400\)/);
  });

  it('Entrar gera estado e verificador PKCE antes de ir ao Cognito', async () => {
    await abrir({ logado: false });
    $('entrar-heroi').click();
    await esperar(() => sessionStorage.getItem('pkce'));
    expect(sessionStorage.getItem('estado')).toMatch(/^[\w-]{16,}$/);
    expect(sessionStorage.getItem('pkce')).toMatch(/^[\w-]{40,}$/);
  });
});

describe('logado', () => {
  it('lê as cidades do catálogo (com Fortaleza) e filtra destinos pela rota', async () => {
    const fetch = await abrir();
    expect($('area').hidden).toBe(false);
    expect($('boas-vindas').hidden).toBe(true);
    expect($('usuario').textContent).toBe('convidado@exemplo.com');
    expect(valores(origem())).toContain('FOR');
    expect(origem().value).toBe('SAO');
    expect(destino().value).toBe('CWB');
    expect(valores(destino())).toEqual(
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
    escolher(origem(), 'REC');
    expect(valores(destino())).toEqual(['FOR']);
    expect([...origem().options].find((o) => o.value === 'FOR').textContent).toBe(
      'Fortaleza/CE (FOR)',
    );
    // GET /config com o token de acesso.
    const config = fetch.chamadas.find((c) => c.url === `${CONFIG.apiUrl}config`);
    expect(config.opcoes.headers.authorization).toBe('Bearer token-de-acesso');
    expect(document.querySelector('#config [name=teto_usdc]').value).toBe('0.05');
    expect($('teto-resumo').textContent).toBe('teto 0,05 USDC · padrão');
  });

  it('mostra o que o catálogo grátis diz da rota e inverte quando a volta existe', async () => {
    await abrir();
    escolher(destino(), 'FOR');
    expect($('mapa-rota').querySelector('.mapa-rota.selecionada').dataset.rota).toBe('SAO-FOR');
    const texto = $('rota-detalhes').textContent;
    expect(texto).toContain('3.010 km');
    expect(texto).toContain('não atende');
    expect($('inverter').disabled).toBe(true);
    escolher(origem(), 'REC');
    expect($('rota-detalhes').textContent).toContain('Expresso Colibri');
    expect($('inverter').disabled).toBe(false);
    $('inverter').click();
    expect(origem().value).toBe('FOR');
    expect(destino().value).toBe('REC');
  });

  it('cota pelo texto: só o texto vai, no modo agente, sem depender do formulário', async () => {
    const fetch = await abrir({
      rotas: {
        'POST /tarefas': resposta(202, { tarefa_id: 't9', status: 'pendente', teto_usdc: '0.05' }),
        'GET /tarefas/t9': resposta(200, {
          tarefa_id: 't9',
          status: 'concluida',
          teto_usdc: '0.05',
          gasto_usdc: '0',
          resultado: { escolha: null, motivo: 'falta o prazo', observacoes: [] },
          compras: [],
          bloqueios: [],
        }),
      },
    });
    document.querySelector('#pedido [name=prazo]').value = '';
    const texto = document.querySelector('#pedido-texto [name=texto]');
    texto.value = 'De Fortaleza para Recife, 25 kg, até 30/12 às 12h';
    $('pedido-texto').requestSubmit();
    await vi.waitFor(() => expect($('status').textContent).toBe('Concluída'));
    const post = fetch.chamadas.find((c) => c.opcoes.method === 'POST');
    expect(JSON.parse(post.opcoes.body)).toEqual({
      entrada: 'texto',
      modo: 'agente',
      texto: 'De Fortaleza para Recife, 25 kg, até 30/12 às 12h',
    });
    const botao = $('pedido-texto').querySelector('button[type=submit]');
    expect(botao.disabled).toBe(false);
    expect(botao.textContent.trim()).toBe('Cotar pelo texto');
  });

  it('texto vazio não chama a API', async () => {
    const fetch = await abrir();
    document.querySelector('#pedido-texto [name=texto]').value = '';
    $('pedido-texto').requestSubmit();
    expect(fetch.chamadas.some((c) => c.opcoes.method === 'POST')).toBe(false);
  });

  it('explica o modo escolhido', async () => {
    await abrir();
    expect($('modo-dica').textContent).toMatch(/^Regras: o backend aplica/);
    escolher(document.querySelector('#pedido [name=modo]'), 'agente');
    expect($('modo-dica').textContent).toMatch(/^Agente: o Claude Haiku 4.5.*formulário\.$/);
  });

  it('sem catálogo avisa e não deixa enviar pedido', async () => {
    await abrir({ rotas: { 'catalogo.json': resposta(404) } });
    expect($('catalogo-falta').hidden).toBe(false);
    expect(document.querySelector('#pedido button[type=submit]').disabled).toBe(true);
    expect($('cidades-dev').children).toHaveLength(0);
    expect($('cidades-dev-dica').textContent).toMatch(/GET \/catalogo/);
    expect($('numeros').hidden).toBe(true);
  });

  it('catálogo inválido conta como ausente', async () => {
    await abrir({ rotas: { 'catalogo.json': resposta(200, { cidades: {}, rotas: [] }) } });
    expect($('catalogo-falta').hidden).toBe(false);
  });

  it('pede a cotação sem teto no corpo e mostra as compras na ordem do backend', async () => {
    let leituras = 0;
    const tarefa = (status) => ({
      tarefa_id: 't1',
      status,
      teto_usdc: '0.05',
      gasto_usdc: status === 'concluida' ? '0.05' : '0',
      reservado_usdc: '0',
      resultado:
        status === 'concluida'
          ? {
              escolha: 'Rodoviário Araucária · R$ 52,40',
              motivo: 'pontualidade melhor dentro da tolerância',
              dado_decisivo: 'pontualidade 93,6% vs 90,1%',
              observacoes: ['expressa não consultada: prazo flexível'],
            }
          : null,
      compras:
        status === 'concluida'
          ? [
              { oferta: 'rede-economica', valor_usdc: '0.01', transacao: TX1 },
              { oferta: 'historico-pontualidade', valor_usdc: '0.02', transacao: TX2 },
              { oferta: 'historico-pontualidade', valor_usdc: '0.02', transacao: TX3 },
            ]
          : [],
      bloqueios: [],
    });
    vi.useFakeTimers({ toFake: ['setTimeout'] });
    const fetch = await abrir({
      rotas: {
        'POST /tarefas': resposta(202, { tarefa_id: 't1', status: 'pendente', teto_usdc: '0.05' }),
        'GET /tarefas/t1': () => resposta(200, tarefa(leituras++ ? 'concluida' : 'executando')),
      },
    });
    escolher(destino(), 'FOR');
    $('pedido').requestSubmit();
    await vi.waitFor(() => expect($('status').textContent).toBe('Executando'));
    expect($('etapas').children[1].classList.contains('atual')).toBe(true);
    expect($('compras').textContent).toContain('Nenhuma compra até agora');
    await vi.advanceTimersByTimeAsync(3000);
    await vi.waitFor(() => expect($('status').textContent).toBe('Concluída'));

    const post = fetch.chamadas.find((c) => c.metodo === 'POST' && c.url.endsWith('/tarefas'));
    const corpo = JSON.parse(post.opcoes.body);
    expect(post.opcoes.headers.authorization).toBe('Bearer token-de-acesso');
    expect(corpo).toMatchObject({ origem: 'SAO', destino: 'FOR', modo: 'regras' });
    for (const proibido of ['teto', 'teto_usdc', 'budget', 'amount', 'pay_to']) {
      expect(corpo).not.toHaveProperty(proibido);
    }

    const itens = [...$('compras').children];
    expect(itens.map((li) => li.querySelector('.compra-nome').textContent)).toEqual([
      'Rede Econômica',
      'Histórico de Pontualidade',
      'Histórico de Pontualidade',
    ]);
    expect(itens.map((li) => li.querySelector('a').href)).toEqual([
      `https://sepolia.basescan.org/tx/${TX1}`,
      `https://sepolia.basescan.org/tx/${TX2}`,
      `https://sepolia.basescan.org/tx/${TX3}`,
    ]);
    expect(itens[0].querySelector('a').rel).toBe('noopener noreferrer');
    expect($('escolha').textContent).toBe('Rodoviário Araucária · R$ 52,40');
    expect($('decisivo').hidden).toBe(false);
    expect($('decisivo-texto').textContent).toBe('pontualidade 93,6% vs 90,1%');
    expect($('observacoes').children).toHaveLength(1);
    expect($('gasto').textContent).toBe('0,05');
    expect($('medidor').getAttribute('aria-valuenow')).toBe('100');
    expect($('medidor').style.getPropertyValue('--pct')).toBe('100%');
    expect($('compras-total').textContent).toBe('3 · 0,05 USDC');
    expect($('bloqueios').textContent).toBe('Nenhum bloqueio nem recusa.');
    expect([...$('etapas').children].every((li) => li.classList.contains('feita'))).toBe(true);
    expect(document.querySelector('#pedido button[type=submit]').disabled).toBe(false);
  });

  it('mostra bloqueios, resposta do agente e erro como texto (sem HTML)', async () => {
    const malicioso = '<img src=x onerror="alert(1)">';
    await abrir({
      rotas: {
        'POST /tarefas': resposta(202, { tarefa_id: 't2', status: 'pendente', teto_usdc: '0.03' }),
        'GET /tarefas/t2': resposta(200, {
          tarefa_id: 't2',
          status: 'erro',
          teto_usdc: '0.03',
          gasto_usdc: '0.01',
          resultado: {
            resposta: `**${malicioso}**`,
            erro: 'falhou',
            falhas: [{ oferta: 'rede-expressa', motivo: 'HTTP 402, insufficient_funds' }],
          },
          compras: [{ oferta: 'rede-economica', valor_usdc: '0.01', transacao: null }],
          bloqueios: [{ oferta: 'historico-pontualidade', motivo: malicioso }],
        }),
      },
    });
    document.querySelector('#pedido [name=modo]').value = 'agente';
    $('pedido').requestSubmit();
    await vi.waitFor(() => expect($('status').textContent).toBe('Erro'));
    expect($('resultado').querySelector('img')).toBeNull();
    expect($('resposta').textContent).toBe(malicioso);
    expect($('erro').textContent).toBe('falhou');
    expect($('bloqueios').textContent).toContain('Histórico de Pontualidade');
    expect($('bloqueios').querySelector('.recusa').textContent).toBe(
      'Rede Expressa recusouHTTP 402, insufficient_funds',
    );
    expect($('compras').textContent).toContain('sem hash de transação');
    expect($('etapas').classList.contains('erro')).toBe(true);
    expect($('status').dataset.status).toBe('erro');
  });

  it('tarefa concluída sem compras diz que não gastou', async () => {
    await abrir({
      rotas: {
        'POST /tarefas': resposta(202, { tarefa_id: 't3', status: 'pendente', teto_usdc: '0.05' }),
        'GET /tarefas/t3': resposta(200, {
          status: 'concluida',
          teto_usdc: '0.05',
          gasto_usdc: '0',
          resultado: { escolha: 'Expresso Colibri', motivo: 'só ela chega a tempo' },
          compras: [],
          bloqueios: [],
        }),
      },
    });
    $('pedido').requestSubmit();
    await vi.waitFor(() => expect($('status').textContent).toBe('Concluída'));
    expect($('compras').textContent).toBe('Nenhuma compra: a resposta saiu sem gastar.');
    expect($('decisivo-texto').textContent).toBe('Nenhum');
    expect($('medidor').getAttribute('aria-valuenow')).toBe('0');
  });

  it('erro da API aparece no aviso e o botão volta', async () => {
    await abrir({
      rotas: {
        'POST /tarefas': resposta(400, { erro: 'pedido_invalido', detalhe: 'verifique: prazo' }),
      },
    });
    $('pedido').requestSubmit();
    await vi.waitFor(() => expect($('aviso').textContent).toBe('verifique: prazo'));
    expect(document.querySelector('#pedido .rotulo-botao').textContent).toBe(
      'Cotar pelo formulário',
    );
  });

  it('erro sem corpo vira "erro <status>"', async () => {
    await abrir({ rotas: { 'POST /tarefas': resposta(503) } });
    $('pedido').requestSubmit();
    await vi.waitFor(() => expect($('aviso').textContent).toBe('erro 503'));
  });

  it('401 encerra a sessão local e volta para a tela de entrada', async () => {
    await abrir({ rotas: { 'GET /config': resposta(401, { message: 'Unauthorized' }) } });
    expect($('aviso').textContent).toBe('sessão expirada: entre de novo');
    expect(sessionStorage.getItem('acesso')).toBeNull();
    expect($('area').hidden).toBe(true);
    expect($('boas-vindas').hidden).toBe(false);
  });

  it('pedido inválido não chama a API', async () => {
    const fetch = await abrir();
    document.querySelector('#pedido [name=peso_kg]').value = '';
    $('pedido').requestSubmit();
    await new Promise((ok) => setTimeout(ok, 0));
    expect(fetch.chamadas.some((c) => c.metodo === 'POST')).toBe(false);
  });

  it('salva o teto nas Opções avançadas pelo backend autenticado', async () => {
    const fetch = await abrir({
      rotas: { 'PUT /config': resposta(200, { teto_usdc: '0.03', padrao: false }) },
    });
    document.querySelector('#config [name=teto_usdc]').value = '0.03';
    $('config').requestSubmit();
    await vi.waitFor(() => expect($('config-status').textContent).toBe('teto salvo: 0,03 USDC'));
    const put = fetch.chamadas.find((c) => c.metodo === 'PUT');
    expect(JSON.parse(put.opcoes.body)).toEqual({ teto_usdc: '0.03' });
    expect(put.opcoes.headers.authorization).toBe('Bearer token-de-acesso');
    expect($('teto-resumo').textContent).toBe('teto 0,03 USDC');
  });

  it('teto recusado mostra o motivo', async () => {
    await abrir({
      rotas: {
        'PUT /config': resposta(400, { erro: 'teto_invalido', detalhe: 'teto acima de 1' }),
      },
    });
    document.querySelector('#config [name=teto_usdc]').value = '0.9';
    $('config').requestSubmit();
    await vi.waitFor(() => expect($('config-status').textContent).toBe('teto acima de 1'));
  });

  it('Sair limpa a sessão desta aba', async () => {
    await abrir();
    $('sair').click();
    expect(sessionStorage.getItem('acesso')).toBeNull();
  });
});
