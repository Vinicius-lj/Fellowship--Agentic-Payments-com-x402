"""CLI do buyer: abre uma tarefa com teto definido pelo backend e decide o frete.

Exemplos (seller rodando em outro terminal):
    uv run python -m buyer endereco
    uv run python -m buyer pedir --teto 0.05 --origem SAO --destino CWB \\
        --prazo 2026-12-18T12:00 --tolerancia-brl 10 "entregar até sexta 12h"
    uv run python -m buyer pedir --modo agente "SAO->CWB, 10 kg, até sexta 12h, +R$ 10 ok"
    BUYER_ACCESS_TOKEN=... uv run python -m buyer cenarios-aws --api https://...amazonaws.com/
"""

import argparse
import asyncio
import sys
import uuid
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

import boto3
import httpx
from eth_account import Account
from eth_account.signers.local import LocalAccount
from x402.mechanisms.evm import ClientEvmSigner, EthAccountSigner

from buyer import cenarios_aws
from buyer.config import ConfigBuyer, ConfigBuyerInvalidaError, teto_atomico
from buyer.estrategia import Decisao, decidir, descrever
from buyer.guarda import WalletGuard
from buyer.kms import KmsEvmSigner, KmsSignerError
from buyer.orcamento import Ledger, LedgerDynamo, LedgerMemoria
from buyer.pagador import EXPLORADOR_TX as EXPLORADOR
from buyer.pagador import Pagador
from buyer.pedido import FUSO_BRT, Pedido
from buyer.sessao import Resumo, Sessao
from logistica_core.terminal import saida_utf8

if TYPE_CHECKING:
    from mypy_boto3_kms.client import KMSClient

FAUCET = "https://faucet.circle.com/"
EVIDENCIAS_PADRAO = Path("evidencias/compras-buyer.jsonl")


def signer_kms(key_id: str | None) -> KmsEvmSigner:
    if not key_id:
        raise ConfigBuyerInvalidaError("defina --kms-key-id ou BUYER_KMS_KEY_ARN")
    cliente: KMSClient = boto3.client("kms")
    return KmsEvmSigner(cliente, key_id)


def signer_efemero() -> ClientEvmSigner:
    """Só desenvolvimento: carteira gerada em memória, some ao sair."""
    conta: LocalAccount = Account.create()
    print(f"Carteira efêmera de DESENVOLVIMENTO (só em memória): {conta.address}")
    print(f"Envie USDC de teste da Base Sepolia para ela em {FAUCET} e tecle Enter...")
    input()
    return EthAccountSigner(conta)


def criar_ledger(args: argparse.Namespace, config: ConfigBuyer) -> Ledger:
    if args.ledger == "dynamodb":
        tabela = args.tabela_ledger or config.tabela_ledger
        if not tabela:
            raise ConfigBuyerInvalidaError("defina --tabela-ledger ou BUYER_LEDGER_TABLE")
        return LedgerDynamo(boto3.resource("dynamodb").Table(tabela))
    return LedgerMemoria()


def pedido_de(args: argparse.Namespace) -> Pedido:
    faltando = [n for n in ("origem", "destino", "prazo") if getattr(args, n) is None]
    if faltando:
        raise ConfigBuyerInvalidaError(f"modo regras precisa de --{', --'.join(faltando)}")
    hoje = datetime.now(FUSO_BRT).date()
    return Pedido(
        origem=args.origem,
        destino=args.destino,
        peso_kg=Decimal(args.peso_kg),
        volume_m3=Decimal(args.volume_m3),
        prazo_limite=datetime.fromisoformat(args.prazo),
        data_coleta=date.fromisoformat(args.data_coleta) if args.data_coleta else hoje,
        tolerancia_brl=Decimal(args.tolerancia_brl),
    )


def texto_para_agente(args: argparse.Namespace) -> str:
    texto = " ".join(args.texto)
    extras = {
        "origem": args.origem,
        "destino": args.destino,
        "peso_kg": args.peso_kg,
        "volume_m3": args.volume_m3,
        "prazo_limite": args.prazo,
        "data_coleta": args.data_coleta or datetime.now(FUSO_BRT).date().isoformat(),
        "tolerancia_brl": args.tolerancia_brl,
    }
    dados = "; ".join(f"{k}={v}" for k, v in extras.items() if v is not None)
    return f"Pedido: {texto}\nDados estruturados: {dados}"


def formatar_decisao(d: Decisao) -> str:
    linhas = [
        f"Escolha: {descrever(d.escolha)}" if d.escolha else "Escolha: nenhuma transportadora",
        f"Motivo: {d.motivo}",
        f"Dado pago decisivo: {d.dado_decisivo or 'nenhum'}",
    ]
    linhas += [f"Obs.: {o}" for o in d.observacoes]
    return "\n".join(linhas)


def formatar_resumo(r: Resumo) -> str:
    linhas = [f"Total gasto: {r.gasto_usdc} USDC de teste (teto da tarefa {r.teto_usdc})"]
    linhas += [f"  compra {c.oferta} {c.valor_usdc} USDC -> {c.explorador}" for c in r.compras]
    linhas += [f"  BLOQUEADO {b.oferta}: {b.motivo}" for b in r.bloqueios]
    return "\n".join(linhas)


