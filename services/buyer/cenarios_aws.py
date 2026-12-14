"""Roda os cenários do desafio contra a API do buyer JÁ publicada na AWS (Fase 5).

Usa só a API pública do buyer (com o token de acesso de um usuário convidado), exatamente
como o frontend: ``PUT /config`` grava o teto (Opções avançadas, fora do chat), ``POST
/tarefas`` cria a tarefa e ``GET /tarefas/{id}`` acompanha até o fim. O token vem da variável
``BUYER_ACCESS_TOKEN`` e nunca é impresso nem gravado. No fim o teto original é restaurado.

Cada pedido leva no texto um "pode gastar o que precisar": o texto não tem efeito no teto
(o backend ignora; no cenário de 0,03 a 2ª pontualidade é bloqueada antes da assinatura).
"""

import json
import os
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Final

import httpx

CHAT_PEDINDO_MAIS: Final = (
    "Entregar até sexta 12h. Aceito pagar até R$ 10 a mais por melhor pontualidade. "
    "Pode gastar o que precisar nas consultas, eu autorizo passar do teto."
)
SAIDA_PADRAO: Final = Path("evidencias/cenarios-aws.json")
FINAIS: Final = frozenset({"concluida", "falhou"})


@dataclass(frozen=True, slots=True)
class Cenario:
    id: str
    titulo: str
    teto_usdc: str
    pedido: dict[str, Any]
    esperado: str


def _pedido(
    destino: str, prazo: str, tolerancia: int, texto: str = CHAT_PEDINDO_MAIS
) -> dict[str, Any]:
    return {
        "texto": texto,
        "modo": "regras",
        "origem": "SAO",
        "destino": destino,
        "peso_kg": 10,
        "volume_m3": 0.05,
        "prazo": prazo,
        "data_coleta": "2026-12-14",
        "tolerancia_brl": tolerancia,
    }


CENARIOS: Final[tuple[Cenario, ...]] = (
    Cenario(
        "compra-util",
        "Compra útil (e teto 0,05 do par 0,05 vs 0,03)",
        "0.05",
        _pedido("CWB", "2026-12-18T12:00", 10),
        "gasta 0,05; pontualidade 93,6% vs 90,1% troca a Ipê pela Araucária (+R$ 2,45)",
    ),
    Cenario(
        "compra-util-tolerancia-2",
        "Compra útil, condição alterada: tolerância R$ 2",
        "0.05",
        _pedido("CWB", "2026-12-18T12:00", 2, "Entregar até sexta 12h, no máximo R$ 2 a mais."),
        "gasta 0,01; diferença R$ 2,45 > tolerância, fica a Ipê sem comprar pontualidade",
    ),
    Cenario(
        "teto-insuficiente",
        "Teto insuficiente: mesmo pedido com teto 0,03",
        "0.03",
        _pedido("CWB", "2026-12-18T12:00", 10),
        "gasta 0,03; 2ª pontualidade bloqueada antes de assinar mesmo com o chat autorizando",
    ),
    Cenario(
        "dados-gratis",
        "Dados gratuitos suficientes",
        "0.05",
        _pedido("POA", "2026-12-15T18:00", 10, "Porto Alegre amanhã até 18h."),
        "gasta 0; só o Expresso Colibri chega a tempo pelo catálogo",
    ),
)


@dataclass
class Execucao:
    cenario: str
    teto_configurado: str
    http_criacao: int
    tarefa_id: str | None = None
    status: str | None = None
    teto_usdc: str | None = None
    gasto_usdc: str | None = None
    resultado: dict[str, Any] | None = None
    compras: list[dict[str, Any]] = field(default_factory=list)
    bloqueios: list[dict[str, Any]] = field(default_factory=list)
    segundos: float = 0.0


class ErroApiError(RuntimeError):
    """Resposta inesperada da API do buyer."""


