import base64
import json

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding

from app.core.exceptions import DomainValidationError
from app.services.signer import DteSignerService


def _verify_jws(jws: str, public_key) -> dict:
    parts = jws.split(".")
    assert len(parts) == 3
    header_b64, payload_b64, sig_b64 = parts

    def _b64decode(s: str) -> bytes:
        rem = len(s) % 4
        if rem:
            s += "=" * (4 - rem)
        return base64.urlsafe_b64decode(s)

    header = json.loads(_b64decode(header_b64))
    assert header == {"alg": "RS512"}

    signature = _b64decode(sig_b64)
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    public_key.verify(signature, signing_input, padding.PKCS1v15(), hashes.SHA512())
    return json.loads(_b64decode(payload_b64))


def test_sign_with_pkcs12_local(crypto_artifacts):
    signer = DteSignerService(firmador_enabled=False)
    sample_json = json.dumps({"identificacion": {"version": 2}, "emisor": {"nit": "06141203901015"}})

    jws = signer.sign_document(sample_json, crypto_artifacts["p12_bytes"], crypto_artifacts["password"])
    payload = _verify_jws(jws, crypto_artifacts["public_key"])
    assert payload["emisor"]["nit"] == "06141203901015"


def test_sign_with_hacienda_xml_format(crypto_artifacts):
    signer = DteSignerService(firmador_enabled=False)
    sample_json = json.dumps({"identificacion": {"version": 4}, "emisor": {"nit": "06141203901015"}})

    jws = signer.sign_document(sample_json, crypto_artifacts["xml_bytes"], crypto_artifacts["password"])
    payload = _verify_jws(jws, crypto_artifacts["public_key"])
    assert payload["identificacion"]["version"] == 4


def test_sign_with_wrong_xml_password_raises(crypto_artifacts):
    signer = DteSignerService(firmador_enabled=False)
    sample_json = json.dumps({"identificacion": {"version": 2}})
    with pytest.raises(DomainValidationError, match="incorrecta"):
        signer.sign_document(sample_json, crypto_artifacts["xml_bytes"], "WrongPwd!")
