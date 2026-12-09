import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import DomainValidationError
from app.core.timezone import utc_now
from app.models.contingency import EventoContingencia


class ContingencyService:
    """Gestiona apertura, consulta y cierre de eventos de contingencia por inquilino."""

    async def get_active(
        self, db: AsyncSession, tenant_id: uuid.UUID
    ) -> EventoContingencia | None:
        result = await db.execute(
            select(EventoContingencia).where(
                EventoContingencia.tenant_id == tenant_id,
                EventoContingencia.fecha_fin.is_(None),
                EventoContingencia.estado == "Pendiente",
            )
        )
        return result.scalars().first()

    async def start(
        self,
        db: AsyncSession,
        tenant_id: uuid.UUID,
        codigo_motivo: str,
        descripcion_motivo: str,
    ) -> EventoContingencia:
        active = await self.get_active(db, tenant_id)
        if active is not None:
            raise DomainValidationError("Ya existe un evento de contingencia activo para este inquilino.")

        if codigo_motivo.strip() not in {"1", "2", "3", "4", "5"}:
            raise DomainValidationError(
                "El código de motivo de contingencia (CAT-005) debe estar entre '1' y '5'."
            )
        if not (descripcion_motivo or "").strip():
            raise DomainValidationError("La descripción del motivo de contingencia es obligatoria.")

        entity = EventoContingencia(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            codigo_motivo=codigo_motivo.strip(),
            descripcion_motivo=descripcion_motivo.strip(),
            fecha_inicio=utc_now(),
            fecha_fin=None,
            estado="Pendiente",
        )
        db.add(entity)
        await db.commit()
        await db.refresh(entity)
        return entity

    async def stop(self, db: AsyncSession, tenant_id: uuid.UUID) -> EventoContingencia:
        active = await self.get_active(db, tenant_id)
        if active is None:
            raise DomainValidationError("No hay ningún evento de contingencia activo para finalizar.")

        active.fecha_fin = utc_now()
        active.updated_at = utc_now()
        await db.commit()
        await db.refresh(active)
        return active

    async def list_history(
        self, db: AsyncSession, tenant_id: uuid.UUID
    ) -> list[EventoContingencia]:
        result = await db.execute(
            select(EventoContingencia)
            .where(EventoContingencia.tenant_id == tenant_id)
            .order_by(EventoContingencia.fecha_inicio.desc())
        )
        return list(result.scalars().all())
