"""Signer EVM do x402 com a chave privada no AWS KMS (``ECC_SECG_P256K1`` / ``SIGN_VERIFY``).

A chave nunca sai do KMS: o processo só conhece o id/ARN da chave e pede ``kms:Sign`` sobre o
digest EIP-712 que o SDK x402 monta. O KMS devolve a assinatura em DER (r, s); aqui ela vira o
formato Ethereum de 65 bytes (r || s || v), com ``s`` normalizado para a metade baixa da curva
(EIP-2) e ``v`` descoberto por recuperação contra o endereço da chave.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

from eth_keys.exceptions import BadSignature
from eth_keys.main import KeyAPI
from x402.mechanisms.evm.eip712 import hash_typed_data
from x402.mechanisms.evm.types import TypedDataDomain, TypedDataField

if TYPE_CHECKING:
    from mypy_boto3_kms.client import KMSClient

keys: Final = KeyAPI()

# SubjectPublicKeyInfo DER para id-ecPublicKey + secp256k1, seguido de BIT STRING com 65 bytes.
PREFIXO_SPKI_SECP256K1: Final = bytes.fromhex("3056301006072a8648ce3d020106052b8104000a034200")
ORDEM_SECP256K1: Final = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
ESPEC_CHAVE: Final = "ECC_SECG_P256K1"


class KmsSignerError(RuntimeError):
    """Chave KMS incompatível ou assinatura que não confere com o endereço."""


def endereco_de_spki(der: bytes) -> str:
    """Endereço Ethereum (checksum) a partir da chave pública DER devolvida pelo KMS."""
    if len(der) != len(PREFIXO_SPKI_SECP256K1) + 65 or not der.startswith(PREFIXO_SPKI_SECP256K1):
        raise KmsSignerError("chave pública não é secp256k1 em SPKI DER")
    ponto = der[len(PREFIXO_SPKI_SECP256K1) :]
    if ponto[0] != 0x04:
        raise KmsSignerError("chave pública comprimida não suportada")
    return str(keys.PublicKey(ponto[1:]).to_checksum_address())


def _ler_tlv(dados: bytes, pos: int, tag: int) -> tuple[bytes, int]:
    if pos + 2 > len(dados) or dados[pos] != tag:
        raise KmsSignerError("assinatura DER malformada")
    tamanho = dados[pos + 1]
    pos += 2
    if tamanho & 0x80:  # forma longa (só aparece no SEQUENCE se passar de 127 bytes)
        n = tamanho & 0x7F
        tamanho = int.from_bytes(dados[pos : pos + n], "big")
        pos += n
    fim = pos + tamanho
    if fim > len(dados):
        raise KmsSignerError("assinatura DER malformada")
    return dados[pos:fim], fim


def decodificar_der(assinatura: bytes) -> tuple[int, int]:
    """``ECDSA-Sig-Value ::= SEQUENCE { r INTEGER, s INTEGER }`` -> (r, s)."""
    corpo, fim = _ler_tlv(assinatura, 0, 0x30)
    if fim != len(assinatura):
        raise KmsSignerError("assinatura DER malformada")
    r, pos = _ler_tlv(corpo, 0, 0x02)
    s, pos = _ler_tlv(corpo, pos, 0x02)
    if pos != len(corpo):
        raise KmsSignerError("assinatura DER malformada")
    return int.from_bytes(r, "big"), int.from_bytes(s, "big")


def assinatura_ethereum(digest: bytes, r: int, s: int, endereco: str) -> bytes:
    """Normaliza ``s`` (EIP-2) e acha ``v`` recuperando o endereço. 65 bytes: r || s || v."""
    if not (0 < r < ORDEM_SECP256K1 and 0 < s < ORDEM_SECP256K1):
        raise KmsSignerError("r ou s fora da curva")
    if s > ORDEM_SECP256K1 // 2:
        s = ORDEM_SECP256K1 - s
    for recid in (0, 1):
        candidata = keys.Signature(vrs=(recid, r, s))
        try:
            publica = candidata.recover_public_key_from_msg_hash(digest)
        except BadSignature:
            continue
        if publica.to_checksum_address() == endereco:
            return r.to_bytes(32, "big") + s.to_bytes(32, "big") + bytes([27 + recid])
    raise KmsSignerError("assinatura do KMS não recupera o endereço da chave")


def _tipos_dict(types: dict[str, list[TypedDataField]]) -> dict[str, list[dict[str, str]]]:
    return {
        nome: [{"name": f.name, "type": f.type} if isinstance(f, TypedDataField) else f for f in fs]
        for nome, fs in types.items()
    }


@dataclass
class KmsEvmSigner:
    """Implementa ``x402.mechanisms.evm.ClientEvmSigner`` assinando no KMS."""

    kms: "KMSClient"
    key_id: str
    _endereco: str | None = None

    @property
    def address(self) -> str:
        if self._endereco is None:
            resp = self.kms.get_public_key(KeyId=self.key_id)
            if resp.get("KeySpec") != ESPEC_CHAVE or resp.get("KeyUsage") != "SIGN_VERIFY":
                raise KmsSignerError(f"chave KMS precisa ser {ESPEC_CHAVE} com uso SIGN_VERIFY")
            self._endereco = endereco_de_spki(resp["PublicKey"])
        return self._endereco

    def sign_typed_data(
        self,
        domain: TypedDataDomain,
        types: dict[str, list[TypedDataField]],
        primary_type: str,
        message: dict[str, Any],
    ) -> bytes:
        digest = hash_typed_data(domain, _tipos_dict(types), primary_type, message)
        return self.assinar_digest(digest)

    def assinar_digest(self, digest: bytes) -> bytes:
        if len(digest) != 32:
            raise KmsSignerError("digest precisa ter 32 bytes")
        endereco = self.address
        resp = self.kms.sign(
            KeyId=self.key_id,
            Message=digest,
            MessageType="DIGEST",
            SigningAlgorithm="ECDSA_SHA_256",
        )
        r, s = decodificar_der(resp["Signature"])
        return assinatura_ethereum(digest, r, s, endereco)
