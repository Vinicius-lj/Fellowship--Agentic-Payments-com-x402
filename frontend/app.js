// Frontend do buyer: login no Cognito (código de autorização + PKCE), pedido de frete,
// acompanhamento da tarefa e "Opções avançadas" (teto por tarefa, gravado no backend).
// Sem dependências: só APIs do navegador. Nenhum dado é inserido como HTML (só textContent).
'use strict';

const CIDADES = {
  SAO: 'São Paulo/SP',
  RIO: 'Rio de Janeiro/RJ',
  BHZ: 'Belo Horizonte/MG',
  CWB: 'Curitiba/PR',
  POA: 'Porto Alegre/RS',
  REC: 'Recife/PE',
  MAO: 'Manaus/AM',
};
const EXPLORADOR = 'https://sepolia.basescan.org/tx/';
const TX = /^0x[0-9a-fA-F]{64}$/;
const INTERVALO_MS = 3000;
const ESPERA_MAXIMA_MS = 6 * 60 * 1000;

// Tokens só na sessionStorage desta aba: somem ao fechar a aba ou ao sair.
const sessao = window.sessionStorage;
const $ = (id) => document.getElementById(id);
let config = null;

function base64url(bytes) {
  let s = '';
  for (const b of new Uint8Array(bytes)) s += String.fromCharCode(b);
  return btoa(s).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

function aleatorio(n = 32) {
  const b = new Uint8Array(n);
  crypto.getRandomValues(b);
  return base64url(b);
}

function avisar(texto) {
  const el = $('aviso');
  el.textContent = texto;
  el.hidden = !texto;
}

function claims(jwt) {
  try {
    const parte = jwt.split('.')[1].replace(/-/g, '+').replace(/_/g, '/');
    const bytes = Uint8Array.from(atob(parte), (c) => c.charCodeAt(0));
    return JSON.parse(new TextDecoder().decode(bytes));
  } catch {
    return {};
  }
}

async function entrar() {
  const verificador = aleatorio(48);
  const estado = aleatorio(16);
  sessao.setItem('pkce', verificador);
  sessao.setItem('estado', estado);
  const desafio = base64url(
    await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verificador)),
  );
  const url = new URL('/oauth2/authorize', config.cognitoDominio);
  url.search = new URLSearchParams({
    response_type: 'code',
    client_id: config.clientId,
    redirect_uri: config.redirectUri,
    scope: 'openid email',
    state: estado,
    code_challenge_method: 'S256',
    code_challenge: desafio,
  }).toString();
  window.location.assign(url.toString());
}

function sair() {
  sessao.clear();
  const url = new URL('/logout', config.cognitoDominio);
  url.search = new URLSearchParams({
    client_id: config.clientId,
    logout_uri: config.redirectUri,
  }).toString();
  window.location.assign(url.toString());
}

async function trocarCodigo(codigo, estado) {
  const esperado = sessao.getItem('estado');
  const verificador = sessao.getItem('pkce');
  sessao.removeItem('estado');
  sessao.removeItem('pkce');
  window.history.replaceState({}, '', config.redirectUri);
  if (!esperado || estado !== esperado || !verificador) {
    throw new Error('login recusado: estado inválido');
  }
  const resp = await fetch(new URL('/oauth2/token', config.cognitoDominio), {
    method: 'POST',
    headers: { 'content-type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({
      grant_type: 'authorization_code',
      client_id: config.clientId,
      code: codigo,
      redirect_uri: config.redirectUri,
      code_verifier: verificador,
    }),
  });
  if (!resp.ok) throw new Error(`login falhou (${resp.status})`);
  const tokens = await resp.json();
  sessao.setItem('acesso', tokens.access_token);
  sessao.setItem('id', tokens.id_token);
}

async function api(metodo, caminho, corpo) {
  const token = sessao.getItem('acesso');
  const resp = await fetch(new URL(caminho, config.apiUrl), {
    method: metodo,
    headers: {
      authorization: `Bearer ${token ?? ''}`,
      ...(corpo !== undefined && { 'content-type': 'application/json' }),
    },
    ...(corpo !== undefined && { body: JSON.stringify(corpo) }),
  });
  if (resp.status === 401) {
    sessao.removeItem('acesso');
    mostrarSessao();
    throw new Error('sessão expirada: entre de novo');
  }
  const dados = await resp.json().catch(() => ({}));
  if (!resp.ok) throw new Error(dados.detalhe ?? dados.erro ?? `erro ${resp.status}`);
  return dados;
}

function mostrarSessao() {
  const logado = Boolean(sessao.getItem('acesso'));
  $('entrar').hidden = logado;
  $('sair').hidden = !logado;
  $('area').hidden = !logado;
  $('usuario').textContent = logado ? (claims(sessao.getItem('id') ?? '').email ?? '') : '';
}

function preencherCidades() {
  for (const nome of ['origem', 'destino']) {
    const sel = document.querySelector(`#pedido [name=${nome}]`);
    for (const [codigo, cidade] of Object.entries(CIDADES)) {
      sel.append(new Option(`${codigo} · ${cidade}`, codigo));
    }
  }
  document.querySelector('#pedido [name=destino]').value = 'CWB';
}

