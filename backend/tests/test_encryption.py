import uuid

import pytest
from cryptography.exceptions import InvalidTag

from app.core.security import EncryptionService, generate_api_key, hash_api_key


def test_encrypt_decrypt_roundtrip():
    enc = EncryptionService()
    tenant_id = uuid.uuid4()
    secret = "ClaveSecretaCertificadoMH#2026"

    cipher = enc.encrypt(secret, tenant_id)
    assert len(cipher) > 28
    assert enc.decrypt(cipher, tenant_id) == secret


def test_cross_tenant_decryption_fails():
    enc = EncryptionService()
    tenant_a = uuid.uuid4()
    tenant_b = uuid.uuid4()

    cipher = enc.encrypt("secreto-tenant-a", tenant_a)
    with pytest.raises(InvalidTag):
        enc.decrypt(cipher, tenant_b)


def test_invalid_master_key_rejected():
    with pytest.raises(ValueError):
        EncryptionService("1234")


def test_api_key_generation_and_hash():
    key = generate_api_key()
    assert key.startswith("felsv_live_")
    assert len(hash_api_key(key)) == 64
