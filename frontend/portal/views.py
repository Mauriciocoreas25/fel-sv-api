import base64
import json
import uuid

from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core.cache import cache
from django.http import HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from portal import catalogs
from portal.context_processors import get_effective_tenant_id, get_user_profile
from portal.models import UserTenantProfile
from portal.services.fastapi_client import FastApiClient, FastApiError

MAX_CERT_FILE_BYTES = 256 * 1024  # 256 KB máximo permitido
LOGIN_MAX_ATTEMPTS = 5
LOGIN_LOCKOUT_SECONDS = 900  # 15 minutos


def _require_superadmin(request):
    profile = get_user_profile(request.user)
    if not profile or not profile.is_superadmin:
        return False
    return True


def _can_manage_sensitive_ops(request) -> bool:
    """Solo SUPERADMIN y CLIENT_ADMIN pueden invalidar DTEs o activar/detener contingencias."""
    profile = get_user_profile(request.user)
    if not profile:
        return False
    return profile.is_superadmin or profile.role == UserTenantProfile.Role.CLIENT_ADMIN


def login_view(request):
    if request.user.is_authenticated:
        return redirect("portal:dashboard")

    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        password = request.POST.get("password", "")
        ip = request.META.get("REMOTE_ADDR", "unknown")
        rate_key = f"login_fail:{ip}:{username.lower()}"
        attempts = cache.get(rate_key, 0)

        if attempts >= LOGIN_MAX_ATTEMPTS:
            messages.error(
                request,
                "Demasiados intentos fallidos. Su acceso quedó bloqueado temporalmente por 15 minutos.",
            )
            return render(request, "portal/login.html", status=429)

        user = authenticate(request, username=username, password=password)
        if user is not None:
            cache.delete(rate_key)
            login(request, user)
            return redirect("portal:dashboard")

        cache.set(rate_key, attempts + 1, timeout=LOGIN_LOCKOUT_SECONDS)
        messages.error(request, "Usuario o contraseña incorrectos.")

    return render(request, "portal/login.html")


@login_required
def logout_view(request):
    logout(request)
    return redirect("portal:login")


@login_required
@require_POST
def switch_tenant(request):
    if not _require_superadmin(request):
        return HttpResponseForbidden("Solo SuperAdmin puede cambiar de empresa activa.")
    tenant_id = request.POST.get("tenant_id", "").strip()
    if tenant_id:
        request.session["active_tenant_id"] = tenant_id
    return redirect(request.META.get("HTTP_REFERER", "/"))


@login_required
def dashboard(request):
    tenant_id = get_effective_tenant_id(request)
    stats = {
        "transmitted": 0,
        "pending_contingency": 0,
        "rejected": 0,
        "invalidated": 0,
        "contingency_active": False,
        "contingency_details": None,
    }
    api_error = None
    recent_dtes = []

    if tenant_id:
        client = FastApiClient()
        try:
            dtes = client.list_dtes(tenant_id)
            recent_dtes = dtes[:8]
            for d in dtes:
                st = d.get("estado")
                if st == "Transmitido":
                    stats["transmitted"] += 1
                elif st == "Contingencia_Pendiente":
                    stats["pending_contingency"] += 1
                elif st == "Rechazado":
                    stats["rejected"] += 1
                elif st == "Invalidado":
                    stats["invalidated"] += 1

            cont = client.get_active_contingency(tenant_id)
            stats["contingency_active"] = bool(cont.get("active"))
            stats["contingency_details"] = cont.get("eventDetails")
        except FastApiError as exc:
            api_error = exc.message

    return render(
        request,
        "portal/dashboard.html",
        {
            "page_title": "Dashboard Operativo",
            "stats": stats,
            "recent_dtes": recent_dtes,
            "api_error": api_error,
        },
    )


# ---------------------------------------------------------------------------
# Gestión de Empresas / Tenants (Solo SuperAdmin)
# ---------------------------------------------------------------------------
@login_required
def tenants_list(request):
    if not _require_superadmin(request):
        return HttpResponseForbidden("Acceso restringido a administradores de plataforma.")

    client = FastApiClient()
    tenants = []
    try:
        tenants = client.list_tenants()
    except FastApiError as exc:
        messages.error(request, f"No se pudieron cargar las empresas: {exc.message}")

    return render(
        request,
        "portal/tenants_list.html",
        {
            "page_title": "Empresas Emisoras (Tenants)",
            "tenants": tenants,
        },
    )


