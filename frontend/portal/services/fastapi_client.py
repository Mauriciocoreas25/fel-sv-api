from typing import Any

import httpx
from django.conf import settings


class FastApiError(Exception):
    """Error controlado al comunicarse con el motor API FastAPI."""

    def __init__(
        self,
        message: str,
        status_code: int = 500,
        error_code: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.error_code = error_code


class FastApiClient:
    """Cliente HTTP desacoplado que consume exclusivamente la API FastAPI de FEL-SV."""

    def __init__(self, base_url: str | None = None, timeout: float = 30.0) -> None:
        self.base_url = (base_url or settings.FASTAPI_BASE_URL).rstrip("/")
        self.timeout = timeout

    def _headers(self, tenant_id: str | None = None) -> dict[str, str]:
        headers = {
            "Accept": "application/json",
            "X-Internal-Service-Secret": settings.INTERNAL_SERVICE_SECRET,
        }
        if tenant_id:
            headers["X-Tenant-Id"] = str(tenant_id)
        return headers

    def _handle_response(self, response: httpx.Response) -> Any:
        if response.is_success:
            if not response.content:
                return None
            return response.json()

        error_code = None
        message = f"Error HTTP {response.status_code} desde la API FEL-SV."
        try:
            payload = response.json()
            if isinstance(payload, dict):
                error_code = payload.get("errorCode")
                message = (
                    payload.get("detail")
                    or payload.get("message")
                    or str(payload)
                )
        except Exception:
            if response.text:
                message = response.text

        raise FastApiError(
            message=message,
            status_code=response.status_code,
            error_code=error_code,
        )

    def _request(
        self,
        method: str,
        path: str,
        *,
        tenant_id: str | None = None,
        json_body: dict[str, Any] | None = None,
        raw_bytes: bool = False,
    ) -> Any:
        url = f"{self.base_url}{path}"
        try:
            with httpx.Client(timeout=self.timeout) as client:
                response = client.request(
                    method,
                    url,
                    headers=self._headers(tenant_id),
                    json=json_body,
                )
        except httpx.HTTPError as exc:
            raise FastApiError(
                f"No se pudo conectar al motor API FastAPI ({self.base_url}): {exc}",
                status_code=503,
            ) from exc

        if raw_bytes:
            if not response.is_success:
                self._handle_response(response)
            return response.content, response.headers.get("content-type", "application/octet-stream")

        return self._handle_response(response)

    # --- Tenants ---
    def list_tenants(self) -> list[dict[str, Any]]:
        return self._request("GET", "/api/Tenants")

    def get_tenant(self, tenant_id: str) -> dict[str, Any]:
        return self._request("GET", f"/api/Tenants/{tenant_id}")

    def create_tenant(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/api/Tenants", json_body=payload)

    def update_tenant(self, tenant_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", f"/api/Tenants/{tenant_id}", json_body=payload)

    def delete_tenant(self, tenant_id: str) -> dict[str, Any]:
        return self._request("DELETE", f"/api/Tenants/{tenant_id}")

    def rotate_api_key(self, tenant_id: str) -> dict[str, Any]:
        return self._request("POST", f"/api/Tenants/{tenant_id}/api-key")

    # --- DTEs ---
    def list_dtes(self, tenant_id: str) -> list[dict[str, Any]]:
        return self._request("GET", "/api/Dtes", tenant_id=tenant_id)

    def emit_dte(self, tenant_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/api/Dtes/emit", tenant_id=tenant_id, json_body=payload)

    def download_dte_artifact(
        self, tenant_id: str, dte_id: str, kind: str
    ) -> tuple[bytes, str]:
        return self._request(
            "GET", f"/api/Dtes/{dte_id}/{kind}", tenant_id=tenant_id, raw_bytes=True
        )

    # --- Contingency ---
    def get_active_contingency(self, tenant_id: str) -> dict[str, Any]:
        return self._request("GET", "/api/Contingency/active", tenant_id=tenant_id)

    def list_contingency_history(self, tenant_id: str) -> list[dict[str, Any]]:
        return self._request("GET", "/api/Contingency/history", tenant_id=tenant_id)

    def start_contingency(
        self, tenant_id: str, codigo_motivo: str, descripcion_motivo: str
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            "/api/Contingency/start",
            tenant_id=tenant_id,
            json_body={
                "codigoMotivo": codigo_motivo,
                "descripcionMotivo": descripcion_motivo,
            },
        )

    def stop_contingency(self, tenant_id: str) -> dict[str, Any]:
        return self._request("POST", "/api/Contingency/stop", tenant_id=tenant_id)

    # --- Invalidation ---
    def invalidate_dte(self, tenant_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/api/Invalidation", tenant_id=tenant_id, json_body=payload)

    # --- Eventos DTE 2.0 (ERET 18, EOP 17) y Consulta MH ---
    def list_events(self, tenant_id: str) -> list[dict[str, Any]]:
        return self._request("GET", "/api/Events", tenant_id=tenant_id)

    def emit_eret(self, tenant_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/api/Events/eret", tenant_id=tenant_id, json_body=payload)

    def emit_eop(self, tenant_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/api/Events/eop", tenant_id=tenant_id, json_body=payload)

    def consult_dte(self, tenant_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/api/Dtes/consult", tenant_id=tenant_id, json_body=payload)

    def send_dte_email(self, tenant_id: str, dte_id: str, email: str | None = None) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/api/Dtes/{dte_id}/send-email",
            tenant_id=tenant_id,
            json_body={"email": email},
        )

    def get_dte_public_links(self, tenant_id: str, dte_id: str) -> dict[str, Any]:
        return self._request("GET", f"/api/Dtes/{dte_id}/public-link", tenant_id=tenant_id)
