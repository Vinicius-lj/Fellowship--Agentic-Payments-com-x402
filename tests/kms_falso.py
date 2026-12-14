"""KMS falso para testes: secp256k1 local, mesma forma de resposta do boto3 (DER)."""

import os
from dataclasses import dataclass, field
from typing import Any, cast

from eth_keys.datatypes import PrivateKey

from buyer.kms import ORDEM_SECP256K1, PREFIXO_SPKI_SECP256K1, KmsEvmSigner


def _inteiro_der(n: int) -> bytes:
    b = n.to_bytes((n.bit_length() + 7) // 8 or 1, "big")
    if b[0] & 0x80:
        b = b"\x00" + b
    return b"\x02" + bytes([len(b)]) + b


def der(r: int, s: int) -> bytes:
    corpo = _inteiro_der(r) + _inteiro_der(s)
    return b"\x30" + bytes([len(corpo)]) + corpo


@dataclass
class KmsFalso:
    """Responde ``get_public_key`` e ``sign`` como o KMS. ``s_alto`` força s > n/2 (KMS faz)."""

    chave: PrivateKey = field(default_factory=lambda: PrivateKey(os.urandom(32)))
    s_alto: bool = True
    key_spec: str = "ECC_SECG_P256K1"
    assinaturas: int = 0

    def get_public_key(self, **_: Any) -> dict[str, Any]:
        ponto = b"\x04" + self.chave.public_key.to_bytes()
        return {
            "PublicKey": PREFIXO_SPKI_SECP256K1 + ponto,
            "KeySpec": self.key_spec,
            "KeyUsage": "SIGN_VERIFY",
        }

    def sign(self, *, Message: bytes, MessageType: str, **_: Any) -> dict[str, Any]:  # noqa: N803
        assert MessageType == "DIGEST"
        self.assinaturas += 1
        sig = self.chave.sign_msg_hash(Message)
        s = ORDEM_SECP256K1 - sig.s if self.s_alto else sig.s
        return {"Signature": der(sig.r, s)}

    @property
    def endereco(self) -> str:
        return str(self.chave.public_key.to_checksum_address())


def signer_falso(kms: KmsFalso | None = None) -> KmsEvmSigner:
    return KmsEvmSigner(cast(Any, kms or KmsFalso()), "alias/buyer-teste")
