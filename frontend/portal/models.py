from django.contrib.auth.models import User
from django.db import models


class UserTenantProfile(models.Model):
    """Vincula un usuario del Portal Django con un rol y su Tenant (emisor) en FastAPI.

    - SUPERADMIN: Administra toda la plataforma, crea/edita empresas (API y SaaS) y puede
      cambiar de empresa activa en la barra superior.
    - CLIENT_ADMIN / CLIENT_OPERATOR: Clientes finales que usan el Portal SaaS sin POS propio.
      Quedan estrictamente aislados a su `tenant_id`; Django inyecta `X-Tenant-Id` automáticamente.
    """

    class Role(models.TextChoices):
        SUPERADMIN = "SUPERADMIN", "Super Administrador (Plataforma)"
        CLIENT_ADMIN = "CLIENT_ADMIN", "Administrador de Empresa (SaaS)"
        CLIENT_OPERATOR = "CLIENT_OPERATOR", "Operador / Facturador (SaaS)"

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="tenant_profile")
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.CLIENT_OPERATOR)
    tenant_id = models.UUIDField(
        null=True,
        blank=True,
        help_text="UUID del Tenant en la API FastAPI (obligatorio para clientes SaaS).",
    )
    tenant_name = models.CharField(
        max_length=250,
        blank=True,
        default="",
        help_text="Nombre descriptivo de la empresa emisora.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    @property
    def is_superadmin(self) -> bool:
        return self.user.is_superuser or self.role == self.Role.SUPERADMIN

    def __str__(self) -> str:
        return f"{self.user.username} ({self.role}) -> {self.tenant_name or self.tenant_id or 'Global'}"
