# seller

API vendedora (FastAPI + middleware x402 v2) com as rotas pagas da trilha Logística, na Base Sepolia.

| Rota | Preço | Resposta |
|---|---:|---|
| `POST /rede-economica/cotacoes` | 0,01 USDC | `[{transportadora, rota, preco_brl, prazo_dias}]` |
| `POST /rede-expressa/cotacoes` | 0,03 USDC | `[{transportadora, rota, preco_brl, janela_coleta: {inicio, fim}, entrega_prevista}]` |
| `GET /historico/pontualidade?transportadora=&rota=` | 0,02 USDC | `{transportadora, rota, pct_no_prazo, periodo, amostra}` |
| `GET /catalogo` | grátis | preço, cobertura (rotas, transportadoras, faixa de prazo) e atualização de cada oferta |
| `GET /health` | grátis | `{status: "ok"}` |

Corpo das cotações: `{"origem": "SAO", "destino": "RIO", "peso_kg": 10, "volume_m3": 0.05}`
(expressa aceita também `"data_coleta": "AAAA-MM-DD"`). Cidades: `SAO, RIO, BHZ, CWB, POA, REC, MAO, FOR, SSA, BSB, FLN`
(rotas e cobertura no [README da raiz](../../README.md#cidades-e-rotas-do-seller)).

- Preços das consultas vêm de `packages/logistica_core/catalogo.py`, o mesmo catálogo que o buyer usa para validar o 402.
- Rota fora da cobertura ou pedido inválido devolvem 404/422 **e o pagamento não é liquidado** (o middleware cancela).
- Dados de negócio são fictícios e determinísticos (`dados.py`).
- O seller não assina nada: só precisa do endereço público que recebe (`SELLER_PAY_TO_ADDRESS`).
