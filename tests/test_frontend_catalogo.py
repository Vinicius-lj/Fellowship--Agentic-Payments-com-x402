"""A fixture de catálogo dos testes do frontend é a saída real do ``GET /catalogo``.

Se cidades, rotas, cobertura ou preços mudarem no seller, este teste pede para regenerar
``frontend/test/fixtures/catalogo.json`` (comando na mensagem), e os testes do site passam a
exercitar o catálogo novo.
"""

import json
from pathlib import Path

from seller.app import catalogo
from seller.config import ConfigSeller

FIXTURE = Path(__file__).resolve().parents[1] / "frontend" / "test" / "fixtures" / "catalogo.json"


def test_fixture_do_frontend_igual_ao_catalogo_do_seller() -> None:
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    atual = json.loads(json.dumps(catalogo(ConfigSeller(pay_to=fixture["pay_to"]))))
    assert fixture == atual, (
        'regenere: uv run python -c "import json; from seller.app import catalogo; '
        "from seller.config import ConfigSeller; print(json.dumps(catalogo(ConfigSeller("
        "pay_to='0x1111111111111111111111111111111111111111')), ensure_ascii=False, indent=2))\" "
        "> frontend/test/fixtures/catalogo.json"
    )
