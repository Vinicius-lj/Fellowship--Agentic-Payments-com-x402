"""Ajustes de terminal comuns às CLIs."""

import io
import sys


def saida_utf8() -> None:
    """Git Bash (mintty) espera UTF-8; sem isso o Python no Windows escreve em cp1252."""
    for fluxo in (sys.stdout, sys.stderr):
        if isinstance(fluxo, io.TextIOWrapper):
            fluxo.reconfigure(encoding="utf-8")
