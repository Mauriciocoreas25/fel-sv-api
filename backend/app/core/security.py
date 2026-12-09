import hashlib
import hmac
import os
import secrets
import uuid

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import get_settings


class EncryptionService:
    """Cifrado en reposo AES-256-GCM con derivación de llave por inquilino vía HMAC-SHA256.

    Mantiene compatibilidad binaria con el servicio C# original:
    - Derivación de llave: HMAC-SHA256(master_key, tenant_id.bytes_le)
    - Formato de salida: nonce (12 bytes) || tag (16 bytes) || ciphertext
    - Associated Data (AAD): tenant_id.bytes_le (previene copia entre tenants)
    """

    NONCE_SIZE = 12
    TAG_SIZE = 16

    def __init__(self, master_key_hex: str | None = None) -> None:
        key_hex = master_key_hex or get_settings().master_encryption_key
        if not key_hex or not key_hex.strip():
            raise ValueError("Master encryption key must be provided.")
        try:
            self._master_key = bytes.fromhex(key_hex.strip())
        except ValueError as exc:
            raise ValueError("Master encryption key must be a valid hex string.") from exc
        if len(self._master_key) != 32:
            raise ValueError("Master encryption key must be 32 bytes (64 hex characters).")

    def _derive_tenant_key(self, tenant_id: uuid.UUID) -> bytes:
        return hmac.new(self._master_key, tenant_id.bytes_le, hashlib.sha256).digest()

    def encrypt(self, plaintext: str, tenant_id: uuid.UUID) -> bytes:
        if plaintext is None:
            raise ValueError("Plaintext cannot be None.")

        tenant_key = self._derive_tenant_key(tenant_id)
        nonce = os.urandom(self.NONCE_SIZE)
        aad = tenant_id.bytes_le
        aesgcm = AESGCM(tenant_key)

        # cryptography.AESGCM.encrypt devuelve ciphertext || tag (últimos 16 bytes)
        ct_and_tag = aesgcm.encrypt(nonce, plaintext.encode("utf-8"), aad)
        ciphertext = ct_and_tag[: -self.TAG_SIZE]
        tag = ct_and_tag[-self.TAG_SIZE :]

        # Reordenar a nonce || tag || ciphertext para paridad exacta con C#
        return nonce + tag + ciphertext

    def decrypt(self, encrypted_data: bytes, tenant_id: uuid.UUID) -> str:
        if not encrypted_data or len(encrypted_data) < (self.NONCE_SIZE + self.TAG_SIZE):
            raise ValueError("Invalid encrypted payload length.")

        tenant_key = self._derive_tenant_key(tenant_id)
        nonce = encrypted_data[: self.NONCE_SIZE]
        tag = encrypted_data[self.NONCE_SIZE : self.NONCE_SIZE + self.TAG_SIZE]
        ciphertext = encrypted_data[self.NONCE_SIZE + self.TAG_SIZE :]

        aesgcm = AESGCM(tenant_key)
        plaintext_bytes = aesgcm.decrypt(nonce, ciphertext + tag, tenant_id.bytes_le)
        return plaintext_bytes.decode("utf-8")


def generate_api_key() -> str:
    """Genera una API Key comercial segura para integraciones POS externas."""
    return f"felsv_live_{secrets.token_urlsafe(32)}"


def hash_api_key(raw_api_key: str) -> str:
    """Genera el hash SHA-256 de una API Key para almacenamiento seguro."""
    return hashlib.sha256(raw_api_key.encode("utf-8")).hexdigest()
