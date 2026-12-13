"""Sobe o seller localmente: ``uv run python -m seller [--porta 8000]``."""

import argparse
import logging

import uvicorn

from logistica_core.terminal import saida_utf8
from seller.app import criar_app_do_ambiente


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="seller", description=__doc__)
    parser.add_argument("--host", default="127.0.0.1", help="interface (padrão: só local)")
    parser.add_argument("--porta", type=int, default=8000)
    args = parser.parse_args(argv)
    saida_utf8()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    uvicorn.run(criar_app_do_ambiente(), host=args.host, port=args.porta)


if __name__ == "__main__":  # pragma: no cover
    main()
