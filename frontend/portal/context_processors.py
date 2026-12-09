from typing import Any

from portal.models import UserTenantProfile
from portal.services.fastapi_client import FastApiClient, FastApiError


def get_user_profile(user) -> UserTenantProfile | None:
    if not user or not user.is_authenticated:
        return None
    try:
        return user.tenant_profile
    except UserTenantProfile.DoesNotExist:
        if user.is_superuser:
            profile, _ = UserTenantProfile.objects.get_or_create(
                user=user,
                defaults={"role": UserTenantProfile.Role.SUPERADMIN},
            )
            return profile
        return None


def get_effective_tenant_id(request) -> str | None:
    """Resuelve el tenant activo aplicando aislamiento estricto por rol.

    - Si es SUPERADMIN: usa el inquilino seleccionado en sesión (`active_tenant_id`).
    - Si es CLIENT_ADMIN / CLIENT_OPERATOR: SIEMPRE fuerza su `profile.tenant_id`.
    """
    profile = get_user_profile(request.user)
    if profile is None:
        return None
    if profile.is_superadmin:
        return request.session.get("active_tenant_id")
    return str(profile.tenant_id) if profile.tenant_id else None


def portal_context(request) -> dict[str, Any]:
    if not request.user.is_authenticated:
        return {}

    profile = get_user_profile(request.user)
    is_superadmin = bool(profile and profile.is_superadmin)
    active_tenant_id = get_effective_tenant_id(request)
    tenants_list: list[dict[str, Any]] = []
    active_tenant_name = profile.tenant_name if profile else ""

    if is_superadmin:
        try:
            tenants_list = FastApiClient().list_tenants()
            if not active_tenant_id and tenants_list:
                active_tenant_id = str(tenants_list[0]["id"])
                request.session["active_tenant_id"] = active_tenant_id
            for t in tenants_list:
                if str(t["id"]) == str(active_tenant_id):
                    active_tenant_name = t.get("nombreEmisor", "")
                    break
        except FastApiError:
            tenants_list = []

    return {
        "user_profile": profile,
        "is_superadmin": is_superadmin,
        "can_manage_sensitive_ops": bool(
            profile and (profile.is_superadmin or profile.role == UserTenantProfile.Role.CLIENT_ADMIN)
        ),
        "active_tenant_id": active_tenant_id,
        "active_tenant_name": active_tenant_name,
        "all_tenants": tenants_list,
    }
