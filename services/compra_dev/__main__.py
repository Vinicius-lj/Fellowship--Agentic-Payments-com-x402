"""CLI de desenvolvimento: mostra os 402 das três rotas e faz uma compra real na Base Sepolia.

Exemplos (com o seller rodando em outro terminal):
    uv run python -m compra_dev ofertas
    uv run python -m compra_dev comprar rede-economica --origem SAO --destino RIO
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

import httpx
from eth_account import Account
from eth_account.signers.local import LocalAccount

from compra_dev.compra import (
    CompraFalhouError,
    CompraRecusadaError,
    Requisicao,
    comprar,
    oferta_402,
    registrar_evidencia,
)
from logistica_core.catalogo import OFERTAS, Oferta, oferta
from logistica_core.terminal import saida_utf8

FAUCET = "https://faucet.circle.com/"
EVIDENCIAS_PADRAO = Path("evidencias/compras-base-sepolia.jsonl")


def requisicao_para(o: Oferta, args: argparse.Namespace) -> Requisicao:
    corpo: dict[str, object] = {
        "origem": args.origem,
        "destino": args.destino,
        "peso_kg": args.peso_kg,
        "volume_m3": args.volume_m3,
    }
    match o.id:
        case "rede-economica":
            return Requisicao(o.metodo, o.caminho, json=corpo)
        case "rede-expressa":
            if args.data_coleta:
                corpo["data_coleta"] = args.data_coleta
            return Requisicao(o.metodo, o.caminho, json=corpo)
        case "historico-pontualidade":
            rota = args.rota or f"{args.origem}-{args.destino}"
            return Requisicao(
                o.metodo, o.caminho, params={"transportadora": args.transportadora, "rota": rota}
            )


async def cmd_ofertas(http: httpx.AsyncClient, args: argparse.Namespace) -> int:
    for o in OFERTAS:
        pr = await oferta_402(http, requisicao_para(o, args))
        for req in pr.accepts:
            print(
                json.dumps(
                    {
                        "rota": o.padrao_rota,
                        "status": 402,
                        "scheme": req.scheme,
                        "network": req.network,
                        "asset": req.asset,
                        "amount": req.amount,
                        "payTo": req.pay_to,
                        "preco_catalogo_usdc": str(o.preco_usdc),
                    },
                    ensure_ascii=False,
                )
            )
    return 0


def carteira_efemera() -> LocalAccount:
    """Gera uma carteira nova só em memória: nenhuma chave entra por env, arquivo ou argumento."""
    conta: LocalAccount = Account.create()
    print(f"Carteira efêmera (só em memória, some ao sair): {conta.address}")
    print(f"1. Abra {FAUCET}, escolha Base Sepolia e envie USDC para o endereço acima.")
    print("2. Não precisa de ETH: o facilitador x402 paga o gás.")
    input("3. Quando o faucet confirmar, tecle Enter para comprar... ")
    return conta


async def cmd_comprar(http: httpx.AsyncClient, args: argparse.Namespace) -> int:
    o = oferta(args.oferta)
    # Carteira (e a espera pelo faucet) antes de qualquer conexão: uma conexão aberta e ociosa
    # durante a espera é derrubada pelo seller e o Windows (Proactor) loga ConnectionResetError.
    conta = carteira_efemera()
    catalogo = (await http.get("/catalogo")).raise_for_status().json()
    pay_to = args.pay_to or catalogo["pay_to"]
    resultado, corpo = await comprar(http, o, requisicao_para(o, args), conta, pay_to)
    registrar_evidencia(resultado, args.evidencias)
    print(json.dumps(corpo, ensure_ascii=False, indent=2))
    print(
        f"Pago {resultado.valor_usdc} USDC em {resultado.rede}. Transação: {resultado.explorador}"
    )
    print(f"Evidência registrada em {args.evidencias}")
    return 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="compra_dev", description=__doc__.splitlines()[0])
    p.add_argument("--seller", default="http://127.0.0.1:8000", help="URL base do seller")
    sub = p.add_subparsers(dest="comando", required=True)

    def params(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--origem", default="SAO")
        sp.add_argument("--destino", default="RIO")
        sp.add_argument("--peso-kg", type=float, default=10.0)
        sp.add_argument("--volume-m3", type=float, default=0.05)
        sp.add_argument("--data-coleta", help="AAAA-MM-DD (só expressa)")
        sp.add_argument("--transportadora", default="Expresso Colibri", help="só pontualidade")
        sp.add_argument("--rota", help="só pontualidade (padrão: ORIGEM-DESTINO)")

    params(sub.add_parser("ofertas", help="mostra o 402 das três rotas pagas (não paga nada)"))
    c = sub.add_parser("comprar", help="compra uma oferta na Base Sepolia")
    c.add_argument("oferta", choices=[o.id for o in OFERTAS])
    c.add_argument("--pay-to", help="destinatário esperado (padrão: o do /catalogo)")
    c.add_argument("--evidencias", type=Path, default=EVIDENCIAS_PADRAO)
    params(c)
    return p


async def executar(
    args: argparse.Namespace, transporte: httpx.AsyncBaseTransport | None = None
) -> int:
    async with httpx.AsyncClient(base_url=args.seller, transport=transporte, timeout=60) as http:
        if args.comando == "ofertas":
            return await cmd_ofertas(http, args)
        return await cmd_comprar(http, args)


def main(argv: list[str] | None = None) -> int:
    saida_utf8()
    args = parser().parse_args(argv)
    try:
        return asyncio.run(executar(args))
    except CompraRecusadaError as e:
        print(f"BLOQUEADO antes de assinar: {e}", file=sys.stderr)
        return 2
    except (CompraFalhouError, httpx.HTTPError) as e:
        print(f"Falhou: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
