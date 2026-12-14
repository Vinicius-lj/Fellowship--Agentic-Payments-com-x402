# buyer

Agente comprador de Logística: recebe um pedido de frete, decide se vale comprar informação via x402 e responde
com a transportadora escolhida, o motivo, o dado pago que mudou a decisão e o total gasto. Como rodar: README da raiz.

## Camadas

```
CLI (python -m buyer)  ── abre a tarefa no ledger com o teto do backend (--teto / BUDGET_DEFAULT_USDC)
  ├─ modo regras: estrategia.decidir()        regras do CLAUDE.md §2.2 em código determinístico
  └─ modo agente: agente.criar_agente()       Strands + Bedrock; ferramentas ler_catalogo / comprar_informacao
        │                                     (só oferta + parâmetros de frete; nada de valor, teto ou destinatário)
        ▼
  sessao.Sessao.comprar_informacao(oferta, parametros)
        ▼
  pagador.Pagador.comprar()
     1. requisição sem pagamento -> HTTP 402 (PaymentRequired v2)
     2. guarda.WalletGuard.autorizar(): esquema exact, rede eip155:84532, ativo USDC Sepolia,
        payTo na allowlist do backend, valor == preço do catálogo; reserva atômica no ledger
        (falhou -> bloqueio registrado, CompraBloqueadaError, NADA assinado)
     3. kms.KmsEvmSigner assina o EIP-712 com kms:Sign (DER -> r,s low-s,v)
     4. reenvia com PAYMENT-SIGNATURE; 200 + PAYMENT-RESPONSE -> confirma com o hash
        qualquer falha depois da reserva -> reserva liberada
```

## Ledger (`orcamento.py`)

Valores em unidades atômicas de USDC (`int`). `disponivel = teto − confirmado − reservado`, nunca negativo.

- `LedgerMemoria`: lock por processo; usado pela CLI local e pelos testes (inclui teste com 50 threads).
- `LedgerDynamo`: um item por tarefa (`pk` = tarefa, `sk` = `TAREFA`) com contadores e o mapa de reservas; cada
  mudança de saldo é um `UpdateItem` condicional (`disponivel >= :v`, reserva ainda `pendente`). Bloqueios ficam em
  itens `BLOQUEIO#...` para auditoria. A tabela e as permissões chegam na Fase 4 (CDK).

O teto é gravado em `abrir_tarefa` com `attribute_not_exists`: reabrir a tarefa para trocar o teto falha.

## Segurança

- A ferramenta do modelo não tem parâmetro de valor/teto/destinatário (regra Semgrep `budget-from-tool-args`);
  parâmetros fora do contrato da oferta são recusados antes de qualquer chamada.
- O total gasto exibido vem do ledger, não do texto do modelo.
- A allowlist de destinatários vem de `BUYER_PAY_TO_PERMITIDOS` (ou `SELLER_PAY_TO_ADDRESS` em dev), nunca do
  `/catalogo` do seller.
- A chave vive no KMS (`ECC_SECG_P256K1`/`SIGN_VERIFY`); o processo conhece só o id/ARN/alias. Logs só com ids,
  valores e hash da transação.