@login_required
def tenant_create(request):
    if not _require_superadmin(request):
        return HttpResponseForbidden("Acceso restringido a administradores de plataforma.")

    if request.method == "POST":
        cert_file = request.FILES.get("cert_file")
        if not cert_file:
            messages.error(request, "Debe adjuntar el certificado de firma (.crt / .p12 / .pfx).")
        elif cert_file.size > MAX_CERT_FILE_BYTES:
            messages.error(request, "El archivo de certificado excede el tamaño máximo permitido de 256 KB.")
        else:
            cert_b64 = base64.b64encode(cert_file.read()).decode("ascii")
            payload = {
                "nombreEmisor": request.POST.get("nombre_emisor", "").strip(),
                "nombreComercial": request.POST.get("nombre_comercial", "").strip(),
                "nit": request.POST.get("nit", "").strip(),
                "nrc": request.POST.get("nrc", "").strip(),
                "codActividad": request.POST.get("cod_actividad", "").strip(),
                "descActividad": request.POST.get("desc_actividad", "").strip(),
                "catDepartamento": request.POST.get("cat_departamento", "06"),
                "catMunicipio": request.POST.get("cat_municipio", "0614"),
                "direccionTexto": request.POST.get("direccion_texto", "").strip(),
                "ambiente": request.POST.get("ambiente", "00"),
                "canalComercial": request.POST.get("canal_comercial", "HYBRID"),
                "tipoEstablecimiento": request.POST.get("tipo_establecimiento", "01"),
                "codEstableMH": request.POST.get("cod_estable_mh", "M001").strip(),
                "codPuntoVentaMH": request.POST.get("cod_punto_venta_mh", "P001").strip(),
                "telefono": request.POST.get("telefono", "").strip(),
                "correo": request.POST.get("correo", "").strip(),
                "nombreResponsable": request.POST.get("nombre_responsable", "").strip(),
                "tipoDocResponsable": request.POST.get("tipo_doc_responsable", "13"),
                "numeroDocResponsable": request.POST.get("numero_doc_responsable", "").strip(),
                "certificadoPfxBase64": cert_b64,
                "certificadoPassword": request.POST.get("certificado_password", ""),
                "apiPassword": request.POST.get("api_password", ""),
            }
            try:
                res = FastApiClient().create_tenant(payload)
                request.session["active_tenant_id"] = res["tenantId"]
                messages.success(
                    request,
                    f"Empresa registrada y cifrada exitosamente (Tenant ID: {res['tenantId']}).",
                )
                return redirect("portal:tenants_list")
            except FastApiError as exc:
                messages.error(request, f"Error al registrar empresa: {exc.message}")

    return render(
        request,
        "portal/tenant_form.html",
        {
            "page_title": "Registrar Nueva Empresa Emisora",
            "mode": "create",
            "tenant": {},
            "departamentos": catalogs.DEPARTAMENTOS,
            "municipios_by_dept": catalogs.MUNICIPIOS_BY_DEPT,
            "canales": catalogs.CANALES_COMERCIALES,
            "tipos_doc": catalogs.TIPOS_DOCUMENTO,
        },
    )


