from dataclasses import dataclass, field
import logging
from typing import Any

import httpx
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.core.config import get_settings
from app.core.exceptions import HaciendaUnavailableError, UnauthorizedHaciendaError

logger = logging.getLogger(__name__)

# Versiones oficiales de sobres MH según Normativa DTE 2.0 y svfe-json-schemas oficiales
DTE_ENVELOPE_VERSION: dict[str, int] = {
    "01": 2,  # Factura Electrónica v2
    "03": 4,  # Comprobante de Crédito Fiscal v4
    "04": 4,  # Nota de Remisión v4
    "05": 4,  # Nota de Crédito v4
    "06": 4,  # Nota de Débito v4
    "07": 2,  # Comprobante de Retención v2
    "08": 2,  # Comprobante de Liquidación v2
    "09": 2,  # Documento Contable de Liquidación v2
    "11": 3,  # Factura de Exportación v3
    "14": 2,  # Factura de Sujeto Excluido v2
    "15": 2,  # Comprobante de Donación v2
    "17": 1,  # Evento de Operaciones Especiales (EOP) v1
    "18": 1,  # Evento de Retorno (ERET) v1
}


@dataclass
class HaciendaAuthResponse:
    status: str
    token: str | None = None
    message: str | None = None
    error: str | None = None
    descripcion_msg: str | None = None


@dataclass
class HaciendaTransmissionResponse:
    estado: str = ""
    codigo_generacion: str | None = None
    sello_recibido: str | None = None
    fh_procesamiento: str | None = None
    clasifica_msg: str | None = None
    codigo_msg: str | None = None
    descripcion_msg: str | None = None
    observaciones: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "HaciendaTransmissionResponse":
        obs = data.get("observaciones") or []
        if isinstance(obs, str):
            obs = [obs]
        return cls(
            estado=str(data.get("estado") or ""),
            codigo_generacion=data.get("codigoGeneracion"),
            sello_recibido=data.get("selloRecibido"),
            fh_procesamiento=data.get("fhProcesamiento"),
            clasifica_msg=data.get("clasificaMsg"),
            codigo_msg=data.get("codigoMsg"),
            descripcion_msg=data.get("descripcionMsg") or data.get("mensaje"),
            observaciones=[str(x) for x in obs],
        )


def resolve_mh_base_url(ambiente: str) -> str:
    settings = get_settings()
    return settings.mh_production_url if ambiente == "01" else settings.mh_sandbox_url


