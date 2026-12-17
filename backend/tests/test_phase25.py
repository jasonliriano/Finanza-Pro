"""Fase 25: perfil de empresa + almacenamiento de archivos (logo).

Cubre:
- GET/PUT /api/company/profile: solo company_admin (superadmin → 403);
  validación de teléfono/email/website; "" limpia campos.
- POST/DELETE /api/company/logo: subida con validación MIME + magic bytes
  + tamaño (413/415); reemplazo borra el binario anterior; aislamiento
  multi-tenant en GET /api/files/{id} (otro tenant → 404).
- db.ensure_columns: ALTER idempotente para BDs con esquema antiguo.
- Auditoría: las operaciones de perfil/logo registran entradas.
"""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import create_engine, inspect, select, text

from app.config import settings
from tests.conftest import auth_header

# PNG mínimo válido para las pruebas (la firma mágica es lo que se verifica).
_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
_JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# --------------------------------------------------------------------------
# Perfil de empresa
# --------------------------------------------------------------------------

def test_profile_update_and_read(company_a, client):
    token = company_a["access_token"]
    # GET inicial: todo vacío/None.
    r = client.get("/api/company/profile", headers=_headers(token))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["phone"] is None and body["email"] is None
    assert body["logo_asset_id"] is None

    # PUT completo.
    r = client.put("/api/company/profile", headers=_headers(token), json={
        "phone": "809-555-0100",
        "address": "Av. Winston Churchill 123, Santo Domingo",
        "email": "contacto@example.com",
        "website": "https://www.example.com",
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["phone"] == "809-555-0100"
    assert body["email"] == "contacto@example.com"
    assert body["website"] == "https://www.example.com"

    # Persistencia vía GET.
    r = client.get("/api/company/profile", headers=_headers(token))
    assert r.status_code == 200
    assert r.json()["address"] == "Av. Winston Churchill 123, Santo Domingo"

    # "" limpia un campo (el formulario del panel envía cadenas vacías).
    r = client.put("/api/company/profile", headers=_headers(token),
                   json={"phone": "", "address": None,
                         "email": None, "website": None})
    assert r.status_code == 200, r.text
    assert r.json()["phone"] is None


def test_profile_validation(company_a, client):
    token = company_a["access_token"]
    # Teléfono con letras → 422 (patrón dígitos + separadores).
    r = client.put("/api/company/profile", headers=_headers(token),
                   json={"phone": "abc-123"})
    assert r.status_code == 422
    # Email inválido → 422.
    r = client.put("/api/company/profile", headers=_headers(token),
                   json={"email": "no-es-email"})
    assert r.status_code == 422


def test_profile_superadmin_forbidden(company_a, client, superadmin_token):
    """El superadmin global (company_id NULL) no tiene empresa propia."""
    r = client.get("/api/company/profile",
                   headers=_headers(superadmin_token))
    assert r.status_code == 403
    r = client.put("/api/company/profile", headers=_headers(superadmin_token),
                   json={"phone": "809-000-0000"})
    assert r.status_code == 403


def test_profile_other_company_isolated(company_a, company_b, client):
    """Las empresas no ven el perfil de la otra (cada una ve el suyo)."""
    tok_a, tok_b = company_a["access_token"], company_b["access_token"]
    client.put("/api/company/profile", headers=_headers(tok_a),
               json={"phone": "809-111-1111"})
    client.put("/api/company/profile", headers=_headers(tok_b),
               json={"phone": "809-222-2222"})
    assert client.get("/api/company/profile",
                      headers=_headers(tok_a)).json()["phone"] == "809-111-1111"
    assert client.get("/api/company/profile",
                      headers=_headers(tok_b)).json()["phone"] == "809-222-2222"


def test_profile_update_audited(company_a, client):
    token = company_a["access_token"]
    client.put("/api/company/profile", headers=_headers(token),
               json={"phone": "809-333-3333"})
    r = client.get("/api/audit/logs", headers=_headers(token),
                   params={"q": "company.profile_update"})
    assert r.status_code == 200, r.text
    rows = r.json()
    assert rows, "debe existir entrada de auditoría de perfil"


# --------------------------------------------------------------------------
# Logo: subida, reemplazo, borrado, aislamiento
# --------------------------------------------------------------------------

def test_logo_upload_replace_and_serve(company_a, client):
    token = company_a["access_token"]
    # Subida PNG.
    r = client.post("/api/company/logo", headers=_headers(token),
                    files={"file": ("logo.png", _PNG, "image/png")})
    assert r.status_code == 200, r.text
    asset_id = r.json()["logo_asset_id"]
    assert asset_id

    # El binario se sirve autenticado con el content-type correcto.
    r = client.get(f"/api/files/{asset_id}", headers=_headers(token))
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/png"
    assert r.content == _PNG

    # Reemplazo: el binario anterior debe borrarse del disco.
    from app.db import SessionLocal
    from app import models
    db = SessionLocal()
    try:
        old = db.get(models.CompanyFile, asset_id)
        assert old is not None
        from app.services.files import company_dir
        old_path = company_dir(company_a["company_id"]) / old.stored_name
        assert old_path.is_file()
        old_stored = old.stored_name
    finally:
        db.close()

    r = client.post("/api/company/logo", headers=_headers(token),
                    files={"file": ("otro.jpg", _JPEG, "image/jpeg")})
    assert r.status_code == 200, r.text
    new_id = r.json()["logo_asset_id"]
    assert new_id != asset_id
    from app.services.files import company_dir
    assert not (company_dir(company_a["company_id"]) / old_stored).exists()
    # El nuevo se sirve.
    r = client.get(f"/api/files/{new_id}", headers=_headers(token))
    assert r.status_code == 200 and r.content == _JPEG


def test_logo_isolation_between_companies(company_a, company_b, client):
    """Otro tenant recibe 404 (no 403) al pedir el logo ajeno."""
    tok_a, tok_b = company_a["access_token"], company_b["access_token"]
    r = client.post("/api/company/logo", headers=_headers(tok_a),
                    files={"file": ("logo.png", _PNG, "image/png")})
    assert r.status_code == 200
    asset_id = r.json()["logo_asset_id"]
    # Empresa B (autenticada) no ve el archivo de A.
    r = client.get(f"/api/files/{asset_id}", headers=_headers(tok_b))
    assert r.status_code == 404
    # Sin token tampoco.
    r = client.get(f"/api/files/{asset_id}")
    assert r.status_code in (401, 403)


def test_logo_rejects_bad_content_and_size(company_a, client):
    token = company_a["access_token"]
    # Content-Type de imagen pero bytes que no son imagen → 415.
    r = client.post("/api/company/logo", headers=_headers(token),
                    files={"file": ("fake.png", b"MZ\x90\x00 exe",
                                     "image/png")})
    assert r.status_code == 415
    # Tipo no permitido (aunque los bytes fueran imagen) → 415.
    r = client.post("/api/company/logo", headers=_headers(token),
                    files={"file": ("doc.pdf", _PNG, "application/pdf")})
    assert r.status_code == 415
    # Excede max_upload_bytes → 413.
    big = _PNG + b"\x00" * (settings.max_upload_bytes + 1)
    r = client.post("/api/company/logo", headers=_headers(token),
                    files={"file": ("big.png", big, "image/png")})
    assert r.status_code == 413


def test_logo_delete(company_a, client):
    token = company_a["access_token"]
    r = client.post("/api/company/logo", headers=_headers(token),
                    files={"file": ("logo.png", _PNG, "image/png")})
    assert r.status_code == 200
    asset_id = r.json()["logo_asset_id"]
    assert asset_id
    r = client.delete("/api/company/logo", headers=_headers(token))
    assert r.status_code == 200, r.text
    assert r.json()["logo_asset_id"] is None
    # El binario borrado ya no se sirve (404).
    r = client.get(f"/api/files/{asset_id}", headers=_headers(token))
    assert r.status_code == 404


# --------------------------------------------------------------------------
# db.ensure_columns: ALTER idempotente para esquemas antiguos
# --------------------------------------------------------------------------

def test_ensure_columns_adds_missing_columns(tmp_path):
    """Simula una BD con el esquema antiguo de companies y verifica el ALTER."""
    from app.db import ensure_columns
    db_path = tmp_path / "old.db"
    eng = create_engine(f"sqlite:///{db_path}")
    # Esquema "antiguo": companies sin las columnas Fase 25.
    with eng.begin() as conn:
        conn.execute(text(
            "CREATE TABLE companies (id VARCHAR(32) PRIMARY KEY, "
            "name VARCHAR(200) NOT NULL)"))
    ensure_columns(eng)
    cols = {c["name"] for c in inspect(eng).get_columns("companies")}
    assert {"phone", "address", "email", "website",
            "logo_asset_id"} <= cols
    # Idempotente: una segunda pasada no falla ni duplica.
    ensure_columns(eng)
    cols2 = [c["name"] for c in inspect(eng).get_columns("companies")]
    assert len(cols2) == len(set(cols2))


# --------------------------------------------------------------------------
# Fase 3: garantías — campos en solicitudes + fotos de collateral
# --------------------------------------------------------------------------

from tests.test_phase24 import (_make_code, _portal_application,  # noqa: E402
                                _register_client)


def _collateral_payload(**overrides) -> dict:
    base = {
        "collateral_type": "vehiculo",
        "collateral_description": "Vehículo año 2020, placa A123456",
        "collateral_value": "350000.00",
        "collateral_reference": "PLACA-A123456",
    }
    base.update(overrides)
    return base


def test_portal_application_carries_collateral_fields(client, company_a,
                                                      request):
    """El cliente elige la garantía al aplicar; el contrato la ecoa."""
    ha = auth_header(company_a["access_token"])
    token = _register_client(client, request, _make_code(client, ha))
    ht = _headers(token)
    r = client.post("/api/portal/applications", headers=ht, json=(
        _portal_application(**_collateral_payload())))
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["collateral_type"] == "vehiculo"
    assert body["collateral_description"] == "Vehículo año 2020, placa A123456"
    # El contrato JSON de dinero es string (nunca float).
    assert body["collateral_value"] == "350000.00"
    assert body["collateral_reference"] == "PLACA-A123456"

    # El staff ve la garantía en el listado de solicitudes.
    r = client.get("/api/applications", headers=ha)
    assert r.status_code == 200, r.text
    rows = r.json()
    assert rows and rows[0]["collateral_type"] == "vehiculo"

    # Sin garantía: los campos son opcionales (None).
    r = client.post("/api/portal/applications", headers=ht, json=(
        _portal_application(document_number="00124681099")))
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["collateral_type"] is None
    assert body["collateral_value"] is None


def test_public_application_carries_collateral_fields(client, company_a):
    """El enlace público también acepta el bloque de garantía."""
    ha = auth_header(company_a["access_token"])
    r = client.get("/api/applications/public-link", headers=ha)
    assert r.status_code == 200, r.text
    token = r.json()["token"]
    payload = _portal_application(**_collateral_payload())
    # El enlace público exige las condiciones solicitadas por el cliente.
    payload.update({"interest_type": "outstanding", "rate_pct": "12",
                    "rate_basis": "annual", "periodicity": "monthly",
                    "method": "french"})
    r = client.post(f"/api/public/applications/{token}", json=payload)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["collateral_type"] == "vehiculo"
    assert body["collateral_value"] == "350000.00"


def test_portal_collateral_image_upload_list_and_serve(client, company_a,
                                                        request):
    """Subida multipart del portal: lista, se sirve autenticado y valida."""
    ha = auth_header(company_a["access_token"])
    token = _register_client(client, request, _make_code(client, ha))
    ht = _headers(token)
    r = client.post("/api/portal/applications", headers=ht, json=(
        _portal_application(**_collateral_payload())))
    assert r.status_code == 201, r.text
    app_id = r.json()["id"]

    # Subida de 2 imágenes (multipart, campo "files").
    r = client.post(
        f"/api/portal/applications/{app_id}/collateral-images",
        headers=ht,
        files=[("files", ("foto.png", _PNG, "image/png")),
               ("files", ("foto.jpg", _JPEG, "image/jpeg"))])
    assert r.status_code == 201, r.text
    assets = r.json()
    assert len(assets) == 2
    assert {a["kind"] for a in assets} == {"collateral_image"}
    assert all(a["application_id"] == app_id for a in assets)
    assert all(a["collateral_id"] is None for a in assets)  # aún no aprobada

    # Listado por el propietario.
    r = client.get(f"/api/portal/applications/{app_id}/collateral-images",
                   headers=ht)
    assert r.status_code == 200, r.text
    assert len(r.json()) == 2

    # Cada imagen se sirve autenticada con su content-type.
    png_id = next(a["id"] for a in assets if a["content_type"] == "image/png")
    r = client.get(f"/api/files/{png_id}", headers=ht)
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/png"
    assert r.content == _PNG


def test_portal_collateral_image_validation(client, company_a, request):
    """Mismo validador que el logo: MIME + magic bytes + tamaño + límite."""
    ha = auth_header(company_a["access_token"])
    token = _register_client(client, request, _make_code(client, ha))
    ht = _headers(token)
    r = client.post("/api/portal/applications", headers=ht, json=(
        _portal_application()))
    app_id = r.json()["id"]

    # Bytes que no son imagen pero MIME fingido → 415.
    r = client.post(f"/api/portal/applications/{app_id}/collateral-images",
                    headers=ht,
                    files=[("files", ("fake.png", b"MZ\x90\x00", "image/png"))])
    assert r.status_code == 415
    # Excede max_upload_bytes → 413.
    big = _PNG + b"\x00" * (settings.max_upload_bytes + 1)
    r = client.post(f"/api/portal/applications/{app_id}/collateral-images",
                    headers=ht,
                    files=[("files", ("big.png", big, "image/png"))])
    assert r.status_code == 413
    # Más del límite de fotos por solicitud → 400.
    many = [("files", (f"f{i}.png", _PNG, "image/png"))
            for i in range(settings.max_collateral_images + 1)]
    r = client.post(f"/api/portal/applications/{app_id}/collateral-images",
                    headers=ht, files=many)
    assert r.status_code == 400


def test_portal_collateral_image_isolation(client, company_a, company_b,
                                           request):
    """Cross-company y solicitud ajena → 404 (no se confirma existencia)."""
    ha = auth_header(company_a["access_token"])
    hb = auth_header(company_b["access_token"])
    token_a = _register_client(client, request, _make_code(client, ha))
    token_b = _register_client(client, request, _make_code(client, hb),
                               prefix="cliente-b")
    r = client.post("/api/portal/applications", headers=_headers(token_a),
                    json=_portal_application())
    app_id = r.json()["id"]

    # Cliente de la OTRA empresa: 404 al subir/listar la solicitud ajena.
    r = client.post(f"/api/portal/applications/{app_id}/collateral-images",
                    headers=_headers(token_b),
                    files=[("files", ("x.png", _PNG, "image/png"))])
    assert r.status_code == 404
    r = client.get(f"/api/portal/applications/{app_id}/collateral-images",
                   headers=_headers(token_b))
    assert r.status_code == 404

    # Otro cliente de la MISMA empresa (otro email): también 404.
    token_c = _register_client(client, request, _make_code(client, ha),
                                prefix="cliente-c")
    r = client.get(f"/api/portal/applications/{app_id}/collateral-images",
                   headers=_headers(token_c))
    assert r.status_code == 404


def test_approval_materializes_collateral_and_relinks_images(client,
                                                             company_a,
                                                             request):
    """Al aprobar, la garantía declarada se materializa y absorbe las fotos."""
    from app import models
    from app.db import SessionLocal
    ha = auth_header(company_a["access_token"])
    token = _register_client(client, request, _make_code(client, ha))
    ht = _headers(token)
    r = client.post("/api/portal/applications", headers=ht, json=(
        _portal_application(**_collateral_payload())))
    app_id = r.json()["id"]

    # El cliente sube fotos antes de la aprobación.
    r = client.post(f"/api/portal/applications/{app_id}/collateral-images",
                    headers=ht,
                    files=[("files", ("auto.png", _PNG, "image/png"))])
    assert r.status_code == 201, r.text
    asset_id = r.json()[0]["id"]

    # Aprobación → Collateral (active) + re-vínculo de las fotos.
    r = client.post(f"/api/applications/{app_id}/approve", headers=ha,
                    json={})
    assert r.status_code == 200, r.text
    loan_id = r.json()["loan_id"]

    with SessionLocal() as db:
        col = db.scalar(
            select(models.Collateral).where(
                models.Collateral.loan_id == loan_id))
        assert col is not None
        assert col.status == "active"
        assert col.type == "vehiculo"
        assert col.reference == "PLACA-A123456"
        from decimal import Decimal
        assert col.estimated_value == Decimal("350000.00")
        file_row = db.get(models.CompanyFile, asset_id)
        assert file_row.collateral_id == col.id

    # El staff ve la garantía y sus fotos vía los endpoints de collateral.
    r = client.get(f"/api/loans/{loan_id}/collaterals", headers=ha)
    assert r.status_code == 200, r.text
    cols = r.json()
    assert len(cols) == 1
    cid = cols[0]["id"]
    r = client.get(f"/api/loans/{loan_id}/collaterals/{cid}/images",
                   headers=ha)
    assert r.status_code == 200, r.text
    imgs = r.json()
    assert len(imgs) == 1 and imgs[0]["id"] == asset_id
    assert imgs[0]["collateral_id"] == cid

    # Subida posterior desde el portal: ya queda ligada a la garantía activa.
    r = client.post(f"/api/portal/applications/{app_id}/collateral-images",
                    headers=ht,
                    files=[("files", ("extra.jpg", _JPEG, "image/jpeg"))])
    assert r.status_code == 201, r.text
    assert r.json()[0]["collateral_id"] == cid


def test_approval_without_collateral_still_works(client, company_a, request):
    """Sin garantía declarada la aprobación no crea Collateral."""
    ha = auth_header(company_a["access_token"])
    token = _register_client(client, request, _make_code(client, ha))
    r = client.post("/api/portal/applications", headers=_headers(token),
                    json=_portal_application())
    assert r.status_code == 201, r.text
    r = client.post(f"/api/applications/{r.json()['id']}/approve",
                    headers=ha, json={})
    assert r.status_code == 200, r.text
    loan_id = r.json()["loan_id"]
    r = client.get(f"/api/loans/{loan_id}/collaterals", headers=ha)
    assert r.status_code == 200 and r.json() == []


def test_staff_collateral_image_crud_and_isolation(client, company_a,
                                                    company_b, request):
    """Staff adjunta/borra fotos de una garantía; aislamiento estricto."""
    ha = auth_header(company_a["access_token"])
    hb = auth_header(company_b["access_token"])
    # Préstamo manual de la empresa A (ruta staff existente).
    loan_id = _make_staff_loan(client, ha)
    r = client.post(f"/api/loans/{loan_id}/collaterals", headers=ha,
                    json={"type": "inmueble",
                          "description": "Casa", "currency": "DOP"})
    assert r.status_code == 201, r.text
    cid = r.json()["id"]

    # Subida staff (multipart, campo "files").
    r = client.post(f"/api/loans/{loan_id}/collaterals/{cid}/images",
                    headers=ha,
                    files=[("files", ("casa.png", _PNG, "image/png"))])
    assert r.status_code == 201, r.text
    asset_id = r.json()[0]["id"]

    # Listado y borrado.
    r = client.get(f"/api/loans/{loan_id}/collaterals/{cid}/images",
                   headers=ha)
    assert r.status_code == 200 and len(r.json()) == 1
    r = client.delete(f"/api/loans/{loan_id}/collaterals/{cid}/images/"
                      f"{asset_id}", headers=ha)
    assert r.status_code == 204
    r = client.get(f"/api/loans/{loan_id}/collaterals/{cid}/images",
                   headers=ha)
    assert r.json() == []
    # El binario borrado ya no se sirve.
    r = client.get(f"/api/files/{asset_id}", headers=ha)
    assert r.status_code == 404

    # Garantía de otro préstamo de la MISMA empresa → 404 (no 403).
    other_loan = _make_staff_loan(client, ha)
    r = client.get(f"/api/loans/{other_loan}/collaterals/{cid}/images",
                   headers=ha)
    assert r.status_code == 404

    # Cross-company: la garantía de A no es visible para la empresa B.
    r = client.get(f"/api/loans/{loan_id}/collaterals/{cid}/images",
                   headers=hb)
    assert r.status_code == 404


def _make_staff_loan(client, h: dict) -> str:
    """Crea cliente + préstamo manual del staff; devuelve loan_id."""
    r = client.post("/api/clients", headers=h, json={
        "document_type": "cedula",
        "document_number": f"{uuid.uuid4().int % 10**10:010d}",
        "first_name": "Ana", "last_name": "Gómez"})
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    r = client.post("/api/loans", headers=h, json={
        "client_id": cid, "product_name": "Préstamo con garantía",
        "terms": {
            "principal": "100000", "annual_rate_pct": "12",
            "interest_type": "outstanding", "rate_basis": "annual",
            "periodicity": "monthly", "method": "french",
            "installments": 12, "start_date": "2026-01-01"}})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_portal_my_loan_collateral_images(client, company_a, company_b,
                                          request):
    """El cliente ve en su préstamo las fotos que subió a su solicitud."""
    ha = auth_header(company_a["access_token"])
    hb = auth_header(company_b["access_token"])
    token = _register_client(client, request, _make_code(client, ha))
    ht = _headers(token)
    r = client.post("/api/portal/applications", headers=ht, json=(
        _portal_application(**_collateral_payload())))
    assert r.status_code == 201, r.text
    app_id = r.json()["id"]

    # El cliente sube fotos antes de la aprobación.
    r = client.post(f"/api/portal/applications/{app_id}/collateral-images",
                    headers=ht,
                    files=[("files", ("auto.png", _PNG, "image/png"))])
    assert r.status_code == 201, r.text

    # Staff aprueba → nace el préstamo.
    r = client.post(f"/api/applications/{app_id}/approve", headers=ha,
                    json={})
    assert r.status_code == 200, r.text
    loan_id = r.json()["loan_id"]

    # El cliente ve sus fotos vía el préstamo propio.
    r = client.get(f"/api/portal/my-loans/{loan_id}/collateral-images",
                   headers=ht)
    assert r.status_code == 200, r.text
    imgs = r.json()
    assert len(imgs) == 1 and imgs[0]["kind"] == "collateral_image"
    asset_id = imgs[0]["id"]
    # El binario se sirve autenticado.
    r = client.get(f"/api/files/{asset_id}", headers=ht)
    assert r.status_code == 200 and r.content == _PNG

    # Un préstamo ajeno (staff de la misma empresa) → 404 para el cliente.
    other_loan = _make_staff_loan(client, ha)
    r = client.get(f"/api/portal/my-loans/{other_loan}/collateral-images",
                   headers=ht)
    assert r.status_code == 404

    # Cross-company: el préstamo de A no es visible para el cliente de B.
    token_b = _register_client(client, request, _make_code(client, hb),
                                prefix="cliente-b")
    r = client.get(f"/api/portal/my-loans/{loan_id}/collateral-images",
                   headers=_headers(token_b))
    assert r.status_code == 404