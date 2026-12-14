"""Agente buyer de Logística: decide se vale comprar informação via x402 dentro de um teto.

Camadas, de fora para dentro: CLI/agente -> ferramentas (só escolhem a oferta) -> Pagador ->
WalletGuard (rede, ativo, destinatário, valor, saldo) -> ledger (reserva atômica) -> KMS.
"""
