## O que muda e por quê

<!-- Intenção da mudança. O "como" está no diff; o review humano foca em design, risco e intenção. -->

## Risco

- [ ] Mexe em IAM / permissões / KMS
- [ ] Mexe no teto de gasto, no ledger ou na validação antes da assinatura (WalletGuard)
- [ ] Muda preço, rede, ativo ou destinatário de uma rota x402
- [ ] Adiciona ou altera supressão de cdk-nag ou Semgrep (justificativa no código)
- [ ] Adiciona dependência nova

## Como foi validado

<!-- `uvx pre-commit run --all-files`, `uv run pytest`, `cd infra && npm run check`, `cdk diff`, etc. -->