@login_required
def tenant_edit(request, tenant_id):
    if not _require_superadmin(request):
        return HttpResponseForbidden("Acceso restringido a administradores de plataforma.")

    client = FastApiClient()
    if request.method == "POST":
        payload = {
            "nombreEmisor": request.POST.get("nombre_emisor", "").strip(),
            "nombreComercial": request.POST.get("nombre_comercial", "").strip(),
            "nit": request.POST.get("nit", "").strip(),
            "nrc": request.POST.get("nrc", "").strip(),
            "codActividad": request.POST.get("cod_actividad", "").strip(),
            "descActividad": request.POST.get("desc_actividad", "").strip(),
            "catDepartamento": request.POST.get("cat_departamento", "06"),
            "catMunicipio": request.POST.get("cat_municipio", "0614"),
            "direccionTexto": request.POST.get("direccion_texto", "").strip(),
            "ambiente": request.POST.get("ambiente", "00"),
            "canalComercial": request.POST.get("canal_comercial", "HYBRID"),
            "tipoEstablecimiento": request.POST.get("tipo_establecimiento", "01"),
            "codEstableMH": request.POST.get("cod_estable_mh", "M001").strip(),
            "codPuntoVentaMH": request.POST.get("cod_punto_venta_mh", "P001").strip(),
            "telefono": request.POST.get("telefono", "").strip(),
            "correo": request.POST.get("correo", "").strip(),
            "nombreResponsable": request.POST.get("nombre_responsable", "").strip(),
            "tipoDocResponsable": request.POST.get("tipo_doc_responsable", "13"),
            "numeroDocResponsable": request.POST.get("numero_doc_responsable", "").strip(),
        }
        cert_file = request.FILES.get("cert_file")
        if cert_file:
            if cert_file.size > MAX_CERT_FILE_BYTES:
                messages.error(
                    request, "El archivo de certificado excede el tamaño máximo permitido de 256 KB."
                )
                return redirect("portal:tenant_edit", tenant_id=tenant_id)
            payload["certificadoPfxBase64"] = base64.b64encode(cert_file.read()).decode("ascii")
        if request.POST.get("certificado_password"):
            payload["certificadoPassword"] = request.POST.get("certificado_password")
        if request.POST.get("api_password"):
            payload["apiPassword"] = request.POST.get("api_password")

        try:
            client.update_tenant(str(tenant_id), payload)
            messages.success(request, "Datos de la empresa actualizados correctamente.")
            return redirect("portal:tenants_list")
        except FastApiError as exc:
            messages.error(request, f"Error actualizando empresa: {exc.message}")

    try:
        tenant = client.get_tenant(str(tenant_id))
    except FastApiError as exc:
        messages.error(request, exc.message)
        return redirect("portal:tenants_list")

    return render(
        request,
        "portal/tenant_form.html",
        {
            "page_title": f"Editar Empresa: {tenant.get('nombreEmisor')}",
            "mode": "edit",
            "tenant": tenant,
            "departamentos": catalogs.DEPARTAMENTOS,
            "municipios_by_dept": catalogs.MUNICIPIOS_BY_DEPT,
            "canales": catalogs.CANALES_COMERCIALES,
            "tipos_doc": catalogs.TIPOS_DOCUMENTO,
        },
    )


@login_required
@require_POST
def tenant_rotate_api_key(request, tenant_id):
    if not _require_superadmin(request):
        return HttpResponseForbidden("Acceso restringido a administradores de plataforma.")
    try:
        res = FastApiClient().rotate_api_key(str(tenant_id))
        messages.success(
            request,
            f"Nueva API Key generada (copie y entregue al integrador POS, no se volverá a mostrar): {res['apiKey']}",
        )
    except FastApiError as exc:
        messages.error(request, exc.message)
    return redirect("portal:tenants_list")


@login_required
@require_POST
def tenant_delete(request, tenant_id):
    if not _require_superadmin(request):
        return HttpResponseForbidden("Acceso restringido a administradores de plataforma.")
    try:
        FastApiClient().delete_tenant(str(tenant_id))
        if request.session.get("active_tenant_id") == str(tenant_id):
            request.session.pop("active_tenant_id", None)
        messages.success(request, "Empresa eliminada correctamente.")
    except FastApiError as exc:
        messages.error(request, exc.message)
    return redirect("portal:tenants_list")