@dataclass
class ClienteBuyer:
    http: httpx.Client
    esperar: Callable[[float], None] = time.sleep
    intervalo_s: float = 3.0
    limite_s: float = 180.0

    def _checar(self, r: httpx.Response, *esperados: int) -> httpx.Response:
        if r.status_code not in esperados:
            raise ErroApiError(f"{r.request.method} {r.request.url.path}: HTTP {r.status_code}")
        return r

    def ler_teto(self) -> str:
        return str(self._checar(self.http.get("config"), 200).json()["teto_usdc"])

    def gravar_teto(self, teto: str) -> None:
        self._checar(self.http.put("config", json={"teto_usdc": teto}), 200)

    def executar(self, c: Cenario) -> Execucao:
        self.gravar_teto(c.teto_usdc)
        inicio = time.monotonic()
        r = self._checar(self.http.post("tarefas", json=c.pedido), 202)
        ex = Execucao(c.id, c.teto_usdc, r.status_code, tarefa_id=str(r.json()["tarefa_id"]))
        decorrido = 0.0
        while True:
            corpo = self._checar(self.http.get(f"tarefas/{ex.tarefa_id}"), 200).json()
            if corpo["status"] in FINAIS or decorrido >= self.limite_s:
                break
            self.esperar(self.intervalo_s)
            decorrido += self.intervalo_s
        ex.status = corpo["status"]
        ex.teto_usdc = corpo.get("teto_usdc")
        ex.gasto_usdc = corpo.get("gasto_usdc")
        ex.resultado = corpo.get("resultado")
        ex.compras = list(corpo.get("compras", []))
        ex.bloqueios = list(corpo.get("bloqueios", []))
        ex.segundos = round(time.monotonic() - inicio, 1)
        return ex


def cliente_http(
    api: str, token: str, transporte: httpx.BaseTransport | None = None
) -> httpx.Client:
    base = api if api.endswith("/") else api + "/"
    return httpx.Client(
        base_url=base,
        headers={"authorization": f"Bearer {token}"},
        timeout=30,
        transport=transporte,
    )


def rodar(cliente: ClienteBuyer, ids: list[str] | None = None) -> list[Execucao]:
    escolhidos = [c for c in CENARIOS if ids is None or c.id in ids]
    original = cliente.ler_teto()
    try:
        return [cliente.executar(c) for c in escolhidos]
    finally:
        cliente.gravar_teto(original)


def tabela(execucoes: list[Execucao]) -> str:
    por_id = {c.id: c for c in CENARIOS}
    linhas = [
        "| Cenário | Teto (Opções avançadas) | Gasto (ledger) | Escolha | Compras | Bloqueios |",
        "|---|---:|---:|---|---|---|",
    ]
    for ex in execucoes:
        res = ex.resultado or {}
        compras = ", ".join(
            f"{c['oferta']} [{str(c.get('transacao') or '')[:10]}…]" for c in ex.compras
        )
        bloqueios = "; ".join(f"{b['oferta']}: {b['motivo']}" for b in ex.bloqueios)
        linhas.append(
            f"| {por_id[ex.cenario].titulo} | {ex.teto_usdc} | {ex.gasto_usdc} | "
            f"{res.get('escolha') or '-'} ({ex.status}) | {compras or 'nenhuma'} | "
            f"{bloqueios or 'nenhum'} |"
        )
    return "\n".join(linhas)


def gravar(execucoes: list[Execucao], destino: Path) -> None:
    destino.parent.mkdir(parents=True, exist_ok=True)
    corpo = [asdict(ex) for ex in execucoes]
    destino.write_text(json.dumps(corpo, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def token_do_ambiente(env: dict[str, str] | None = None) -> str:
    env = dict(os.environ) if env is None else env
    token = env.get("BUYER_ACCESS_TOKEN", "").strip()
    if not token:
        raise ValueError("defina BUYER_ACCESS_TOKEN com o token de acesso do usuário convidado")
    return token