async def cmd_pedir(
    args: argparse.Namespace,
    config: ConfigBuyer,
    signer: ClientEvmSigner,
    transporte: httpx.AsyncBaseTransport | None = None,
) -> int:
    teto = teto_atomico(args.teto if args.teto is not None else config.teto_padrao_usdc)
    permitidos = args.pay_to_permitido or list(config.pay_to_permitidos)
    if not permitidos:
        raise ConfigBuyerInvalidaError(
            "defina BUYER_PAY_TO_PERMITIDOS (ou SELLER_PAY_TO_ADDRESS) com o endereço do seller"
        )
    ledger = criar_ledger(args, config)
    tarefa_id = f"tarefa-{uuid.uuid4().hex[:12]}"
    ledger.abrir_tarefa(tarefa_id, teto)  # o teto é gravado aqui e não muda mais
    guarda = WalletGuard(ledger, permitidos)
    async with httpx.AsyncClient(base_url=args.seller, transport=transporte, timeout=60) as http:
        sessao = Sessao(tarefa_id, http, Pagador(http, guarda, ledger, signer), ledger)
        sessao.evidencias = args.evidencias
        print(f"Tarefa {tarefa_id} · carteira {signer.address}")
        if args.modo == "agente":
            from buyer.agente import criar_agente, executar_agente

            print(await executar_agente(criar_agente(sessao), texto_para_agente(args)))
        else:
            print(formatar_decisao(await decidir(pedido_de(args), sessao)))
        print(formatar_resumo(sessao.resumo()))
    return 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="buyer", description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="comando", required=True)

    e = sub.add_parser("endereco", help="mostra o endereço da carteira KMS (para o faucet)")
    e.add_argument("--kms-key-id")

    c = sub.add_parser("pedir", help="decide o frete de um pedido dentro do teto")
    c.add_argument("texto", nargs="*", help="pedido em linguagem natural (modo agente)")
    c.add_argument("--modo", choices=["regras", "agente"], default="regras")
    c.add_argument("--teto", help="teto da tarefa em USDC (padrão BUDGET_DEFAULT_USDC ou 0.05)")
    c.add_argument("--seller", default="http://127.0.0.1:8000")
    c.add_argument("--pay-to-permitido", action="append", help="destinatário permitido")
    c.add_argument("--carteira", choices=["kms", "efemera"], default="kms")
    c.add_argument("--kms-key-id")
    c.add_argument("--ledger", choices=["memoria", "dynamodb"], default="memoria")
    c.add_argument("--tabela-ledger")
    c.add_argument("--evidencias", type=Path, default=EVIDENCIAS_PADRAO)
    c.add_argument("--origem")
    c.add_argument("--destino")
    c.add_argument("--peso-kg", default="10")
    c.add_argument("--volume-m3", default="0.05")
    c.add_argument("--prazo", help="AAAA-MM-DDTHH:MM, horário de Brasília")
    c.add_argument("--data-coleta", help="AAAA-MM-DD (padrão: hoje)")
    c.add_argument("--tolerancia-brl", default="0")

    a = sub.add_parser(
        "cenarios-aws", help="roda os cenários do desafio na API do buyer publicada na AWS"
    )
    a.add_argument("--api", required=True, help="saída ApiUrl da stack LogisticaX402Buyer")
    a.add_argument("--cenario", action="append", help="id do cenário (padrão: todos)")
    a.add_argument("--saida", type=Path, default=cenarios_aws.SAIDA_PADRAO)
    return p


def cmd_cenarios_aws(
    args: argparse.Namespace, transporte: httpx.BaseTransport | None = None
) -> int:
    token = cenarios_aws.token_do_ambiente()
    try:
        with cenarios_aws.cliente_http(args.api, token, transporte) as http:
            execucoes = cenarios_aws.rodar(cenarios_aws.ClienteBuyer(http), args.cenario)
    except httpx.HTTPError as e:  # só o tipo: a mensagem pode trazer a URL com dados do pedido
        print(f"Falha ao falar com a API do buyer: {type(e).__name__}", file=sys.stderr)
        return 1
    print(cenarios_aws.tabela(execucoes))
    for ex in execucoes:
        print(f"\n[{ex.cenario}] tarefa {ex.tarefa_id} · {ex.status} em {ex.segundos} s")
        for chave, valor in (ex.resultado or {}).items():
            if chave != "compras" and valor:
                print(f"  {chave}: {valor}")
        for c in ex.compras:
            print(f"  compra {c['oferta']} {c['valor_usdc']} USDC -> {EXPLORADOR}{c['transacao']}")
    cenarios_aws.gravar(execucoes, args.saida)
    print(f"\nEvidências (só dados públicos) em {args.saida}")
    return 0


def main(argv: list[str] | None = None) -> int:
    saida_utf8()
    args = parser().parse_args(argv)
    try:
        config = ConfigBuyer.do_ambiente()
        if args.comando == "cenarios-aws":
            return cmd_cenarios_aws(args)
        if args.comando == "endereco":
            print(signer_kms(args.kms_key_id or config.kms_key_id).address)
            return 0
        signer: ClientEvmSigner = (
            signer_efemero()
            if args.carteira == "efemera"
            else signer_kms(args.kms_key_id or config.kms_key_id)
        )
        return asyncio.run(cmd_pedir(args, config, signer))
    except (ConfigBuyerInvalidaError, KmsSignerError, ValueError) as e:
        print(f"Erro: {e}", file=sys.stderr)
        return 2
    except cenarios_aws.ErroApiError as e:
        print(f"API do buyer: {e} (token expirado? rode o passo do token de novo)", file=sys.stderr)
        return 1
    except httpx.HTTPError as e:
        print(f"Falha ao falar com o seller: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