# ---------------------------------------------------------------------------
# Gestión de Usuarios SaaS vinculados a Tenants (Solo SuperAdmin)
# ---------------------------------------------------------------------------
@login_required
def users_list(request):
    if not _require_superadmin(request):
        return HttpResponseForbidden("Acceso restringido a administradores de plataforma.")

    tenants = []
    try:
        tenants = FastApiClient().list_tenants()
    except FastApiError:
        pass

    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        email = request.POST.get("email", "").strip()
        password = request.POST.get("password", "")
        role = request.POST.get("role", UserTenantProfile.Role.CLIENT_ADMIN)
        tenant_id_str = request.POST.get("tenant_id", "").strip()

        if not username or not password:
            messages.error(request, "Usuario y contraseña son obligatorios.")
        elif role not in UserTenantProfile.Role.values:
            messages.error(request, "El rol seleccionado no es válido.")
        elif User.objects.filter(username=username).exists():
            messages.error(request, f"El nombre de usuario '{username}' ya existe.")
        elif role != UserTenantProfile.Role.SUPERADMIN and not tenant_id_str:
            messages.error(request, "Los usuarios SaaS deben estar asignados a una Empresa (Tenant).")
        else:
            tenant_uuid = uuid.UUID(tenant_id_str) if tenant_id_str else None
            tenant_name = next(
                (t["nombreEmisor"] for t in tenants if str(t["id"]) == tenant_id_str), ""
            )
            user = User.objects.create_user(username=username, email=email, password=password)
            UserTenantProfile.objects.create(
                user=user,
                role=role,
                tenant_id=tenant_uuid,
                tenant_name=tenant_name,
            )
            messages.success(
                request,
                f"Usuario SaaS '{username}' creado y vinculado a {tenant_name or 'Plataforma Global'}.",
            )
            return redirect("portal:users_list")

    profiles = UserTenantProfile.objects.select_related("user").order_by("-created_at")
    return render(
        request,
        "portal/users_list.html",
        {
            "page_title": "Usuarios del Portal SaaS",
            "profiles": profiles,
            "tenants": tenants,
            "roles": UserTenantProfile.Role.choices,
        },
    )


# ---------------------------------------------------------------------------
# Emisión de DTEs (Clientes SaaS y SuperAdmin)
# ---------------------------------------------------------------------------
@login_required
def dte_emit(request):
    tenant_id = get_effective_tenant_id(request)
    if request.method == "POST":
        if not tenant_id:
            return JsonResponse(
                {"message": "No hay una empresa activa seleccionada."}, status=400
            )
        try:
            body = json.loads(request.body.decode("utf-8"))
        except Exception:
            return JsonResponse({"message": "Payload JSON inválido."}, status=400)

        try:
            result = FastApiClient().emit_dte(tenant_id, body)
            return JsonResponse(result, status=200)
        except FastApiError as exc:
            payload = {"message": exc.message}
            if exc.error_code:
                payload["errorCode"] = exc.error_code
            return JsonResponse(payload, status=exc.status_code)

    tenant_details = {}
    if tenant_id:
        try:
            tenant_details = FastApiClient().get_tenant(tenant_id)
        except FastApiError:
            pass

    return render(
        request,
        "portal/dte_emit.html",
        {
            "page_title": "Emitir Documento Tributario (DTE)",
            "tenant_details": tenant_details,
            "tipos_dte": catalogs.TIPOS_DTE,
            "formas_pago": catalogs.FORMAS_PAGO,
            "departamentos": catalogs.DEPARTAMENTOS,
            "municipios_by_dept": catalogs.MUNICIPIOS_BY_DEPT,
            "tipos_doc": catalogs.TIPOS_DOCUMENTO,
            "motivos_contingencia": catalogs.MOTIVOS_CONTINGENCIA,
        },
    )


# ---------------------------------------------------------------------------
# Contingencia (Offline / Diferido)
# ---------------------------------------------------------------------------
@login_required
def contingency_view(request):
    if not _can_manage_sensitive_ops(request):
        return HttpResponseForbidden(
            "El control de contingencia está restringido a Administradores de Empresa o SuperAdmin."
        )
    tenant_id = get_effective_tenant_id(request)
    client = FastApiClient()

    if request.method == "POST":
        if not tenant_id:
            messages.error(request, "Seleccione una empresa emisora activa.")
            return redirect("portal:contingency")

        action = request.POST.get("action")
        try:
            if action == "start":
                codigo = request.POST.get("codigo_motivo", "3")
                descripcion = request.POST.get("descripcion_motivo", "").strip()
                client.start_contingency(tenant_id, codigo, descripcion)
                messages.warning(
                    request,
                    "Evento de contingencia ACTIVADO. Los DTEs se guardarán en cola local diferida.",
                )
            elif action == "stop":
                client.stop_contingency(tenant_id)
                messages.success(
                    request,
                    "Evento de contingencia FINALIZADO. Celery transmitirá el lote en segundo plano.",
                )
        except FastApiError as exc:
            messages.error(request, exc.message)
        return redirect("portal:contingency")

    active_info = {"active": False, "eventDetails": None}
    history = []
    if tenant_id:
        try:
            active_info = client.get_active_contingency(tenant_id)
            history = client.list_contingency_history(tenant_id)
        except FastApiError as exc:
            messages.error(request, exc.message)

    return render(
        request,
        "portal/contingency.html",
        {
            "page_title": "Control de Contingencia",
            "active_info": active_info,
            "history": history,
            "motivos": catalogs.MOTIVOS_CONTINGENCIA,
        },
    )


