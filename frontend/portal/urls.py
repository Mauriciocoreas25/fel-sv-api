from django.urls import path

from portal import views

app_name = "portal"

urlpatterns = [
    path("login/", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("switch-tenant/", views.switch_tenant, name="switch_tenant"),
    path("", views.dashboard, name="dashboard"),
    # Administración de Tenants (SuperAdmin)
    path("tenants/", views.tenants_list, name="tenants_list"),
    path("tenants/new/", views.tenant_create, name="tenant_create"),
    path("tenants/<uuid:tenant_id>/edit/", views.tenant_edit, name="tenant_edit"),
    path("tenants/<uuid:tenant_id>/api-key/", views.tenant_rotate_api_key, name="tenant_rotate_api_key"),
    path("tenants/<uuid:tenant_id>/delete/", views.tenant_delete, name="tenant_delete"),
    # Administración de Usuarios SaaS (SuperAdmin)
    path("users/", views.users_list, name="users_list"),
    # Operación Tributaria (Clientes SaaS y SuperAdmin)
    path("dtes/emit/", views.dte_emit, name="dte_emit"),
    path("dtes/consult/", views.dte_consult, name="dte_consult"),
    path("dtes/<uuid:dte_id>/send-email/", views.dte_send_email, name="dte_send_email"),
    path("dtes/<uuid:dte_id>/public-link/", views.dte_public_link, name="dte_public_link"),
    path("dtes/<uuid:dte_id>/<str:kind>/", views.dte_download, name="dte_download"),
    path("dtes/invalidate/", views.dte_invalidate, name="dte_invalidate"),
    path("events/", views.events_dte2_view, name="events_dte2"),
    path("events/eret/", views.event_emit_eret, name="event_emit_eret"),
    path("events/eop/", views.event_emit_eop, name="event_emit_eop"),
    path("contingency/", views.contingency_view, name="contingency"),
    path("contingency/quick-start/", views.contingency_quick_start, name="contingency_quick_start"),
    path("explorer/", views.explorer_view, name="explorer"),
]
