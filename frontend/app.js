// Frontend do buyer: login no Cognito (código de autorização + PKCE), pedido de frete com as
// cidades lidas do catálogo do seller, acompanhamento da tarefa, "Opções avançadas" (teto por
// tarefa, gravado no backend) e a aba "Para desenvolvedores".
// Sem dependências: só APIs do navegador. Nenhum dado é inserido como HTML (só textContent).
'use strict';

(function () {
  const UI = globalThis.LogisticaUI;
  const Mapa = globalThis.MapaBrasil;
  const INTERVALO_MS = 3000;
  const ESPERA_MAXIMA_MS = 6 * 60 * 1000;

  // Tokens só na sessionStorage desta aba: somem ao fechar a aba ou ao sair.
  const sessao = window.sessionStorage;
  const $ = (id) => document.getElementById(id);
  const campo = (form, nome) => document.querySelector(`#${form} [name=${nome}]`);
  let config = null;
  let catalogo = null;

  /** Cria um elemento só com texto (nunca HTML). */
  function el(tag, classe, texto) {
    const e = document.createElement(tag);
    if (classe) e.className = classe;
    if (texto !== undefined && texto !== null) e.textContent = String(texto);
    return e;
  }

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
    const aviso = $('aviso');
    aviso.textContent = texto;
    aviso.hidden = !texto;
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

  // ------------------------------ login (Cognito) ------------------------------

  async function entrar() {
    if (!config) return;
    const verificador = aleatorio(48);
    const estado = aleatorio(16);
    sessao.setItem('pkce', verificador);
    sessao.setItem('estado', estado);
    const desafio = base64url(
      await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verificador)),
    );
    window.location.assign(UI.urlLogin(config, estado, desafio));
  }

  function sair() {
    sessao.clear();
    if (!config) return mostrarSessao();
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

  /** Toda chamada à API do buyer leva o token de acesso; 401 encerra a sessão local. */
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
    $('boas-vindas').hidden = logado;
    $('usuario').textContent = logado ? (claims(sessao.getItem('id') ?? '').email ?? '') : '';
  }

  // ------------------------------ abas e tema ------------------------------

  function aplicarHash() {
    const painel = UI.painelDoHash(window.location.hash);
    for (const nome of ['cotar', 'dev']) {
      const ativo = nome === painel;
      $(`painel-${nome}`).hidden = !ativo;
      $(`aba-${nome}`).setAttribute('aria-selected', String(ativo));
      $(`aba-${nome}`).tabIndex = ativo ? 0 : -1;
    }
    const alvo = window.location.hash.length > 1 ? $(window.location.hash.slice(1)) : null;
    if (alvo && painel === 'dev' && alvo.id !== 'painel-dev') {
      alvo.scrollIntoView?.({ block: 'start' });
    } else {
      window.scrollTo?.({ top: 0 });
    }
  }

  function temaAtual() {
    const salvo = document.documentElement.dataset.tema;
    if (salvo) return salvo;
    return window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'escuro' : 'claro';
  }

  function alternarTema() {
    const novo = temaAtual() === 'escuro' ? 'claro' : 'escuro';
    document.documentElement.dataset.tema = novo;
    try {
      window.localStorage.setItem('tema', novo);
    } catch {
      // sem localStorage: vale só nesta página
    }
  }

  function prepararCopiar() {
    for (const bloco of document.querySelectorAll('.codigo')) {
      const botao = el('button', 'copiar', 'Copiar');
      botao.type = 'button';
      botao.addEventListener('click', () => {
        const texto = bloco.querySelector('pre')?.textContent ?? '';
        navigator.clipboard?.writeText(texto).then(
          () => {
            botao.textContent = 'Copiado';
            setTimeout(() => (botao.textContent = 'Copiar'), 1500);
          },
          () => (botao.textContent = 'Selecione e copie'),
        );
      });
      bloco.append(botao);
    }
  }

  // ------------------------------ catálogo e rota ------------------------------

  async function carregarCatalogo() {
    try {
      const resp = await fetch('catalogo.json', { cache: 'no-store' });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      catalogo = UI.lerCatalogo(await resp.json());
    } catch {
      catalogo = null;
    }
    preencherCidades();
    mostrarDev();
    mostrarAbertura();
  }

  function mostrarAbertura() {
    Mapa.desenhar($('mapa-heroi'), catalogo);
    $('numeros').hidden = !catalogo;
    if (!catalogo) return;
    const n = UI.numeros(catalogo);
    $('num-preco').textContent = UI.usdc(n.precoMin);
    $('num-cidades').textContent = String(n.cidades);
    $('num-rotas').textContent = String(n.rotas);
  }

  function preencherSelect(sel, codigos, preferido) {
    const atual = sel.value;
    sel.replaceChildren(...codigos.map((c) => new Option(UI.rotuloCidade(catalogo, c), c)));
    for (const c of [atual, preferido, codigos[0]]) {
      if (c && codigos.includes(c)) {
        sel.value = c;
        break;
      }
    }
  }

  function preencherCidades() {
    const falta = $('catalogo-falta');
    const enviar = document.querySelector('#pedido button[type=submit]');
    if (!catalogo) {
      falta.textContent =
        'Catálogo do seller não encontrado. Gere frontend/catalogo.json com o GET /catalogo ' +
        '(README, "Frontend local") e recarregue a página.';
      falta.hidden = false;
      enviar.disabled = true;
      return;
    }
    falta.hidden = true;
    enviar.disabled = false;
    preencherSelect(campo('pedido', 'origem'), UI.origens(catalogo), 'SAO');
    atualizarDestinos('CWB');
  }

  function atualizarDestinos(preferido) {
    if (!catalogo) return;
    const origem = campo('pedido', 'origem').value;
    preencherSelect(campo('pedido', 'destino'), UI.destinos(catalogo, origem), preferido);
    mostrarRota();
  }

  function inverterRota() {
    const o = campo('pedido', 'origem');
    const d = campo('pedido', 'destino');
    const [origem, destino] = [o.value, d.value];
    if (!catalogo || !UI.resumoRota(catalogo, destino, origem)) return;
    o.value = destino;
    atualizarDestinos(origem);
  }

  function itemRota(sigla, titulo, chip, linhas, fora = false) {
    const dt = el('dt', null, sigla);
    dt.setAttribute('aria-hidden', 'true');
    const cab = el('dd', 'titulo');
    cab.append(el('span', null, titulo));
    if (chip) cab.append(el('span', `chip ${chip.classe ?? ''}`.trim(), chip.texto));
    const sub = el('dd', 'sub', linhas);
    const grupo = el('div', fora ? 'rota-item fora' : 'rota-item');
    grupo.append(dt, cab, sub);
    return grupo;
  }

  function mostrarRota() {
    const lista = $('rota-detalhes');
    lista.replaceChildren();
    const origem = campo('pedido', 'origem').value;
    const destino = campo('pedido', 'destino').value;
    const r = catalogo ? UI.resumoRota(catalogo, origem, destino) : null;
    Mapa.desenhar($('mapa-rota'), catalogo, { origem, destino });
    const inverter = $('inverter');
    inverter.disabled = !(catalogo && UI.resumoRota(catalogo, destino, origem));
    if (!r) {
      $('rota-titulo').textContent = 'Escolha uma rota.';
      return;
    }
    $('rota-titulo').textContent =
      `${UI.rotuloCidade(catalogo, r.origem)} → ${UI.rotuloCidade(catalogo, r.destino)}`;
    const preco = (id) =>
      r.precos[id] ? { texto: `${UI.usdc(r.precos[id])} USDC` } : { texto: 'pago' };

    lista.append(
      itemRota(
        'km',
        `${r.distanciaKm.toLocaleString('pt-BR')} km`,
        { texto: 'grátis', classe: 'chip-gratis' },
        `Rota ${r.id}, dados do catálogo sem custo.`,
      ),
    );
    const eco = r.economica;
    lista.append(
      itemRota(
        'EC',
        'Rede Econômica',
        preco('rede-economica'),
        eco
          ? `${eco.transportadoras.join(', ')} · faixa da rede: ${eco.prazo_dias_min}–${eco.prazo_dias_max} dias`
          : 'Sem cobertura nesta rota.',
        !eco,
      ),
    );
    const exp = r.expressa;
    lista.append(
      exp
        ? itemRota(
            'EX',
            'Rede Expressa',
            preco('rede-expressa'),
            `${exp.transportadoras.join(', ')} · faixa da rede: ${exp.transito_horas_min}–${exp.transito_horas_max} h após a coleta`,
          )
        : itemRota(
            'EX',
            'Rede Expressa',
            { texto: 'não atende', classe: 'chip-alerta' },
            'O agente não gasta com a expressa nesta rota.',
            true,
          ),
    );
    const pont = r.pontualidade;
    lista.append(
      itemRota(
        '%',
        'Histórico de pontualidade',
        preco('historico-pontualidade'),
        pont
          ? `${pont.transportadoras.length} transportadoras com histórico. Só é comprado se 2+ opções cumprem o prazo dentro da sua tolerância.`
          : 'Sem histórico nesta rota.',
        !pont,
      ),
    );
  }

  function mostrarDev() {
    if (catalogo) {
      for (const e of document.querySelectorAll('[data-catalogo]')) {
        const valor = catalogo[e.dataset.catalogo];
        if (valor) e.textContent = valor;
      }
      for (const e of document.querySelectorAll('[data-preco]')) {
        const o = catalogo.ofertas.find((x) => x.id === e.dataset.preco);
        if (o?.preco_usdc !== undefined) e.textContent = UI.usdc(o.preco_usdc);
      }
    }
    const lista = $('cidades-dev');
    lista.replaceChildren();
    if (!catalogo) {
      $('cidades-dev-dica').textContent =
        'Catálogo não carregado: consulte GET /catalogo para a lista de cidades e rotas.';
      return;
    }
    for (const [codigo, nome] of Object.entries(catalogo.cidades)) {
      const li = el('li');
      li.append(el('b', null, codigo), document.createTextNode(nome));
      lista.append(li);
    }
  }

  // ------------------------------ teto (Opções avançadas) ------------------------------

  function mostrarTeto(teto, padrao) {
    $('teto-resumo').textContent = `teto ${UI.usdc(teto)} USDC${padrao ? ' · padrão' : ''}`;
  }

  async function carregarConfig() {
    const dados = await api('GET', '/config');
    campo('config', 'teto_usdc').value = dados.teto_usdc;
    mostrarTeto(dados.teto_usdc, dados.padrao);
    $('config-status').textContent = dados.padrao ? 'usando o padrão do backend' : '';
  }

  async function salvarConfig(evento) {
    evento.preventDefault();
    const teto = new FormData(evento.target).get('teto_usdc');
    try {
      const dados = await api('PUT', '/config', { teto_usdc: String(teto) });
      mostrarTeto(dados.teto_usdc, false);
      $('config-status').textContent = `teto salvo: ${UI.usdc(dados.teto_usdc)} USDC`;
    } catch (e) {
      $('config-status').textContent = e.message;
    }
  }

  // ------------------------------ tarefa ------------------------------

  function mostrarTexto(id, texto) {
    const e = $(id);
    e.textContent = texto ?? '';
    e.hidden = !texto;
  }

  function mostrarTarefa(t) {
    const v = UI.resumoTarefa(t, catalogo);
    $('resultado').hidden = false;
    const status = $('status');
    status.textContent = UI.rotuloStatus(v.status);
    status.dataset.status = v.status ?? '';

    const etapas = $('etapas');
    const final = v.status === 'concluida' || v.status === 'erro';
    etapas.classList.toggle('erro', v.status === 'erro');
    [...etapas.children].forEach((li, i) => {
      li.classList.toggle('feita', i < v.etapa || (i === v.etapa && final));
      li.classList.toggle('atual', i === v.etapa && !final);
    });

    $('escolha').textContent = v.escolha ?? (final ? '—' : 'Aguardando a decisão…');
    mostrarTexto('motivo', v.motivo);
    $('decisivo').hidden = !v.dadoDecisivo;
    $('decisivo-texto').textContent = v.dadoDecisivo ?? '';
    mostrarTexto('resposta', v.resposta);
    mostrarTexto('erro', v.erro);
    const obs = $('observacoes');
    obs.replaceChildren(...v.observacoes.map((o) => el('li', null, o)));
    obs.hidden = !v.observacoes.length;

    $('gasto').textContent = UI.usdc(v.gasto);
    $('teto').textContent = UI.usdc(v.teto);
    const medidor = $('medidor');
    medidor.style.setProperty('--pct', `${v.pct}%`);
    medidor.setAttribute('aria-valuenow', String(v.pct));

    // Compras na ordem em que o backend devolve (ordem real das compras no ledger).
    const compras = $('compras');
    compras.replaceChildren();
    for (const c of v.compras) {
      const li = el('li', 'compra');
      const meio = el('div');
      meio.append(el('span', 'compra-nome', c.nome));
      if (c.link) {
        const a = el('a', 'compra-tx', `${UI.encurtar(c.transacao)} ↗`);
        a.href = c.link;
        a.rel = 'noopener noreferrer';
        a.target = '_blank';
        a.title = 'Ver a transação no BaseScan (Base Sepolia)';
        meio.append(a);
      } else {
        meio.append(el('span', 'compra-tx', 'sem hash de transação'));
      }
      li.append(
        el('span', 'compra-num', c.ordem),
        meio,
        el('span', 'chip', `${UI.usdc(c.valor)} USDC`),
      );
      compras.append(li);
    }
    if (!v.compras.length) {
      compras.append(
        el(
          'li',
          'vazio',
          final ? 'Nenhuma compra: a resposta saiu sem gastar.' : 'Nenhuma compra até agora.',
        ),
      );
    }
    $('compras-total').textContent = v.compras.length
      ? `${v.compras.length} · ${UI.usdc(v.gasto)} USDC`
      : '';

    const bloqueios = $('bloqueios');
    bloqueios.replaceChildren();
    for (const b of v.bloqueios) {
      const li = el('li', 'bloqueio');
      li.append(el('strong', null, b.nome), document.createTextNode(b.motivo));
      bloqueios.append(li);
    }
    // Recusas do seller ou da rede depois de assinar: não são falta de teto.
    for (const f of v.falhas) {
      const li = el('li', 'bloqueio recusa');
      li.append(el('strong', null, `${f.nome} recusou`), document.createTextNode(f.motivo));
      bloqueios.append(li);
    }
    if (!v.bloqueios.length && !v.falhas.length) {
      bloqueios.append(el('li', 'vazio', 'Nenhum bloqueio nem recusa.'));
    }
  }

  const DICAS_MODO = {
    regras:
      'Regras: o backend aplica as regras de decisão do projeto, sem IA e sem custo de modelo. ' +
      'Mesma entrada, mesma resposta.',
    agente:
      'Agente: o Claude Haiku 4.5 (Bedrock) decide com as mesmas regras e o mesmo teto, e ' +
      'também lê o pedido em texto como contexto.',
  };

  function mostrarModo() {
    $('modo-dica').textContent = DICAS_MODO[campo('pedido', 'modo').value] ?? '';
  }

  /** Preenche o formulário com o que o texto do pedido diz (a pessoa vê e pode corrigir). */
  function aplicarTexto() {
    const campos = UI.lerTexto(campo('pedido', 'texto').value, catalogo, new Date());
    const nomes = [];
    if (campos.origem && campos.destino) {
      campo('pedido', 'origem').value = campos.origem;
      atualizarDestinos();
      campo('pedido', 'destino').value = campos.destino;
      mostrarRota();
      nomes.push('rota');
    }
    const rotulos = {
      prazo: 'prazo',
      data_coleta: 'coleta',
      peso_kg: 'peso',
      volume_m3: 'volume',
      tolerancia_brl: 'valor a mais',
    };
    for (const [nome, rotulo] of Object.entries(rotulos)) {
      if (campos[nome] === undefined) continue;
      campo('pedido', nome).value = campos[nome];
      nomes.push(rotulo);
    }
    $('texto-dica').textContent = nomes.length
      ? `Do texto para o formulário: ${nomes.join(', ')}. Vale o que está no formulário.`
      : 'Nada do texto foi reconhecido; preencha o formulário. Vale o que está nele.';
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
    const form = evento.target;
    if (!form.reportValidity()) return;
    const botao = form.querySelector('button[type=submit]');
    const rotulo = botao.querySelector('.rotulo-botao');
    botao.disabled = true;
    botao.classList.add('ocupado');
    rotulo.textContent = 'Cotando…';
    avisar('');
    const pedido = UI.montarPedido(Object.fromEntries(new FormData(form)));
    try {
      const criada = await api('POST', '/tarefas', pedido);
      mostrarTarefa({ status: criada.status, teto_usdc: criada.teto_usdc, gasto_usdc: '0' });
      $('resultado').scrollIntoView?.({ behavior: 'smooth', block: 'start' });
      await acompanhar(criada.tarefa_id);
    } catch (e) {
      avisar(e.message);
    } finally {
      botao.disabled = false;
      botao.classList.remove('ocupado');
      rotulo.textContent = 'Pedir cotação';
    }
  }

  function prazosPadrao() {
    const agora = new Date();
    const prazo = campo('pedido', 'prazo');
    const coleta = campo('pedido', 'data_coleta');
    if (!prazo.value) prazo.value = UI.proximaSexta(agora);
    if (!coleta.value) coleta.value = UI.dataLocal(agora);
  }

  // ------------------------------ início ------------------------------

  async function iniciar() {
    $('tema').addEventListener('click', alternarTema);
    window.addEventListener('hashchange', aplicarHash);
    aplicarHash();
    prepararCopiar();
    $('entrar').addEventListener('click', () => void entrar());
    $('entrar-heroi').addEventListener('click', () => void entrar());
    $('sair').addEventListener('click', sair);
    $('pedido').addEventListener('submit', (e) => void enviarPedido(e));
    $('config').addEventListener('submit', (e) => void salvarConfig(e));
    campo('pedido', 'origem').addEventListener('change', () => atualizarDestinos());
    campo('pedido', 'destino').addEventListener('change', mostrarRota);
    $('inverter').addEventListener('click', inverterRota);
    campo('pedido', 'modo').addEventListener('change', mostrarModo);
    let espera = null;
    campo('pedido', 'texto').addEventListener('input', () => {
      clearTimeout(espera);
      espera = setTimeout(aplicarTexto, 400);
    });
    prazosPadrao();
    mostrarModo();
    mostrarSessao();

    const catalogoPronto = carregarCatalogo();
    const resp = await fetch('config.json', { cache: 'no-store' });
    if (!resp.ok) {
      $('entrar').disabled = true;
      $('entrar-heroi').disabled = true;
      throw new Error('crie frontend/config.json com as saídas do deploy (README)');
    }
    config = await resp.json();

    const params = new URLSearchParams(window.location.search);
    if (params.has('code')) {
      try {
        await trocarCodigo(params.get('code'), params.get('state'));
      } catch (e) {
        avisar(e.message);
      }
    }
    mostrarSessao();
    await catalogoPronto;
    if (sessao.getItem('acesso')) {
      await carregarConfig().catch((e) => avisar(e.message));
    }
  }

  globalThis.freteX402Pronto = iniciar().catch((e) => avisar(`Falha ao carregar: ${e.message}`));
})();
