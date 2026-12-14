// Aplica o tema salvo ANTES de pintar a página (sem piscar). Sem escolha salva, segue o sistema.
'use strict';

(function () {
  try {
    const salvo = window.localStorage.getItem('tema');
    if (salvo === 'claro' || salvo === 'escuro') document.documentElement.dataset.tema = salvo;
  } catch {
    // localStorage bloqueado: fica o tema do sistema.
  }
})();