async function carregarConfig() {
  const dados = await api('GET', '/config');
  document.querySelector('#config [name=teto_usdc]').value = dados.teto_usdc;
  $('config-status').textContent = dados.padrao ? 'usando o padrão do backend' : '';
}

async function salvarConfig(evento) {
  evento.preventDefault();
  const teto = new FormData(evento.target).get('teto_usdc');
  try {
    const dados = await api('PUT', '/config', { teto_usdc: String(teto) });
    $('config-status').textContent = `teto salvo: ${dados.teto_usdc} USDC`;
  } catch (e) {
    $('config-status').textContent = e.message;
  }
}

function linha(lista, texto, href) {
  const li = document.createElement('li');
  if (href) {
    const a = document.createElement('a');
    a.href = href;
    a.rel = 'noopener noreferrer';
    a.target = '_blank';
    a.textContent = texto;
    li.append(a);
  } else {
    li.textContent = texto;
  }
  lista.append(li);
}

function mostrarTarefa(t) {
  $('resultado').hidden = false;
  $('status').textContent = t.status;
  const dl = $('detalhes');
  dl.replaceChildren();
  const r = t.resultado ?? {};
  const campos = [
    ['Escolha', r.escolha ?? (t.status === 'concluida' && !r.resposta ? 'nenhuma' : null)],
    ['Motivo', r.motivo],
    ['Dado pago decisivo', r.dado_decisivo ?? (r.motivo ? 'nenhum' : null)],
    ['Resposta do agente', r.resposta],
    ['Erro', r.erro],
    ['Total gasto (ledger)', `${t.gasto_usdc} USDC de teste (teto ${t.teto_usdc})`],
  ];
  for (const [rotulo, valor] of campos) {
    if (!valor) continue;
    const dt = document.createElement('dt');
    dt.textContent = rotulo;
    const dd = document.createElement('dd');
    dd.textContent = valor;
    dl.append(dt, dd);
  }
  const compras = $('compras');
  compras.replaceChildren();
  for (const c of t.compras ?? []) {
    const ok = TX.test(c.transacao ?? '');
    linha(compras, `${c.oferta} · ${c.valor_usdc} USDC`, ok ? EXPLORADOR + c.transacao : null);
  }
  if (!compras.children.length) linha(compras, 'nenhuma');
  const bloqueios = $('bloqueios');
  bloqueios.replaceChildren();
  for (const b of t.bloqueios ?? []) linha(bloqueios, `${b.oferta}: ${b.motivo}`);
  if (!bloqueios.children.length) linha(bloqueios, 'nenhum');
}

async function acompanhar(tarefaId) {
  const inicio = Date.now();
  while (Date.now() - inicio < ESPERA_MAXIMA_MS) {
    const t = await api('GET', `/tarefas/${encodeURIComponent(tarefaId)}`);
    mostrarTarefa(t);
    if (t.status === 'concluida' || t.status === 'erro') return;
    await new Promise((ok) => setTimeout(ok, INTERVALO_MS));
  }
  avisar('A tarefa ainda está rodando; recarregue mais tarde.');
}

async function enviarPedido(evento) {
  evento.preventDefault();
  const botao = evento.target.querySelector('button[type=submit]');
  botao.disabled = true;
  avisar('');
  const f = new FormData(evento.target);
  const pedido = {
    texto: f.get('texto'),
    modo: f.get('modo'),
    origem: f.get('origem'),
    destino: f.get('destino'),
    peso_kg: f.get('peso_kg'),
    volume_m3: f.get('volume_m3'),
    prazo: f.get('prazo'),
    tolerancia_brl: f.get('tolerancia_brl') || '0',
  };
  if (f.get('data_coleta')) pedido.data_coleta = f.get('data_coleta');
  try {
    const criada = await api('POST', '/tarefas', pedido);
    $('status').textContent = criada.status;
    await acompanhar(criada.tarefa_id);
  } catch (e) {
    avisar(e.message);
  } finally {
    botao.disabled = false;
  }
}

async function iniciar() {
  const resp = await fetch('config.json', { cache: 'no-store' });
  if (!resp.ok) throw new Error('crie frontend/config.json com as saídas do deploy (README)');
  config = await resp.json();
  $('entrar').addEventListener('click', () => void entrar());
  $('sair').addEventListener('click', sair);
  $('pedido').addEventListener('submit', (e) => void enviarPedido(e));
  $('config').addEventListener('submit', (e) => void salvarConfig(e));
  preencherCidades();

  const params = new URLSearchParams(window.location.search);
  if (params.has('code')) {
    try {
      await trocarCodigo(params.get('code'), params.get('state'));
    } catch (e) {
      avisar(e.message);
    }
  }
  mostrarSessao();
  if (sessao.getItem('acesso')) {
    carregarConfig().catch((e) => avisar(e.message));
  }
}

iniciar().catch((e) => avisar(`Falha ao carregar: ${e.message}`));