@login_required
@require_POST
def contingency_quick_start(request):
    """Endpoint AJAX para abrir contingencia directo desde el modal 503 de emisión."""
    if not _can_manage_sensitive_ops(request):
        return JsonResponse(
            {"message": "Solo Administradores de Empresa pueden activar contingencia."},
            status=403,
        )
    tenant_id = get_effective_tenant_id(request)
    if not tenant_id:
        return JsonResponse({"message": "Sin empresa activa."}, status=400)
    try:
        body = json.loads(request.body.decode("utf-8"))
        res = FastApiClient().start_contingency(
            tenant_id,
            body.get("codigoMotivo", "1"),
            body.get("descripcionMotivo", "No disponibilidad temporal del sistema del MH"),
        )
        return JsonResponse(res, status=200)
    except FastApiError as exc:
        return JsonResponse({"message": exc.message}, status=exc.status_code)


# ---------------------------------------------------------------------------
# Explorador DTE, Descargas y Modal de Invalidación
# ---------------------------------------------------------------------------
@login_required
def explorer_view(request):
    tenant_id = get_effective_tenant_id(request)
    dtes = []
    tenant_details = {}

    if tenant_id:
        client = FastApiClient()
        try:
            dtes = client.list_dtes(tenant_id)
            tenant_details = client.get_tenant(tenant_id)
        except FastApiError as exc:
            messages.error(request, exc.message)

    return render(
        request,
        "portal/explorer.html",
        {
            "page_title": "Explorador de DTEs",
            "dtes": dtes,
            "tenant_details": tenant_details,
            "tipos_anulacion": catalogs.TIPOS_ANULACION,
            "tipos_doc": catalogs.TIPOS_DOCUMENTO,
        },
    )


@login_required
def dte_download(request, dte_id, kind):
    if kind not in ("pdf", "ticket", "json"):
        return HttpResponse(status=400)
    tenant_id = get_effective_tenant_id(request)
    if not tenant_id:
        return HttpResponseForbidden("Sin empresa activa.")

    client = FastApiClient()
    # Verificar que el DTE pertenezca al tenant del usuario autenticado
    try:
        dtes = client.list_dtes(tenant_id)
        if not any(str(d["id"]) == str(dte_id) for d in dtes):
            return HttpResponseForbidden("No tiene permiso para descargar este documento.")
        content, content_type = client.download_dte_artifact(tenant_id, str(dte_id), kind)
    except FastApiError as exc:
        return HttpResponse(exc.message, status=exc.status_code)

    ext = "json" if kind == "json" else "pdf"
    prefix = "DTE_Ticket" if kind == "ticket" else "DTE"
    resp = HttpResponse(content, content_type=content_type)
    resp["Content-Disposition"] = f'inline; filename="{prefix}_{dte_id}.{ext}"'
    return resp


@login_required
@require_POST
def dte_invalidate(request):
    if not _can_manage_sensitive_ops(request):
        return JsonResponse(
            {"message": "La invalidación de DTEs está restringida a Administradores de Empresa."},
            status=403,
        )
    tenant_id = get_effective_tenant_id(request)
    if not tenant_id:
        return JsonResponse({"message": "Sin empresa activa."}, status=400)
    try:
        body = json.loads(request.body.decode("utf-8"))
        res = FastApiClient().invalidate_dte(tenant_id, body)
        return JsonResponse(res, status=200)
    except FastApiError as exc:
        return JsonResponse({"message": exc.message}, status=exc.status_code)


# ---------------------------------------------------------------------------
# Eventos Oficiales DTE 2.0 (ERET 18, EOP 17) y Consulta directa MH
# ---------------------------------------------------------------------------
@login_required
def events_dte2_view(request):
    tenant_id = get_effective_tenant_id(request)
    events = []
    if tenant_id:
        try:
            events = FastApiClient().list_events(tenant_id)
        except FastApiError as exc:
            messages.error(request, exc.message)

    return render(
        request,
        "portal/events_dte2.html",
        {
            "page_title": "Eventos DTE 2.0 (Retorno y Operaciones Especiales)",
            "events": events,
            "operaciones_especiales": catalogs.OPERACIONES_ESPECIALES,
            "tipos_doc": catalogs.TIPOS_DOCUMENTO,
            "tipos_regimen": catalogs.TIPOS_REGIMEN,
            "tipos_dte": catalogs.TIPOS_DTE,
            "tipos_evento": catalogs.TIPOS_EVENTO_DTE2,
        },
    )


