import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="UserTenantProfile",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                (
                    "role",
                    models.CharField(
                        choices=[
                            ("SUPERADMIN", "Super Administrador (Plataforma)"),
                            ("CLIENT_ADMIN", "Administrador de Empresa (SaaS)"),
                            ("CLIENT_OPERATOR", "Operador / Facturador (SaaS)"),
                        ],
                        default="CLIENT_OPERATOR",
                        max_length=20,
                    ),
                ),
                (
                    "tenant_id",
                    models.UUIDField(
                        blank=True,
                        help_text="UUID del Tenant en la API FastAPI (obligatorio para clientes SaaS).",
                        null=True,
                    ),
                ),
                (
                    "tenant_name",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Nombre descriptivo de la empresa emisora.",
                        max_length=250,
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "user",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="tenant_profile",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
        ),
    ]
