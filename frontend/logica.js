// Regras puras do frontend (sem DOM): catálogo do seller, rotas, formatação e o resumo de uma
// tarefa. Script clássico (não módulo ES) para o `python -m http.server` servir sem depender do
// tipo MIME que o sistema dá a .js/.mjs; expõe `globalThis.LogisticaUI` para o app.js e os testes.
'use strict';

(function (raiz) {
  const EXPLORADOR = 'https://sepolia.basescan.org/tx/';
  const TX = /^0x[0-9a-fA-F]{64}$/;
  const CODIGO = /^[A-Z]{3}$/;
  const OFERTAS_CONHECIDAS = ['rede-economica', 'rede-expressa', 'historico-pontualidade'];

  /** Confere o formato mínimo do `/catalogo` e devolve só o que o site usa. */
  function lerCatalogo(bruto) {
    if (!bruto || typeof bruto !== 'object') throw new Error('catálogo vazio');
    const { cidades, rotas, ofertas } = bruto;
    if (!cidades || typeof cidades !== 'object' || !Array.isArray(rotas)) {
      throw new Error('catálogo sem cidades ou rotas');
    }
    const nomes = {};
    for (const [codigo, nome] of Object.entries(cidades)) {
      if (CODIGO.test(codigo) && typeof nome === 'string') nomes[codigo] = nome;
    }
    const validas = rotas.filter(
      (r) => r && nomes[r.origem] !== undefined && nomes[r.destino] !== undefined,
    );
    if (!validas.length) throw new Error('catálogo sem rotas atendidas');
    return {
      rede: String(bruto.rede ?? ''),
      ativo: String(bruto.ativo ?? ''),
      payTo: String(bruto.pay_to ?? ''),
      cidades: nomes,
      rotas: validas.map((r) => ({
        id: `${r.origem}-${r.destino}`,
        origem: r.origem,
        destino: r.destino,
        distanciaKm: Number(r.distancia_km) || 0,
      })),
      ofertas: Array.isArray(ofertas) ? ofertas.filter((o) => o && typeof o.id === 'string') : [],
    };
  }

  /** Cidades que são origem de alguma rota, na ordem do catálogo. */
  function origens(cat) {
    const com = new Set(cat.rotas.map((r) => r.origem));
    return Object.keys(cat.cidades).filter((c) => com.has(c));
  }

  /** Destinos atendidos a partir de uma origem (a rota tem sentido: REC→FOR ≠ FOR→REC). */
  function destinos(cat, origem) {
    const com = new Set(cat.rotas.filter((r) => r.origem === origem).map((r) => r.destino));
    return Object.keys(cat.cidades).filter((c) => com.has(c));
  }

  function rotuloCidade(cat, codigo) {
    const nome = cat.cidades[codigo];
    return nome ? `${nome} (${codigo})` : codigo;
  }

  function oferta(cat, id) {
    return cat.ofertas.find((o) => o.id === id) ?? null;
  }

  function nomeOferta(cat, id) {
    return oferta(cat, id)?.fornecedor ?? id;
  }

  function cobertura(cat, idOferta, idRota) {
    const lista = oferta(cat, idOferta)?.cobertura;
    if (!Array.isArray(lista)) return null;
    return lista.find((c) => c && c.rota === idRota) ?? null;
  }

  /** Tudo o que o catálogo GRÁTIS diz sobre uma rota, antes de qualquer compra. */
  function resumoRota(cat, origem, destino) {
    const rota = cat.rotas.find((r) => r.origem === origem && r.destino === destino);
    if (!rota) return null;
    const precos = {};
    for (const id of OFERTAS_CONHECIDAS) {
      const o = oferta(cat, id);
      if (o?.preco_usdc !== undefined) precos[id] = String(o.preco_usdc);
    }
    return {
      ...rota,
      economica: cobertura(cat, 'rede-economica', rota.id),
      expressa: cobertura(cat, 'rede-expressa', rota.id),
      pontualidade: cobertura(cat, 'historico-pontualidade', rota.id),
      precos,
    };
  }

  /** Números da abertura, todos tirados do catálogo. */
  function numeros(cat) {
    const precos = cat.ofertas.map((o) => Number(o.preco_usdc)).filter((n) => n > 0);
    return {
      precoMin: precos.length ? String(Math.min(...precos)) : null,
      cidades: Object.keys(cat.cidades).length,
      rotas: cat.rotas.length,
    };
  }

  /** "0.03" → "0,03" (preço de consulta em USDC de teste; nunca misturar com R$). */
  function usdc(valor) {
    if (valor === undefined || valor === null || valor === '') return '—';
    return String(valor).replace('.', ',');
  }

  function linkTx(tx) {
    return typeof tx === 'string' && TX.test(tx) ? EXPLORADOR + tx : null;
  }

  function encurtar(tx) {
    return typeof tx === 'string' && tx.length > 14 ? `${tx.slice(0, 8)}…${tx.slice(-6)}` : tx;
  }

  /** Percentual do teto já gasto, de 0 a 100 (teto 0 = compras desativadas). */
  function percentual(gasto, teto) {
    const g = Number(gasto);
    const t = Number(teto);
    if (!Number.isFinite(g) || !Number.isFinite(t) || t <= 0) return 0;
    return Math.max(0, Math.min(100, Math.round((g / t) * 100)));
  }

  /** Posição no indicador de etapas: 0 enviada, 1 executando, 2 concluída/erro. */
  function etapa(status) {
    switch (status) {
      case 'executando':
        return 1;
      case 'concluida':
      case 'erro':
        return 2;
      default:
        return 0;
    }
  }

  const STATUS = {
    pendente: 'Na fila',
    executando: 'Executando',
    concluida: 'Concluída',
    erro: 'Erro',
  };

  function rotuloStatus(status) {
    return STATUS[status] ?? String(status ?? '');
  }

  /**
   * O que mostrar de uma tarefa. As compras ficam na ORDEM em que o backend devolve (ordem
   * em que aconteceram no ledger); o frontend nunca reordena.
   */
  function resumoTarefa(t, cat) {
    const r = t.resultado ?? {};
    const concluida = t.status === 'concluida';
    return {
      status: t.status,
      etapa: etapa(t.status),
      escolha: r.escolha ?? (concluida && !r.resposta ? 'Nenhuma transportadora escolhida' : null),
      motivo: r.motivo ?? null,
      dadoDecisivo: r.dado_decisivo ?? (r.motivo ? 'Nenhum' : null),
      resposta: limparMarkdown(r.resposta),
      erro: r.erro ?? null,
      observacoes: Array.isArray(r.observacoes) ? r.observacoes.map(String) : [],
      gasto: String(t.gasto_usdc ?? '0'),
      teto: String(t.teto_usdc ?? '0'),
      reservado: String(t.reservado_usdc ?? '0'),
      pct: percentual(t.gasto_usdc, t.teto_usdc),
      compras: (t.compras ?? []).map((c, i) => ({
        ordem: i + 1,
        oferta: c.oferta,
        nome: cat ? nomeOferta(cat, c.oferta) : c.oferta,
        valor: String(c.valor_usdc),
        transacao: c.transacao ?? null,
        link: linkTx(c.transacao),
      })),
      falhas: (r.falhas ?? []).map((f) => ({
        oferta: f.oferta,
        nome: cat ? nomeOferta(cat, f.oferta) : f.oferta,
        motivo: f.motivo,
      })),
      bloqueios: (t.bloqueios ?? []).map((b) => ({
        oferta: b.oferta,
        nome: cat ? nomeOferta(cat, b.oferta) : b.oferta,
        motivo: b.motivo,
      })),
    };
  }

  /** Corpo do `POST /tarefas`. Nunca leva teto, valor nem destinatário: isso é do backend. */
  function montarPedido(campos) {
    const pedido = {
      texto: String(campos.texto ?? ''),
      modo: campos.modo === 'agente' ? 'agente' : 'regras',
      origem: campos.origem,
      destino: campos.destino,
      peso_kg: String(campos.peso_kg),
      volume_m3: String(campos.volume_m3),
      prazo: campos.prazo,
      tolerancia_brl: String(campos.tolerancia_brl || '0'),
    };
    if (campos.data_coleta) pedido.data_coleta = campos.data_coleta;
    return pedido;
  }

  /** URL do login hospedado do Cognito (código de autorização + PKCE S256). */
  function urlLogin(config, estado, desafio) {
    const url = new URL('/oauth2/authorize', config.cognitoDominio);
    url.search = new URLSearchParams({
      response_type: 'code',
      client_id: config.clientId,
      redirect_uri: config.redirectUri,
      scope: 'openid email',
      state: estado,
      code_challenge_method: 'S256',
      code_challenge: desafio,
      // Login gerenciado do Cognito em português (o estilo vem do CDK, login-editorial.ts).
      lang: 'pt-BR',
    }).toString();
    return url.toString();
  }

  function doisDigitos(n) {
    return String(n).padStart(2, '0');
  }

  /** Data local no formato do `<input type=date>` (AAAA-MM-DD). */
  function dataLocal(d) {
    return `${d.getFullYear()}-${doisDigitos(d.getMonth() + 1)}-${doisDigitos(d.getDate())}`;
  }

  /** Próxima sexta-feira às 12h (sempre depois de hoje), para o `<input type=datetime-local>`. */
  function proximaSexta(agora) {
    const d = new Date(agora.getFullYear(), agora.getMonth(), agora.getDate());
    const dias = (5 - d.getDay() + 7) % 7 || 7;
    d.setDate(d.getDate() + dias);
    return `${dataLocal(d)}T12:00`;
  }

  const DIAS_SEMANA = {
    domingo: 0,
    segunda: 1,
    terca: 2,
    quarta: 3,
    quinta: 4,
    sexta: 5,
    sabado: 6,
  };

  function semAcento(texto) {
    return texto.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();
  }

  function numero(texto) {
    return texto.replace(',', '.');
  }

  /** Hora de um trecho como "12h", "às 9h30", "18:00"; sem hora, `padrao`. */
  function hora(trecho, padrao) {
    const m = /(?:^|\s)(?:as\s+)?(\d{1,2})(?:h(\d{2})?|:(\d{2}))/.exec(trecho ?? '');
    if (!m) return padrao;
    const h = Number(m[1]);
    const min = Number(m[2] ?? m[3] ?? 0);
    if (h > 23 || min > 59) return padrao;
    return `${doisDigitos(h)}:${doisDigitos(min)}`;
  }

  /** "30/12", "30/12/2026" → data local; sem ano, a próxima ocorrência a partir de hoje. */
  function dataDoTexto(dia, mes, ano, agora) {
    const hoje = new Date(agora.getFullYear(), agora.getMonth(), agora.getDate());
    let d = new Date(ano ? Number(ano) : hoje.getFullYear(), Number(mes) - 1, Number(dia));
    if (d.getMonth() !== Number(mes) - 1) return null;
    if (!ano && d < hoje) d = new Date(d.getFullYear() + 1, d.getMonth(), d.getDate());
    return d;
  }

  /**
   * Lê o pedido em texto e devolve os campos do formulário que reconheceu.
   *
   * Determinístico e só no navegador: o resultado vai para o formulário, que a pessoa vê e
   * pode corrigir antes de enviar. O que o backend recebe é sempre o formulário.
   */
  function lerTexto(texto, cat, agora) {
    const t = semAcento(String(texto ?? ''));
    const campos = {};

    const prazo = /ate\s+(?:o\s+dia\s+|dia\s+)?(\d{1,2})\/(\d{1,2})(?:\/(\d{4}))?([^,.;]*)/.exec(t);
    if (prazo) {
      const d = dataDoTexto(prazo[1], prazo[2], prazo[3], agora);
      if (d) campos.prazo = `${dataLocal(d)}T${hora(prazo[4], '18:00')}`;
    } else {
      const dia =
        /ate\s+(?:a\s+|o\s+)?(domingo|segunda|terca|quarta|quinta|sexta|sabado)([^,.;]*)/.exec(t);
      if (dia) {
        const d = new Date(agora.getFullYear(), agora.getMonth(), agora.getDate());
        d.setDate(d.getDate() + ((DIAS_SEMANA[dia[1]] - d.getDay() + 7) % 7 || 7));
        campos.prazo = `${dataLocal(d)}T${hora(dia[2], '18:00')}`;
      }
    }

    const coleta = /coleta\s+(?:em\s+|dia\s+|no\s+dia\s+)?(\d{1,2})\/(\d{1,2})(?:\/(\d{4}))?/.exec(
      t,
    );
    if (coleta) {
      const d = dataDoTexto(coleta[1], coleta[2], coleta[3], agora);
      if (d) campos.data_coleta = dataLocal(d);
    }

    const tolerancia = /r\$\s*(\d+(?:[.,]\d+)?)\s*(?:reais\s+)?a\s+mais/.exec(t);
    if (tolerancia) campos.tolerancia_brl = numero(tolerancia[1]);
    const peso = /(\d+(?:[.,]\d+)?)\s*(?:kg|quilos?)\b/.exec(t);
    if (peso) campos.peso_kg = numero(peso[1]);
    const volume = /(\d+(?:[.,]\d+)?)\s*(?:m3|m³|metros? cubicos?)/.exec(t);
    if (volume) campos.volume_m3 = numero(volume[1]);

    if (cat) {
      // Cidades na ordem em que aparecem no texto (nome sem a UF, ou o código).
      const achadas = [];
      for (const [codigo, rotulo] of Object.entries(cat.cidades)) {
        const nome = semAcento(String(rotulo).split('/')[0]);
        const i = [
          t.indexOf(nome),
          new RegExp(`\\b${codigo.toLowerCase()}\\b`).exec(t)?.index ?? -1,
        ]
          .filter((n) => n >= 0)
          .sort((a, b) => a - b)[0];
        if (i !== undefined) achadas.push({ codigo, i });
      }
      achadas.sort((a, b) => a.i - b.i);
      if (achadas.length >= 2) {
        const [o, d] = achadas;
        if (cat.rotas.some((r) => r.origem === o.codigo && r.destino === d.codigo)) {
          campos.origem = o.codigo;
          campos.destino = d.codigo;
        }
      }
    }
    return campos;
  }

  /** Tira a marcação de markdown que o modelo às vezes manda (negrito, títulos, listas). */
  function limparMarkdown(texto) {
    if (texto === null || texto === undefined) return null;
    return String(texto)
      .split('\n')
      .map((l) =>
        l
          .replace(/\*\*|__|`/g, '')
          .replace(/^\s*(#{1,6}\s+|[-*•]\s+)/, '')
          .trim(),
      )
      .join('\n')
      .replace(/\n{3,}/g, '\n\n')
      .trim();
  }

  /** Painel a mostrar para o hash da URL: `#dev…` é a documentação, o resto é a cotação. */
  function painelDoHash(hash) {
    return /^#dev(?:-|$)/.test(hash ?? '') ? 'dev' : 'cotar';
  }

  const api = {
    lerCatalogo,
    origens,
    destinos,
    rotuloCidade,
    nomeOferta,
    resumoRota,
    numeros,
    usdc,
    linkTx,
    encurtar,
    percentual,
    etapa,
    rotuloStatus,
    resumoTarefa,
    montarPedido,
    urlLogin,
    dataLocal,
    proximaSexta,
    painelDoHash,
    lerTexto,
    limparMarkdown,
  };
  raiz.LogisticaUI = api;
})(globalThis);
