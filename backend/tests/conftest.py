import base64
import datetime
import hashlib
import uuid

import pytest
import pytest_asyncio
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.database import Base
from app.core.security import EncryptionService
from app.models.tenant import Tenant


def generate_test_rsa_artifacts(password: str = "TestPwd123!") -> dict:
    """Genera llave RSA-2048, certificado PKCS#12 (.p12) y XML <CertificadoMH> para pruebas."""
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()

    subject = issuer = x509.Name(
        [
            x509.NameAttribute(NameOID.COUNTRY_NAME, "SV"),
            x509.NameAttribute(NameOID.COMMON_NAME, "Emisor Test FEL-SV"),
        ]
    )
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(public_key)
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=365))
        .sign(private_key, hashes.SHA256())
    )

    p12_bytes = pkcs12.serialize_key_and_certificates(
        name=b"felsv-test",
        key=private_key,
        cert=cert,
        cas=None,
        encryption_algorithm=serialization.BestAvailableEncryption(password.encode("utf-8")),
    )

    pkcs8_der = private_key.private_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    pwd_hash = hashlib.sha512(password.encode("utf-8")).hexdigest()
    xml_bytes = (
        f"<CertificadoMH>"
        f"<privateKey>"
        f"<clave>{pwd_hash}</clave>"
        f"<encodied>{base64.b64encode(pkcs8_der).decode('ascii')}</encodied>"
        f"</privateKey>"
        f"</CertificadoMH>"
    ).encode("utf-8")

    return {
        "private_key": private_key,
        "public_key": public_key,
        "p12_bytes": p12_bytes,
        "xml_bytes": xml_bytes,
        "password": password,
    }


@pytest.fixture(scope="session")
def crypto_artifacts() -> dict:
    return generate_test_rsa_artifacts()


@pytest_asyncio.fixture
async def db_session() -> AsyncSession:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session

    await engine.dispose()


def build_sample_tenant(crypto_artifacts: dict, tenant_id: uuid.UUID | None = None) -> Tenant:
    tid = tenant_id or uuid.uuid4()
    enc = EncryptionService()
    cert_b64 = base64.b64encode(crypto_artifacts["p12_bytes"]).decode("ascii")
    return Tenant(
        id=tid,
        nombre_emisor="EMPRESA PRUEBA S.A. DE C.V.",
        nombre_comercial="EMPRESA PRUEBA",
        nit="06141203901015",
        nrc="1234567",
        certificado_firma_encrypted=enc.encrypt(cert_b64, tid),
        certificado_password_encrypted=base64.b64encode(
            enc.encrypt(crypto_artifacts["password"], tid)
        ).decode("ascii"),
        api_password_encrypted=base64.b64encode(enc.encrypt("ApiPassMH123", tid)).decode("ascii"),
        ambiente="00",
        canal_comercial="HYBRID",
        is_active=True,
        nombre_responsable="Carlos Perez",
        tipo_doc_responsable="36",
        numero_doc_responsable="06141203901015",
        tipo_establecimiento="01",
        cod_estable_mh="M001",
        cod_punto_venta_mh="P001",
        cod_actividad="62010",
        desc_actividad="Programacion informatica",
        cat_departamento="06",
        cat_municipio="0614",
        direccion_texto="Colonia Escalon, San Salvador",
        telefono="22223333",
        correo="emisor@test.com",
    )