@login_required
@require_POST
def event_emit_eret(request):
    """Emite un Evento de Retorno (ERET tipoEvento '18' v1)."""
    if not _can_manage_sensitive_ops(request):
        return JsonResponse(
            {"message": "La emisión de Eventos de Retorno está restringida a Administradores."},
            status=403,
        )
    tenant_id = get_effective_tenant_id(request)
    if not tenant_id:
        return JsonResponse({"message": "Sin empresa activa."}, status=400)
    try:
        body = json.loads(request.body.decode("utf-8"))
    except Exception:
        return JsonResponse({"message": "Payload JSON inválido."}, status=400)
    try:
        res = FastApiClient().emit_eret(tenant_id, body)
        return JsonResponse(res, status=200)
    except FastApiError as exc:
        payload = {"message": exc.message}
        if exc.error_code:
            payload["errorCode"] = exc.error_code
        return JsonResponse(payload, status=exc.status_code)


@login_required
@require_POST
def event_emit_eop(request):
    """Emite un Evento de Operaciones Especiales (EOP tipoEvento '17' v1)."""
    if not _can_manage_sensitive_ops(request):
        return JsonResponse(
            {"message": "La emisión de Eventos de Operaciones Especiales está restringida a Administradores."},
            status=403,
        )
    tenant_id = get_effective_tenant_id(request)
    if not tenant_id:
        return JsonResponse({"message": "Sin empresa activa."}, status=400)
    try:
        body = json.loads(request.body.decode("utf-8"))
    except Exception:
        return JsonResponse({"message": "Payload JSON inválido."}, status=400)
    try:
        res = FastApiClient().emit_eop(tenant_id, body)
        return JsonResponse(res, status=200)
    except FastApiError as exc:
        payload = {"message": exc.message}
        if exc.error_code:
            payload["errorCode"] = exc.error_code
        return JsonResponse(payload, status=exc.status_code)


@login_required
@require_POST
def dte_consult(request):
    """Consulta el estado oficial de un DTE o Evento en los servidores del MH."""
    tenant_id = get_effective_tenant_id(request)
    if not tenant_id:
        return JsonResponse({"message": "Sin empresa activa."}, status=400)
    try:
        body = json.loads(request.body.decode("utf-8"))
    except Exception:
        return JsonResponse({"message": "Payload JSON inválido."}, status=400)
    try:
        res = FastApiClient().consult_dte(tenant_id, body)
        return JsonResponse(res, status=200)
    except FastApiError as exc:
        return JsonResponse({"message": exc.message}, status=exc.status_code)


@login_required
@require_POST
def dte_send_email(request, dte_id):
    """Envía o reenvía manualmente el .json oficial y .pdf al correo del receptor."""
    tenant_id = get_effective_tenant_id(request)
    if not tenant_id:
        return JsonResponse({"message": "Sin empresa activa."}, status=400)
    try:
        body = json.loads(request.body.decode("utf-8")) if request.body else {}
    except Exception:
        return JsonResponse({"message": "Payload JSON inválido."}, status=400)
    try:
        email = (body.get("email") or "").strip() or None
        res = FastApiClient().send_dte_email(tenant_id, str(dte_id), email=email)
        return JsonResponse(res, status=200)
    except FastApiError as exc:
        return JsonResponse({"message": exc.message}, status=exc.status_code)


@login_required
def dte_public_link(request, dte_id):
    """Obtiene los enlaces públicos firmados HMAC para entregar a clientes sin correo."""
    tenant_id = get_effective_tenant_id(request)
    if not tenant_id:
        return JsonResponse({"message": "Sin empresa activa."}, status=400)
    try:
        res = FastApiClient().get_dte_public_links(tenant_id, str(dte_id))
        return JsonResponse(res, status=200)
    except FastApiError as exc:
        return JsonResponse({"message": exc.message}, status=exc.status_code)
