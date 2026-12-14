// Mapa do Brasil em SVG para as cidades e rotas do catálogo do seller. Script clássico, sem
// dependências: tudo é criado com createElementNS (nunca HTML a partir de dados).
// Contorno: Natural Earth (domínio público), simplificado e projetado (equirretangular com
// correção de cos 15°) num viewBox de 392 x 400. As cidades e rotas vêm do catálogo; aqui só
// ficam as posições no mapa. Uma cidade nova sem posição aparece no formulário, não no mapa.
'use strict';

(function (raiz) {
  const NS = 'http://www.w3.org/2000/svg';
  const VIEWBOX = '0 0 392 400';
  const CONTORNO =
    'M163.0 360.2 L175.9 346.5 L186.8 336.8 L193.3 332.7 L201.4 327.2 L201.6 319.2' +
    ' L196.8 313.5 L192.0 315.4 L193.9 309.6 L195.2 303.7 L195.2 298.2 L191.7 296.4' +
    ' L188.1 298.0 L184.5 297.6 L183.4 293.7 L182.5 284.6 L180.6 281.6 L174.1 278.9' +
    ' L170.2 280.8 L160.0 278.9 L160.6 265.3 L157.8 259.8 L160.8 257.7 L159.9 252.0' +
    ' L162.5 247.6 L164.2 239.7 L161.9 233.5 L156.7 230.7 L155.6 226.8 L157.0 221.0' +
    ' L138.5 220.6 L134.8 208.9 L137.6 208.8 L137.5 204.5 L135.6 201.5 L135.2 195.8' +
    ' L129.6 192.8 L123.5 192.9 L119.5 190.0 L113.0 188.0 L109.2 184.3 L98.4 182.6' +
    ' L87.9 173.7 L88.7 167.0 L87.5 163.1 L88.5 155.6 L75.9 157.3 L70.8 161.1 L62.3 165.1' +
    ' L60.2 168.1 L55.2 168.4 L48.0 167.5 L42.6 169.2 L38.2 168.1 L38.8 152.9 L30.9 158.8' +
    ' L22.4 158.5 L18.7 153.2 L12.3 152.6 L14.3 148.3 L9.0 142.2 L5.0 133.2 L7.5 131.4' +
    ' L7.5 127.2 L13.3 124.3 L12.4 118.9 L14.8 115.4 L15.5 110.7 L26.6 103.9 L34.5 102.0' +
    ' L35.8 100.5 L44.5 101.0 L48.8 73.6 L49.1 69.2 L47.6 63.5 L43.3 59.9 L43.3 52.6' +
    ' L48.8 50.9 L50.7 52.0 L51.0 48.1 L45.4 47.1 L45.2 40.9 L64.1 41.1 L67.2 37.6 L69.9 40.8' +
    ' L71.8 46.7 L73.6 45.5 L79.0 50.8 L86.5 50.1 L88.3 47.0 L95.5 44.7 L99.5 43.1' +
    ' L100.6 38.8 L107.5 36.0 L107.0 33.9 L98.8 33.0 L97.5 26.7 L97.9 20.0 L93.5 17.4' +
    ' L95.3 16.5 L102.5 17.8 L110.2 20.3 L113.0 17.9 L119.9 16.4 L130.7 12.6 L134.3 8.8' +
    ' L133.0 6.0 L138.0 5.6 L140.2 7.9 L139.0 12.3 L142.3 13.8 L144.5 18.4 L141.8 21.9' +
    ' L140.3 30.4 L142.8 35.5 L143.5 40.1 L149.4 44.8 L154.2 45.3 L155.2 43.4 L158.3 42.9' +
    ' L162.7 41.2 L165.8 38.5 L171.1 39.4 L173.5 39.0 L178.7 39.8 L179.6 37.8 L178.0 35.8' +
    ' L179.0 32.9 L182.9 33.8 L187.4 32.8 L192.9 34.9 L197.2 36.9 L200.2 34.2 L202.3 34.7' +
    ' L203.6 37.5 L208.3 36.8 L212.0 33.0 L214.9 25.6 L220.6 16.4 L223.9 16.0 L226.3 21.5' +
    ' L231.7 39.0 L236.9 40.6 L237.2 47.5 L229.9 55.8 L232.9 58.8 L250.0 60.4 L250.3 70.4' +
    ' L257.7 63.8 L269.8 67.4 L285.9 73.5 L290.6 79.4 L289.0 84.9 L300.2 81.8 L319.0 87.1' +
    ' L333.5 86.7 L347.7 95.0 L360.1 106.2 L367.5 109.1 L375.8 109.5 L379.3 112.6' +
    ' L382.5 125.4 L384.1 131.4 L380.3 148.0 L375.4 154.5 L361.8 168.4 L355.6 179.7' +
    ' L348.5 188.4 L346.1 188.6 L343.4 195.9 L344.0 214.7 L341.3 230.1 L340.3 236.7' +
    ' L337.3 240.6 L335.6 254.0 L325.8 267.0 L324.1 277.4 L316.3 281.7 L314.0 287.7' +
    ' L303.5 287.7 L288.3 291.5 L281.5 296.0 L270.7 298.9 L259.4 306.9 L251.2 316.8' +
    ' L249.8 324.2 L251.4 329.8 L249.6 339.9 L247.4 344.7 L240.6 350.2 L229.9 367.8' +
    ' L221.4 375.8 L214.9 380.5 L210.5 390.0 L204.1 395.7 L201.4 390.0 L205.6 385.3' +
    ' L200.1 378.5 L192.5 372.9 L182.5 366.5 L179.0 366.8 L169.3 359.1 L163.0 360.2Z';

  /** Posição no viewBox e lado do rótulo (para não encavalar no Sudeste). */
  const POSICOES = {
    SAO: { x: 269.2, y: 293.5, lado: 'esquerda' },
    RIO: { x: 302.6, y: 287.1, lado: 'direita' },
    BHZ: { x: 295.2, y: 257.2, lado: 'direita' },
    CWB: { x: 243.7, y: 312.3, lado: 'esquerda' },
    POA: { x: 224.8, y: 358.3, lado: 'esquerda' },
    REC: { x: 382.7, y: 138.5, lado: 'acima' },
    MAO: { x: 139.9, y: 89.2, lado: 'acima' },
    FOR: { x: 347.5, y: 95.3, lado: 'acima' },
    SSA: { x: 347.7, y: 187.7, lado: 'direita' },
    BSB: { x: 257.1, y: 215.9, lado: 'esquerda' },
    FLN: { x: 250.7, y: 333.9, lado: 'esquerda' },
  };

  function posicao(codigo) {
    return POSICOES[codigo] ?? null;
  }

  /** Curva suave de A para B, sempre arqueada à esquerda do sentido (ida e volta não se sobrepõem). */
  function curva(a, b) {
    const dx = b.x - a.x;
    const dy = b.y - a.y;
    const mx = (a.x + b.x) / 2 + dy * 0.18;
    const my = (a.y + b.y) / 2 - dx * 0.18;
    const f = (n) => Math.round(n * 10) / 10;
    return `M${f(a.x)} ${f(a.y)} Q${f(mx)} ${f(my)} ${f(b.x)} ${f(b.y)}`;
  }

  /**
   * O que desenhar: rotas do catálogo com posição conhecida, marcando a selecionada e as que
   * saem da origem escolhida; cidades marcadas como origem/destino.
   */
  function cena(cat, selecao = {}) {
    const { origem, destino } = selecao;
    const rotas = cat.rotas
      .filter((r) => posicao(r.origem) && posicao(r.destino))
      .map((r) => ({
        id: r.id,
        d: curva(posicao(r.origem), posicao(r.destino)),
        estado:
          r.origem === origem && r.destino === destino
            ? 'selecionada'
            : r.origem === origem
              ? 'disponivel'
              : 'normal',
      }))
      // A selecionada por último, para ficar por cima.
      .sort((a, b) => (a.estado === 'selecionada') - (b.estado === 'selecionada'));
    const cidades = Object.keys(cat.cidades)
      .filter((c) => posicao(c))
      .map((c) => ({
        codigo: c,
        nome: cat.cidades[c],
        ...posicao(c),
        estado: c === origem ? 'origem' : c === destino ? 'destino' : 'normal',
      }));
    return { rotas, cidades };
  }

  function no(tag, atributos = {}) {
    const e = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(atributos)) e.setAttribute(k, String(v));
    return e;
  }

  function rotulo(c) {
    const dist = c.estado === 'normal' ? 7 : 10;
    const [dx, dy, ancora] = {
      esquerda: [-dist, 4, 'end'],
      direita: [dist, 4, 'start'],
      acima: [0, -dist, 'middle'],
    }[c.lado];
    const t = no('text', { x: c.x + dx, y: c.y + dy, 'text-anchor': ancora, class: 'mapa-rotulo' });
    t.textContent = c.codigo;
    return t;
  }

  /** Redesenha o mapa no `<svg>` dado. Sem catálogo, mostra só o contorno. */
  function desenhar(svg, cat, selecao = {}) {
    svg.setAttribute('viewBox', VIEWBOX);
    svg.replaceChildren(no('path', { d: CONTORNO, class: 'mapa-pais' }));
    if (!cat) return;
    const { rotas, cidades } = cena(cat, selecao);
    const gRotas = no('g', { class: 'mapa-rotas' });
    for (const r of rotas) {
      const p = no('path', { d: r.d, class: `mapa-rota ${r.estado}`, 'data-rota': r.id });
      gRotas.append(p);
    }
    const gCidades = no('g', { class: 'mapa-cidades' });
    for (const c of cidades) {
      const g = no('g', { class: `mapa-cidade ${c.estado}`, 'data-cidade': c.codigo });
      const titulo = no('title');
      titulo.textContent = `${c.nome} (${c.codigo})`;
      g.append(
        titulo,
        no('circle', { cx: c.x, cy: c.y, r: c.estado === 'normal' ? 4 : 6.5 }),
        rotulo(c),
      );
      gCidades.append(g);
    }
    svg.append(gRotas, gCidades);
    const { origem, destino } = selecao;
    svg.setAttribute(
      'aria-label',
      origem && destino
        ? `Mapa do Brasil com ${cidades.length} cidades; rota selecionada ${cat.cidades[origem] ?? origem} → ${cat.cidades[destino] ?? destino}`
        : `Mapa do Brasil com ${cidades.length} cidades e ${rotas.length} rotas do catálogo`,
    );
  }

  raiz.MapaBrasil = { posicao, curva, cena, desenhar };
})(globalThis);
