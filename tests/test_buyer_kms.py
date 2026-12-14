"""KmsEvmSigner: endereço a partir da chave pública, DER -> (r, s, v) e EIP-712 recuperável."""

from typing import Any, cast

import pytest
from eth_account import Account
from eth_account.messages import encode_typed_data
from x402.mechanisms.evm.types import TypedDataDomain, TypedDataField

from buyer import kms
from tests.kms_falso import KmsFalso, der, signer_falso

DOMINIO = TypedDataDomain(
    name="USDC",
    version="2",
    chain_id=84532,
    verifying_contract="0x036CbD53842c5426634e7929541eC2318f3dCF7e",
)
TIPOS = {
    "TransferWithAuthorization": [
        TypedDataField("from", "address"),
        TypedDataField("to", "address"),
        TypedDataField("value", "uint256"),
        TypedDataField("validAfter", "uint256"),
        TypedDataField("validBefore", "uint256"),
        TypedDataField("nonce", "bytes32"),
    ]
}


def mensagem(de: str) -> dict[str, Any]:
    return {
        "from": de,
        "to": "0x1111111111111111111111111111111111111111",
        "value": 10000,
        "validAfter": 0,
        "validBefore": 2_000_000_000,
        "nonce": b"\x07" * 32,
    }


@pytest.mark.parametrize("s_alto", [True, False])
def test_assinatura_eip712_recupera_o_endereco_da_chave(s_alto: bool) -> None:
    falso = KmsFalso(s_alto=s_alto)
    signer = signer_falso(falso)
    assert signer.address == falso.endereco

    msg = mensagem(signer.address)
    assinatura = signer.sign_typed_data(DOMINIO, TIPOS, "TransferWithAuthorization", msg)

    assert len(assinatura) == 65
    assert assinatura[64] in (27, 28)
    s = int.from_bytes(assinatura[32:64], "big")
    assert s <= kms.ORDEM_SECP256K1 // 2  # EIP-2: s baixo
    tipos = {k: [{"name": f.name, "type": f.type} for f in v] for k, v in TIPOS.items()}
    dominio = {
        "name": "USDC",
        "version": "2",
        "chainId": 84532,
        "verifyingContract": DOMINIO.verifying_contract,
    }
    codificada = encode_typed_data(domain_data=dominio, message_types=tipos, message_data=msg)
    assert Account.recover_message(codificada, signature=assinatura) == falso.endereco


def test_endereco_e_cacheado() -> None:
    falso = KmsFalso()
    signer = signer_falso(falso)
    assert signer.address == signer.address


def test_recusa_chave_que_nao_e_secp256k1() -> None:
    signer = signer_falso(KmsFalso(key_spec="ECC_NIST_P256"))
    with pytest.raises(kms.KmsSignerError, match="ECC_SECG_P256K1"):
        _ = signer.address


@pytest.mark.parametrize(
    "spki",
    [
        b"\x30\x00",
        kms.PREFIXO_SPKI_SECP256K1 + b"\x02" + b"\x01" * 64,
        b"\x00" * 23 + b"\x04" + b"\x01" * 64,
    ],
)
def test_spki_invalido(spki: bytes) -> None:
    with pytest.raises(kms.KmsSignerError):
        kms.endereco_de_spki(spki)


@pytest.mark.parametrize(
    "assinatura",
    [
        b"",
        b"\x31\x00",
        der(1, 2) + b"\x00",
        b"\x30\x03\x02\x01\x01",
        b"\x30\x09\x02\x01\x01\x02\x01\x02\x02\x01\x03",
        b"\x30\x06\x02\x05\x01",
    ],
)
def test_der_malformado(assinatura: bytes) -> None:
    with pytest.raises(kms.KmsSignerError):
        kms.decodificar_der(assinatura)


def test_der_forma_longa() -> None:
    corpo = b"\x02\x01\x05\x02\x01\x07"
    assert kms.decodificar_der(b"\x30\x81" + bytes([len(corpo)]) + corpo) == (5, 7)


def test_assinatura_que_nao_recupera_o_endereco_e_recusada() -> None:
    outro = KmsFalso()
    with pytest.raises(kms.KmsSignerError, match="não recupera"):
        kms.assinatura_ethereum(b"\x01" * 32, 5, 7, outro.endereco)


def test_r_ou_s_fora_da_curva() -> None:
    with pytest.raises(kms.KmsSignerError, match="fora da curva"):
        kms.assinatura_ethereum(b"\x01" * 32, 0, 7, KmsFalso().endereco)


def test_digest_precisa_de_32_bytes() -> None:
    with pytest.raises(kms.KmsSignerError, match="32 bytes"):
        signer_falso().assinar_digest(b"\x01")


def test_chave_nunca_sai_do_kms() -> None:
    """O signer só guarda o cliente e o id da chave: nenhum atributo com material privado."""
    signer = signer_falso()
    _ = signer.address
    assert set(vars(signer)) == {"kms", "key_id", "_endereco"}
    assert isinstance(cast(Any, signer).key_id, str)
