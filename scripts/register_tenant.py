"""Script asistente para registrar un emisor (Tenant) y cargar su certificado digital
(.crt XML <CertificadoMH> o .p12/.pfx) directamente en tu API FastAPI desplegada en Vercel.

Uso:
    python scripts/register_tenant.py

Nunca guarda ni sube el certificado al repositorio; lo envía por HTTPS hacia POST /api/Tenants,
donde FastAPI lo cifra con AES-256-GCM y lo almacena en Supabase (felsv.tenants).
"""

from __future__ import annotations

import base64
import getpass
import json
from pathlib import Path
import sys

import httpx


def ask(prompt: str, default: str = "", required: bool = True) -> str:
    suffix = f" [{default}]" if default else ""
    while True:
        val = input(f"{prompt}{suffix}: ").strip()
        if not val and default:
            return default
        if val or not required:
            return val
        print("  -> Este campo es obligatorio.")


def main() -> None:
    print("=== FEL-SV · Registro de Emisor en API Vercel ===\n")
    api_url = ask("URL base de tu API en Vercel (ej. https://felsv-api.vercel.app)").rstrip("/")
    internal_secret = getpass.getpass("INTERNAL_SERVICE_SECRET configurado en Vercel: ").strip()
    if not internal_secret:
        print("Error: INTERNAL_SERVICE_SECRET es obligatorio.")
        sys.exit(1)

    cert_path_str = ask("Ruta local del certificado (.crt XML de Hacienda o .p12/.pfx)").strip('"')
    cert_path = Path(cert_path_str)
    if not cert_path.is_file():
        print(f"Error: no se encontró el archivo '{cert_path}'.")
        sys.exit(1)
    cert_bytes = cert_path.read_bytes()
    if len(cert_bytes) > 256 * 1024:
        print("Error: el certificado supera el límite de 256 KB.")
        sys.exit(1)
    cert_b64 = base64.b64encode(cert_bytes).decode("ascii")

    print("\n--- Datos Fiscales del Emisor ---")
    nombre_emisor = ask("Nombre / Razón Social")
    nombre_comercial = ask("Nombre Comercial", default=nombre_emisor)
    nit = ask("NIT (sin guiones, 14 o 9 dígitos)").replace("-", "")
    nrc = ask("NRC (sin guiones)").replace("-", "")
    cod_actividad = ask("Código Actividad Económica CAT-019 (ej. 47520)")
    desc_actividad = ask("Descripción Actividad Económica")
    cat_departamento = ask("Departamento CAT-012 (2 dígitos, ej. 12 San Miguel / 06 San Salvador)", default="12")
    cat_municipio = ask("Municipio/Distrito 4 dígitos (ej. 1217 San Miguel / 0614 San Salvador)", default="1217")
    direccion_texto = ask("Dirección exacta")
    telefono = ask("Teléfono (8 dígitos, sin guiones)").replace("-", "")
    correo = ask("Correo electrónico del emisor")
    cod_estable = ask("Código Establecimiento MH", default="M001")
    cod_pv = ask("Código Punto de Venta MH", default="P001")
    ambiente = ask("Ambiente MH (00=Pruebas, 01=Producción)", default="00")

    print("\n--- Responsable (Contingencias / Invalidaciones) ---")
    nombre_resp = ask("Nombre completo del responsable", default=nombre_emisor)
    tipo_doc_resp = ask("Tipo documento responsable (13=DUI, 36=NIT)", default="13")
    num_doc_resp = ask("Número documento responsable (sin guiones)").replace("-", "")

    print("\n--- Credenciales del Ministerio de Hacienda ---")
    cert_pwd = getpass.getpass("Contraseña Privada del Certificado de Firma: ")
    api_pwd = getpass.getpass("Clave API del Portal de Hacienda: ")

    payload = {
        "nombreEmisor": nombre_emisor,
        "nombreComercial": nombre_comercial,
        "nit": nit,
        "nrc": nrc,
        "certificadoPfxBase64": cert_b64,
        "certificadoPassword": cert_pwd,
        "apiPassword": api_pwd,
        "ambiente": ambiente,
        "canalComercial": "API_ONLY",
        "nombreResponsable": nombre_resp,
        "tipoDocResponsable": tipo_doc_resp,
        "numeroDocResponsable": num_doc_resp,
        "tipoEstablecimiento": "01",
        "codEstableMH": cod_estable,
        "codPuntoVentaMH": cod_pv,
        "codActividad": cod_actividad,
        "descActividad": desc_actividad,
        "catDepartamento": cat_departamento,
        "catMunicipio": cat_municipio,
        "direccionTexto": direccion_texto,
        "telefono": telefono,
        "correo": correo,
    }

    headers = {
        "Content-Type": "application/json",
        "X-Internal-Service-Secret": internal_secret,
    }

    print(f"\nEnviando registro a {api_url}/api/Tenants ...")
    with httpx.Client(timeout=30.0) as client:
        resp = client.post(f"{api_url}/api/Tenants", headers=headers, json=payload)
        if not resp.is_success:
            print(f"\nERROR HTTP {resp.status_code}:\n{resp.text}")
            sys.exit(1)

        data = resp.json()
        tenant_id = data["tenantId"]
        print("\n✅ EMISOR REGISTRADO Y CERTIFICADO CIFRADO EN SUPABASE!")
        print(f"   X-Tenant-Id: {tenant_id}")

        gen_key = input("\n¿Desea generar inmediatamente una X-API-Key comercial para el PDV C#? [S/n]: ").strip().lower()
        if gen_key in ("", "s", "si", "sí", "y", "yes"):
            k_resp = client.post(f"{api_url}/api/Tenants/{tenant_id}/api-key", headers=headers)
            if k_resp.is_success:
                k_data = k_resp.json()
                print("\n🔑 X-API-Key generada (¡guárdela ahora, no se vuelve a mostrar!):")
                print(f"   X-API-Key:   {k_data['apiKey']}")
            else:
                print(f"No se pudo generar la API Key (HTTP {k_resp.status_code}): {k_resp.text}")

    print("\nConfigura estos encabezados en tu PDV C# apuntando a:")
    print(f"   Base URL:    {api_url}")
    print(f"   X-Tenant-Id: {tenant_id}")


if __name__ == "__main__":
    main()
