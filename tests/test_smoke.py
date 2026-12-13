import logistica_core


def test_core_package_exposes_version() -> None:
    assert logistica_core.__version__ == "0.1.0"