class HaciendaApiClient:
    """Cliente HTTP asíncrono resiliente para la pasarela del Ministerio de Hacienda (SV - DTE 2.0)."""

    USER_AGENT = "ServicioFacturaElectronica"

    def __init__(self, timeout_seconds: float | None = None) -> None:
        settings = get_settings()
        self.timeout = timeout_seconds or settings.mh_http_timeout_seconds

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=0.5, min=0.5, max=4.0),
        retry=retry_if_exception_type((httpx.ConnectError, httpx.TimeoutException)),
        reraise=True,
    )
    async def _post(
        self,
        url: str,
        *,
        headers: dict[str, str],
        json_body: dict[str, Any] | None = None,
        form_data: dict[str, str] | None = None,
    ) -> httpx.Response:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                url,
                headers=headers,
                json=json_body,
                data=form_data,
            )
            if response.status_code in (503, 504):
                raise HaciendaUnavailableError(
                    f"Hacienda API no disponible temporalmente (HTTP {response.status_code})."
                )
            return response

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=0.5, min=0.5, max=4.0),
        retry=retry_if_exception_type((httpx.ConnectError, httpx.TimeoutException)),
        reraise=True,
    )
    async def _get(
        self,
        url: str,
        *,
        headers: dict[str, str],
    ) -> httpx.Response:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(url, headers=headers)
            if response.status_code in (503, 504):
                raise HaciendaUnavailableError(
                    f"Hacienda API no disponible temporalmente (HTTP {response.status_code})."
                )
            return response

    async def authenticate(
        self, base_url: str, nit: str, api_password: str
    ) -> HaciendaAuthResponse:
        url = f"{base_url.rstrip('/')}/seguridad/auth"
        headers = {"User-Agent": self.USER_AGENT}
        try:
            response = await self._post(
                url,
                headers=headers,
                form_data={"user": nit.replace("-", "").strip(), "pwd": api_password},
            )
        except (httpx.ConnectError, httpx.TimeoutException) as exc:
            raise HaciendaUnavailableError(
                f"No se pudo conectar a Hacienda para autenticación: {exc}"
            ) from exc

        if not response.is_success:
            raise HaciendaUnavailableError(
                f"Autenticación MH falló con HTTP {response.status_code}: {response.text}"
            )

        data = response.json()
        body = data.get("body") or {}
        return HaciendaAuthResponse(
            status=str(data.get("status") or ""),
            token=body.get("token"),
            message=data.get("message"),
            error=data.get("error"),
            descripcion_msg=body.get("descripcionMsg"),
        )

    async def transmit_dte(
        self,
        base_url: str,
        token: str,
        ambiente: str,
        id_envio: int,
        tipo_dte: str,
        codigo_generacion: str,
        jws_document: str,
    ) -> HaciendaTransmissionResponse:
        """Sección 4.2.1 Manual Técnico v2.0 — Recepción Uno a Uno (DTEs y Eventos 17/18)."""
        url = f"{base_url.rstrip('/')}/fesv/recepciondte"
        headers = {
            "User-Agent": self.USER_AGENT,
            "Authorization": f"Bearer {token}",
        }
        payload = {
            "ambiente": ambiente,
            "idEnvio": id_envio,
            "version": DTE_ENVELOPE_VERSION.get(tipo_dte, 1),
            "tipoDte": tipo_dte,
            "codigoGeneracion": codigo_generacion.upper(),
            "documento": jws_document,
        }
        return await self._send_transmission(url, headers, payload)

    async def transmit_batch(
        self,
        base_url: str,
        token: str,
        ambiente: str,
        id_envio_uuid: str,
        nit_emisor: str,
        jws_documents: list[str],
        version: int = 2,
    ) -> dict[str, Any]:
        """Sección 4.2.2 Manual Técnico v2.0 — Recepción en Lote."""
        url = f"{base_url.rstrip('/')}/fesv/recepcionlote"
        headers = {
            "User-Agent": self.USER_AGENT,
            "Authorization": f"Bearer {token}",
        }
        payload = {
            "ambiente": ambiente,
            "idEnvio": id_envio_uuid.upper(),
            "version": version,
            "nitEmisor": nit_emisor.replace("-", "").strip(),
            "documentos": jws_documents,
        }
        return await self._send_raw_json(url, headers, payload)

    async def query_dte(
        self,
        base_url: str,
        token: str,
        nit_emisor: str,
        tipo_dte: str,
        codigo_generacion: str,
    ) -> HaciendaTransmissionResponse:
        """Sección 4.3.1 Manual Técnico v2.0 — Consulta de DTE / Evento."""
        url = f"{base_url.rstrip('/')}/fesv/recepcion/consultadte"
        headers = {
            "User-Agent": self.USER_AGENT,
            "Authorization": f"Bearer {token}",
        }
        payload = {
            "nitEmisor": nit_emisor.replace("-", "").strip(),
            "tdte": tipo_dte,
            "codigoGeneracion": codigo_generacion.upper(),
        }
        return await self._send_transmission(url, headers, payload)

    async def query_batch(
        self,
        base_url: str,
        token: str,
        codigo_lote: str,
    ) -> dict[str, Any]:
        """Sección 4.3.2 Manual Técnico v2.0 — Consulta de Lote DTE."""
        url = f"{base_url.rstrip('/')}/fesv/recepcion/consultadtelote/{codigo_lote.strip()}"
        headers = {
            "User-Agent": self.USER_AGENT,
            "Authorization": f"Bearer {token}",
        }
        try:
            response = await self._get(url, headers=headers)
        except HaciendaUnavailableError:
            raise
        except (httpx.ConnectError, httpx.TimeoutException) as exc:
            raise HaciendaUnavailableError(
                f"Hacienda API no disponible al consultar lote en {url}: {exc}"
            ) from exc

        if response.status_code == 401:
            raise UnauthorizedHaciendaError(
                f"Hacienda rechazó el token de autenticación (401). Detalles: {response.text}"
            )
        if not response.text.strip():
            raise HaciendaUnavailableError(
                f"Hacienda retornó una respuesta vacía (HTTP {response.status_code})."
            )
        try:
            return response.json()
        except Exception as exc:
            raise HaciendaUnavailableError(
                f"No se pudo interpretar respuesta de lote MH (HTTP {response.status_code}): {response.text}"
            ) from exc

    async def transmit_contingency_event(
        self,
        base_url: str,
        token: str,
        nit: str,
        jws_event: str,
    ) -> HaciendaTransmissionResponse:
        """Sección 4.4 Manual Técnico v2.0 — Evento de Contingencia v4 (solo `nit` y `documento`)."""
        url = f"{base_url.rstrip('/')}/fesv/contingencia"
        headers = {
            "User-Agent": self.USER_AGENT,
            "Authorization": f"Bearer {token}",
        }
        payload = {
            "nit": nit.replace("-", "").strip(),
            "documento": jws_event,
        }
        return await self._send_transmission(url, headers, payload)

    async def transmit_invalidation(
        self,
        base_url: str,
        token: str,
        ambiente: str,
        id_envio: int,
        jws_invalidation: str,
    ) -> HaciendaTransmissionResponse:
        """Sección 4.5 Manual Técnico v2.0 — Evento de Invalidación v3."""
        url = f"{base_url.rstrip('/')}/fesv/anulardte"
        headers = {
            "User-Agent": self.USER_AGENT,
            "Authorization": f"Bearer {token}",
        }
        payload = {
            "ambiente": ambiente,
            "idEnvio": id_envio,
            "version": 3,
            "documento": jws_invalidation,
        }
        return await self._send_transmission(url, headers, payload)

    async def _send_raw_json(
        self, url: str, headers: dict[str, str], payload: dict[str, Any]
    ) -> dict[str, Any]:
        try:
            response = await self._post(url, headers=headers, json_body=payload)
        except HaciendaUnavailableError:
            raise
        except (httpx.ConnectError, httpx.TimeoutException) as exc:
            raise HaciendaUnavailableError(
                f"Hacienda API no disponible al transmitir a {url}: {exc}"
            ) from exc

        if response.status_code == 401:
            raise UnauthorizedHaciendaError(
                f"Hacienda rechazó el token de autenticación (401). Detalles: {response.text}"
            )

        if not response.text.strip():
            raise HaciendaUnavailableError(
                f"Hacienda retornó una respuesta vacía (HTTP {response.status_code})."
            )

        try:
            return response.json()
        except Exception as exc:
            raise HaciendaUnavailableError(
                f"No se pudo interpretar respuesta de Hacienda (HTTP {response.status_code}): {response.text}"
            ) from exc

    async def _send_transmission(
        self, url: str, headers: dict[str, str], payload: dict[str, Any]
    ) -> HaciendaTransmissionResponse:
        data = await self._send_raw_json(url, headers, payload)
        return HaciendaTransmissionResponse.from_dict(data)
