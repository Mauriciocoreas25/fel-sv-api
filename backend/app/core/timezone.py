from datetime import datetime, timezone
from zoneinfo import ZoneInfo

EL_SALVADOR_TZ = ZoneInfo("America/El_Salvador")


def utc_now() -> datetime:
    """Devuelve la fecha/hora actual con zona horaria UTC."""
    return datetime.now(timezone.utc)


def el_salvador_now() -> datetime:
    """Devuelve la fecha/hora actual en hora oficial de El Salvador (UTC-6)."""
    return datetime.now(EL_SALVADOR_TZ)


def to_el_salvador(dt: datetime) -> datetime:
    """Convierte un datetime (naive asumido UTC o aware) a hora de El Salvador."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(EL_SALVADOR_TZ)
