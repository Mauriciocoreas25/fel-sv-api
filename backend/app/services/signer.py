import base64
import hashlib
import json
import logging

from defusedxml import ElementTree as ET
import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.serialization import pkcs12

from app.core.config import get_settings
from app.core.exceptions import DomainValidationError

logger = logging.getLogger(__name__)


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def canonicalize_json(raw_json: str) -> str:
    """Canoniza el JSON sin espacios ni indentación para firmado determinístico."""
    try:
        parsed = json.loads(raw_json)
    except json.JSONDecodeError as exc:
        raise DomainValidationError("El payload DTE no es un JSON válido.") from exc
    return json.dumps(parsed, separators=(",", ":"), ensure_ascii=False)


class DteSignerService:
    """Servicio dual de firma electrónica JWS (RS512) para El Salvador.

    Estrategia:
    1. Si `firmador_enabled=True`, intenta firmar con el microservicio oficial Java MH (`:8113`).
    2. Si está deshabilitado o el microservicio no responde, aplica firmado local nativo:
       - Soporta certificados en formato XML propietario de Hacienda (`<CertificadoMH>`),
         validando el hash SHA-512 en `<clave>` y cargando la llave PKCS#8 en `<encodied>`.
       - Soporta certificados estándar PKCS#12 (`.p12` / `.pfx`).
    """

    def __init__(
        self,
        firmador_url: str | None = None,
        firmador_enabled: bool | None = None,
    ) -> None:
        settings = get_settings()
        self.firmador_url = firmador_url or settings.firmador_url
        self.firmador_enabled = (
            settings.firmador_enabled if firmador_enabled is None else firmador_enabled
        )

    def sign_document(self, raw_json: str, cert_bytes: bytes, cert_password: str) -> str:
        if not raw_json or not raw_json.strip():
            raise DomainValidationError("El JSON del DTE no puede estar vacío.")
        if not cert_bytes:
            raise DomainValidationError("Los bytes del certificado no pueden estar vacíos.")
        if cert_password is None:
            raise DomainValidationError("La contraseña del certificado no puede ser nula.")

        canonical_json = canonicalize_json(raw_json)
        parsed = json.loads(canonical_json)

        nit = ""
        emisor = parsed.get("emisor")
        if isinstance(emisor, dict) and emisor.get("nit"):
            nit = str(emisor["nit"]).replace("-", "").strip()

        # 1. Intento opcional contra microservicio firmador Java MH
        if self.firmador_enabled and self.firmador_url:
            try:
                body = {
                    "nit": nit,
                    "activo": True,
                    "passwordPri": cert_password,
                    "dteJson": parsed,
                }
                with httpx.Client(timeout=10.0) as client:
                    resp = client.post(self.firmador_url, json=body)
                if resp.is_success and resp.text.strip():
                    resp_data = resp.json()
                    if resp_data.get("status") == "OK" and resp_data.get("body"):
                        return str(resp_data["body"])
                    if resp_data.get("status") == "ERROR":
                        raise DomainValidationError(
                            f"El firmador retornó un error: {resp_data.get('body')}"
                        )
            except DomainValidationError:
                raise
            except Exception as exc:
                logger.warning(
                    "No se pudo conectar al microservicio firmador (%s). Usando firmado local: %s",
                    self.firmador_url,
                    exc,
                )

        # 2. Firmado local nativo: detectar XML <CertificadoMH> o PKCS#12 (.p12/.pfx)
        private_key = self._load_private_key(cert_bytes, cert_password)
        return self._sign_jws_rs512(private_key, canonical_json)

    def _load_private_key(self, cert_bytes: bytes, cert_password: str) -> rsa.RSAPrivateKey:
        content_str: str | None = None
        try:
            content_str = cert_bytes.decode("utf-8").strip()
        except UnicodeDecodeError:
            content_str = None

        # Caso A: Formato XML oficial de Hacienda (<CertificadoMH>)
        if content_str and content_str.startswith("<CertificadoMH"):
            try:
                root = ET.fromstring(content_str)
                private_key_node = root.find("privateKey")
                if private_key_node is None:
                    raise DomainValidationError(
                        "El XML del certificado no contiene el nodo 'privateKey'."
                    )
                encodied_node = private_key_node.find("encodied")
                if encodied_node is None or not (encodied_node.text or "").strip():
                    raise DomainValidationError(
                        "El XML del certificado no contiene el nodo 'privateKey/encodied'."
                    )

                clave_node = private_key_node.find("clave")
                if clave_node is not None and (clave_node.text or "").strip():
                    computed_hash = hashlib.sha512(cert_password.encode("utf-8")).hexdigest()
                    if computed_hash.lower() != clave_node.text.strip().lower():
                        raise DomainValidationError(
                            "La contraseña del certificado XML es incorrecta."
                        )

                der_bytes = base64.b64decode(encodied_node.text.strip())
                key = serialization.load_der_private_key(der_bytes, password=None)
                if not isinstance(key, rsa.RSAPrivateKey):
                    raise DomainValidationError(
                        "La llave privada en el certificado XML no es una llave RSA válida."
                    )
                return key
            except DomainValidationError:
                raise
            except Exception as exc:
                raise DomainValidationError(
                    f"Error al procesar el certificado en formato XML de Hacienda: {exc}"
                ) from exc

        # Caso B: Certificado PKCS#12 (.p12 / .pfx)
        try:
            pwd_bytes = cert_password.encode("utf-8") if cert_password else None
            key, _cert, _extra = pkcs12.load_key_and_certificates(cert_bytes, pwd_bytes)
        except Exception as exc:
            raise DomainValidationError(
                "Error al cargar el certificado de firma. Verifique que la contraseña sea "
                f"correcta y el archivo sea un certificado PKCS#12 (.p12/.pfx) válido. Detalles: {exc}"
            ) from exc

        if key is None or not isinstance(key, rsa.RSAPrivateKey):
            raise DomainValidationError(
                "El certificado proporcionado no contiene una llave privada RSA válida."
            )
        return key

    @staticmethod
    def _sign_jws_rs512(private_key: rsa.RSAPrivateKey, canonical_json: str) -> str:
        header_b64 = _b64url_encode(b'{"alg":"RS512"}')
        payload_b64 = _b64url_encode(canonical_json.encode("utf-8"))
        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
        signature = private_key.sign(signing_input, padding.PKCS1v15(), hashes.SHA512())
        signature_b64 = _b64url_encode(signature)
        return f"{header_b64}.{payload_b64}.{signature_b64}"
