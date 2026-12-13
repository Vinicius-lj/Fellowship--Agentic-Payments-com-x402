#!/bin/sh
# Testa as regras customizadas de .semgrep/ contra as fixtures (linhas `ruleid:` / `ok:`).
#
# Por que copiar para um diretório temporário: o Semgrep ignora alvos dentro de diretórios
# ocultos, então `semgrep --test .semgrep/` não encontra nenhuma fixture e passa sem testar
# nada ("No unit tests found"). Rodando fora do diretório oculto os testes executam de verdade.
# POSIX sh de propósito: roda também dentro da imagem semgrep/semgrep na CI.
set -eu

root="$(cd "$(dirname "$0")/.." && pwd)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
cp "$root"/.semgrep/* "$tmp"/

status=0
out="$(cd "$tmp" && semgrep --test --metrics=off . 2>&1)" || status=$?
echo "$out"
[ "$status" -eq 0 ] || exit "$status"

# Falha também se nenhum teste rodou (proteção contra o gate desarmado).
if echo "$out" | grep -q "No unit tests found"; then
  echo "ERRO: nenhuma fixture de regra Semgrep foi testada" >&2
  exit 1
fi
