from decimal import Decimal

import pytest

from logistica_core.catalogo import oferta
from logistica_core.x402_rede import atomico_para_usdc, usdc_para_atomico


def test_conversao_usdc_ida_e_volta() -> None:
    assert usdc_para_atomico(Decimal("0.03")) == 30_000
    assert atomico_para_usdc(20_000) == Decimal("0.02")


def test_conversao_recusa_mais_de_seis_casas() -> None:
    with pytest.raises(ValueError, match="casas decimais"):
        usdc_para_atomico(Decimal("0.0000001"))


def test_oferta_por_id() -> None:
    assert oferta("rede-expressa").caminho == "/rede-expressa/cotacoes"
    with pytest.raises(KeyError):
        oferta("risco-de-carga")
