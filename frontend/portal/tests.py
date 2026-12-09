import json
import uuid
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from portal.models import UserTenantProfile
from portal.services.fastapi_client import FastApiError


class PortalRoleIsolationAndProxyTests(TestCase):
    def setUp(self):
        cache.clear()
        self.tenant_a = str(uuid.uuid4())
        self.tenant_b = str(uuid.uuid4())

        self.superadmin = User.objects.create_superuser(
            username="admin_global", email="admin@felsv.sv", password="Password123!"
        )
        UserTenantProfile.objects.create(
            user=self.superadmin,
            role=UserTenantProfile.Role.SUPERADMIN,
        )

        self.client_user = User.objects.create_user(
            username="cliente_a", email="cliente@empresaa.sv", password="Password123!"
        )
        UserTenantProfile.objects.create(
            user=self.client_user,
            role=UserTenantProfile.Role.CLIENT_ADMIN,
            tenant_id=uuid.UUID(self.tenant_a),
            tenant_name="Empresa Cliente A",
        )

        self.operator_user = User.objects.create_user(
            username="operador_a", email="op@empresaa.sv", password="Password123!"
        )
        UserTenantProfile.objects.create(
            user=self.operator_user,
            role=UserTenantProfile.Role.CLIENT_OPERATOR,
            tenant_id=uuid.UUID(self.tenant_a),
            tenant_name="Empresa Cliente A",
        )

    def test_anonymous_redirected_to_login(self):
        resp = self.client.get(reverse("portal:dashboard"))
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login/", resp.url)

    def test_saas_client_cannot_access_superadmin_pages(self):
        self.client.login(username="cliente_a", password="Password123!")

        self.assertEqual(self.client.get(reverse("portal:tenants_list")).status_code, 403)
        self.assertEqual(self.client.get(reverse("portal:users_list")).status_code, 403)
        self.assertEqual(
            self.client.post(
                reverse("portal:switch_tenant"), {"tenant_id": self.tenant_b}
            ).status_code,
            403,
        )

    @patch("portal.views.FastApiClient.get_active_contingency")
    @patch("portal.views.FastApiClient.list_dtes")
    def test_saas_client_is_strictly_scoped_to_own_tenant(
        self, mock_list_dtes, mock_active_cont
    ):
        mock_list_dtes.return_value = [
            {
                "id": str(uuid.uuid4()),
                "tipoDte": "01",
                "numeroControl": "DTE-01-M001P001-000000000000001",
                "codigoGeneracion": str(uuid.uuid4()).upper(),
                "receptorNombre": "Juan Perez",
                "receptorDocumento": "012345678",
                "montoTotal": "25.00",
                "estado": "Transmitido",
                "fechaEmision": "2026-12-08T10:00:00Z",
            }
        ]
        mock_active_cont.return_value = {"active": False, "eventDetails": None}

        self.client.login(username="cliente_a", password="Password123!")
        resp = self.client.get(reverse("portal:dashboard"))

        self.assertEqual(resp.status_code, 200)
        # Verifica que Django siempre inyectó el tenant_id del cliente A
        mock_list_dtes.assert_called_once_with(self.tenant_a)
        self.assertContains(resp, "Empresa Cliente A")

    @patch("portal.views.FastApiClient.emit_dte")
    def test_emit_dte_forwards_503_hacienda_unavailable(self, mock_emit):
        mock_emit.side_effect = FastApiError(
            "Hacienda API no disponible", status_code=503, error_code="HACIENDA_UNAVAILABLE"
        )
        self.client.login(username="cliente_a", password="Password123!")

        resp = self.client.post(
            reverse("portal:dte_emit"),
            data=json.dumps({"rawDteJson": "{}", "tipoDte": "01", "montoTotal": 10}),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 503)
        self.assertEqual(resp.json()["errorCode"], "HACIENDA_UNAVAILABLE")
        self.assertEqual(mock_emit.call_args[0][0], self.tenant_a)

    @patch("portal.context_processors.FastApiClient.list_tenants")
    @patch("portal.views.FastApiClient.list_tenants")
    def test_superadmin_can_create_saas_client_user(self, mock_v_tenants, mock_cp_tenants):
        tenants_data = [
            {"id": self.tenant_b, "nombreEmisor": "Empresa B S.A.", "nit": "06140000001015", "ambiente": "00"}
        ]
        mock_v_tenants.return_value = tenants_data
        mock_cp_tenants.return_value = tenants_data

        self.client.login(username="admin_global", password="Password123!")
        resp = self.client.post(
            reverse("portal:users_list"),
            {
                "username": "operador_b",
                "email": "op@empresab.sv",
                "password": "StrongPassword99!",
                "role": UserTenantProfile.Role.CLIENT_OPERATOR,
                "tenant_id": self.tenant_b,
            },
        )
        self.assertEqual(resp.status_code, 302)
        profile = UserTenantProfile.objects.get(user__username="operador_b")
        self.assertEqual(str(profile.tenant_id), self.tenant_b)
        self.assertEqual(profile.role, UserTenantProfile.Role.CLIENT_OPERATOR)

    def test_client_operator_cannot_invalidate_or_manage_contingency(self):
        self.client.login(username="operador_a", password="Password123!")

        self.assertEqual(self.client.get(reverse("portal:contingency")).status_code, 403)
        self.assertEqual(
            self.client.post(
                reverse("portal:contingency_quick_start"),
                data=json.dumps({"codigoMotivo": "1"}),
                content_type="application/json",
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                reverse("portal:dte_invalidate"),
                data=json.dumps({"dteId": str(uuid.uuid4())}),
                content_type="application/json",
            ).status_code,
            403,
        )

    def test_login_rate_limit_blocks_after_five_failures(self):
        for _ in range(5):
            r = self.client.post(
                reverse("portal:login"),
                {"username": "cliente_a", "password": "WrongPassword!"},
            )
            self.assertEqual(r.status_code, 200)

        blocked = self.client.post(
            reverse("portal:login"),
            {"username": "cliente_a", "password": "Password123!"},
        )
        self.assertEqual(blocked.status_code, 429)

    @patch("portal.views.FastApiClient.create_tenant")
    @patch("portal.context_processors.FastApiClient.list_tenants")
    def test_oversized_certificate_upload_is_rejected_before_api(
        self, mock_cp_tenants, mock_create
    ):
        mock_cp_tenants.return_value = []
        self.client.login(username="admin_global", password="Password123!")

        huge_cert = SimpleUploadedFile("huge.pfx", b"X" * (300 * 1024))
        resp = self.client.post(
            reverse("portal:tenant_create"),
            {
                "nombre_emisor": "Empresa Test",
                "nit": "06140000001015",
                "nrc": "1234567",
                "cod_actividad": "62010",
                "desc_actividad": "TI",
                "direccion_texto": "San Salvador",
                "telefono": "22223333",
                "correo": "a@b.sv",
                "certificado_password": "pwd",
                "api_password": "pwd",
                "cert_file": huge_cert,
            },
        )
        self.assertEqual(resp.status_code, 200)
        mock_create.assert_not_called()
        self.assertContains(resp, "256 KB")

    @patch("portal.views.FastApiClient.list_events")
    @patch("portal.views.FastApiClient.emit_eret")
    def test_dte2_events_portal_rbac_and_proxy(self, mock_emit_eret, mock_list_events):
        mock_list_events.return_value = []
        mock_emit_eret.return_value = {
            "eventId": str(uuid.uuid4()),
            "tipoEvento": "18",
            "codigoGeneracion": str(uuid.uuid4()).upper(),
            "estado": "Transmitido",
        }

        # Operador puede ver /events/ pero recibe 403 al intentar emitir ERET o EOP
        self.client.login(username="operador_a", password="Password123!")
        self.assertEqual(self.client.get(reverse("portal:events_dte2")).status_code, 200)
        self.assertEqual(
            self.client.post(
                reverse("portal:event_emit_eret"),
                data=json.dumps({"documentosRelacionados": [], "items": []}),
                content_type="application/json",
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                reverse("portal:event_emit_eop"),
                data=json.dumps({"items": []}),
                content_type="application/json",
            ).status_code,
            403,
        )

        # CLIENT_ADMIN sí puede emitir ERET y siempre se inyecta su tenant_a
        self.client.login(username="cliente_a", password="Password123!")
        ok = self.client.post(
            reverse("portal:event_emit_eret"),
            data=json.dumps({"documentosRelacionados": [], "items": []}),
            content_type="application/json",
        )
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(mock_emit_eret.call_args[0][0], self.tenant_a)

    @patch("portal.views.FastApiClient.send_dte_email")
    @patch("portal.views.FastApiClient.get_dte_public_links")
    def test_dte_send_email_and_public_link_scoped_to_tenant(self, mock_links, mock_send):
        dte_id = uuid.uuid4()
        mock_send.return_value = {"sent": True, "recipient": "cliente@sv.com", "provider": "resend"}
        mock_links.return_value = {
            "codigoGeneracion": str(uuid.uuid4()).upper(),
            "token": "a" * 32,
            "pdfUrl": "/public/dte/x?format=pdf",
            "jsonUrl": "/public/dte/x?format=json",
            "ticketUrl": "/public/dte/x?format=ticket",
        }
        self.client.login(username="operador_a", password="Password123!")

        r_mail = self.client.post(
            reverse("portal:dte_send_email", args=[dte_id]),
            data=json.dumps({"email": "cliente@sv.com"}),
            content_type="application/json",
        )
        self.assertEqual(r_mail.status_code, 200)
        self.assertTrue(r_mail.json()["sent"])
        self.assertEqual(mock_send.call_args[0][0], self.tenant_a)

        r_link = self.client.get(reverse("portal:dte_public_link", args=[dte_id]))
        self.assertEqual(r_link.status_code, 200)
        self.assertEqual(mock_links.call_args[0][0], self.tenant_a)
