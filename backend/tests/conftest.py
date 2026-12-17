"""Configuración de tests: aisla la BD y fija settings ANTES de importar app.

`app.db` crea el engine a la importación desde `settings.database_url`, y
`app.config.settings` está cacheado con lru_cache, por lo que las variables
FP_* deben fijarse en el entorno antes de cualquier import de `app`.
"""
import os
import sys
import tempfile
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

# --- Variables de entorno de test (deben ir antes de importar app) ---
_TEST_DB = Path(tempfile.gettempdir()) / "finanza_test.db"
os.environ["FP_DATABASE_URL"] = f"sqlite:///{_TEST_DB}"
os.environ["FP_RATE_LIMIT_PER_MINUTE"] = "1000000"
os.environ["FP_SECRET_KEY"] = "test-secret-key-0123456789abcdef"
os.environ["FP_ENVIRONMENT"] = "test"

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

# Email/contraseña del superadmin sembrado en el startup (app.config).
SUPERADMIN_EMAIL = "jasonliriano11@gmail.com"
SUPERADMIN_PASSWORD = "mikejason1118"


@pytest.fixture(scope="session")
def client():
    """TestClient con BD temporal limpia por sesión de tests."""
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(_TEST_DB) + suffix)
        if p.exists():
            p.unlink()
    app = create_app()
    with TestClient(app) as c:
        yield c
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(_TEST_DB) + suffix)
        if p.exists():
            p.unlink()


@pytest.fixture(scope="session")
def superadmin_token(client) -> str:
    r = client.post("/api/auth/login", json={
        "email": SUPERADMIN_EMAIL, "password": SUPERADMIN_PASSWORD})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


import re


def _unique_email(prefix: str, request=None) -> str:
    """Email único por test: la BD SQLite persiste durante toda la sesión.

    Dominio example.com: los validadores pydantic rechazan dominios reservados
    como test.local/test.
    """
    slug = re.sub(r"[^a-z0-9]", "", request.node.name.lower())[:40] if request else ""
    return f"{prefix}-{slug}@example.com"


def _register_company(client, request, prefix: str, payload: dict) -> dict:
    """Registro self-service común; devuelve tokens + email/password/company_id.

    El response_model de register-company es TokenPair (sin company_id), así
    que se obtiene vía GET /api/auth/me con el access token.
    """
    email = _unique_email(prefix, request)
    r = client.post("/api/auth/register-company", json={
        "admin_email": email, **payload})
    assert r.status_code == 201, r.text
    data = r.json()
    me = client.get("/api/auth/me", headers=auth_header(data["access_token"]))
    assert me.status_code == 200, me.text
    data["company_id"] = me.json()["company_id"]
    data["email"] = email
    data["password"] = payload["admin_password"]
    return data


@pytest.fixture()
def company_a(client, request) -> dict:
    """Registro self-service de la empresa A; devuelve tokens y datos."""
    return _register_company(client, request, "admin-a", {
        "name": "Empresa A SRL", "rnc": "1-31-123456-7", "currency": "DOP",
        "admin_password": "Secreta123!", "admin_full_name": "Admin A"})


@pytest.fixture()
def company_b(client, request) -> dict:
    """Registro self-service de la empresa B; devuelve tokens y datos."""
    return _register_company(client, request, "admin-b", {
        "name": "Empresa B SA", "rnc": "1-30-987654-3", "currency": "USD",
        "admin_password": "Secreta456!", "admin_full_name": "Admin B"})


def auth_header(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}
