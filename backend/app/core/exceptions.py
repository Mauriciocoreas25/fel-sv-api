class FelSvError(Exception):
    """Excepción base del dominio FEL-SV."""


class DomainValidationError(FelSvError):
    """Error de validación de negocio/esquema (HTTP 400)."""


class ResourceNotFoundError(FelSvError):
    """Entidad no encontrada (HTTP 404)."""


class UnauthorizedHaciendaError(FelSvError):
    """El token JWT fue rechazado por el Ministerio de Hacienda (HTTP 401)."""


class HaciendaUnavailableError(FelSvError):
    """Los servidores del Ministerio de Hacienda no están disponibles (HTTP 503)."""
