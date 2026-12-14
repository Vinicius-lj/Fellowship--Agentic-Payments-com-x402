# KPI · custo médio do frete por envio que atende ao prazo

70 pedidos simulados (7 rotas x 5 prazos x 2 tolerâncias, coleta 14/12/2026, 10 kg, 0.05 m³); 50 têm ao menos uma transportadora capaz de cumprir o prazo e entram no KPI. Dados de frete e pontualidade fictícios.

| Estratégia | Custo médio do frete por envio no prazo | Envios no prazo | Frete total | Gasto com consultas (USDC de teste) | Média por caso |
|---|---:|---:|---:|---:|---:|
| Partida: menor preço da Rede Econômica | **R$ 123,42** | 47,1% | R$ 2.909,50 | 0,50 | 0,0100 |
| Alternativa: expressa mais rápida | **R$ 129,87** | 94,9% | R$ 6.162,50 | 1,50 | 0,0300 |
| Agente (teto 0,05) | **R$ 91,27** | 92,4% | R$ 4.215,65 | 1,22 | 0,0244 |

Agente vs partida: R$ 32,15 a menos por envio no prazo (-26,0%). Casos com gasto zero (catálogo bastou): 8. Pontualidade mudou a escolha em 3 casos.
