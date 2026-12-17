"""Almacenamiento de archivos adjuntos en disco local (Fase 25).

Los binarios viven en ``settings.upload_dir/<company_id>/<stored_name>`` con
nombres aleatorios (``uuid4().hex``), de modo que nunca se puede enumerar ni
adivinar una ruta. La tabla ``CompanyFile`` guarda sólo el metadato; el
archivo se sirve exclusivamente vía API autenticada
(``GET /api/files/{asset_id}``) con aislamiento por empresa — la ruta del
disco jamás se expone al cliente.

Validación de subida (imágenes de garantías y logo de empresa):
  1. Tamaño ≤ ``settings.max_upload_bytes`` (413 si excede).
  2. Content-Type declarado en la lista blanca (jpeg/png/webp) Y coincidente
     con los bytes mágicos reales del contenido (415 si no). El sniffing de
     magic bytes es la fuente de verdad: un cliente malicioso no puede colar
     un ejecutable declarando ``image/png``.
"""
from __future__ import annotations

from pathlib import Path

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app import models
from app.config import settings

# Lista blanca de tipos MIME aceptados (Fase 25: imágenes de garantías/logo).
ALLOWED_CONTENT_TYPES: dict[str, str] = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
}


def _sniff(content: bytes) -> str | None:
    """Devuelve el tipo MIME real según los bytes mágicos, o None.

    Firmas: JPEG ``FF D8 FF``; PNG ``89 50 4E 47 0D 0A 1A 0A``; WebP
    ``RIFF`` + ``WEBP`` en los bytes 8..12.
    """
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if len(content) >= 12 and content.startswith(b"RIFF") \
            and content[8:12] == b"WEBP":
        return "image/webp"
    return None


def _sanitize_original_name(filename: str | None) -> str | None:
    """Sanea el nombre original (informativo): sin rutas, <= 254 chars."""
    if not filename:
        return None
    name = filename.replace("\\", "/").rsplit("/", 1)[-1].strip()
    return name[:254] or None


def company_dir(company_id: str) -> Path:
    """Directorio de almacenamiento de una empresa (creado bajo demanda)."""
    d = Path(settings.upload_dir) / company_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def save_image(db: Session, *, company_id: str,
               kind: models.FileKind, filename: str | None,
               content: bytes, content_type: str | None = None,
               application_id: str | None = None,
               collateral_id: str | None = None) -> models.CompanyFile:
    """Valida y persiste una imagen subida; devuelve el metadato (sin commit).

    Lanza 400 (vacía), 413 (excede ``max_upload_bytes``) o 415 (tipo no
    permitido / no coincide con los bytes mágicos).
    """
    if not content:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "El archivo está vacío")
    if len(content) > settings.max_upload_bytes:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                            "El archivo excede el tamaño máximo permitido")

    sniffed = _sniff(content)
    if sniffed is None or sniffed not in ALLOWED_CONTENT_TYPES:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                            "Tipo de archivo no permitido (se requiere imagen)")
    # El Content-Type declarado debe estar en la lista blanca Y coincidir con
    # los bytes mágicos reales: evita colar binarios fingiendo un MIME válido.
    declared = (content_type or "").split(";")[0].strip().lower()
    if declared and declared not in ALLOWED_CONTENT_TYPES:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                            "Tipo de archivo no permitido")
    if declared and declared != sniffed:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                            "El Content-Type declarado no coincide con el contenido")

    stored_name = f"{models.new_id()}.{ALLOWED_CONTENT_TYPES[sniffed]}"
    path = company_dir(company_id) / stored_name
    path.write_bytes(content)

    asset = models.CompanyFile(
        company_id=company_id,
        kind=kind,
        content_type=sniffed,
        size=len(content),
        stored_name=stored_name,
        original_name=_sanitize_original_name(filename),
        application_id=application_id,
        collateral_id=collateral_id,
    )
    db.add(asset)
    db.flush()
    return asset


def delete_asset(db: Session, asset: models.CompanyFile) -> None:
    """Borra el binario del disco y la fila de metadato (idempotente)."""
    try:
        (company_dir(asset.company_id) / asset.stored_name).unlink()
    except OSError:
        pass  # el binario ya no existe; el metadato sí se borra
    db.delete(asset)
    db.flush()


def asset_path(asset: models.CompanyFile) -> Path:
    """Ruta absoluta del binario; 404 si el archivo desapareció del disco."""
    path = company_dir(asset.company_id) / asset.stored_name
    if not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            "El archivo ya no está disponible")
    return path


def logo_bytes_for(db: Session, company: models.Company | None) -> bytes | None:
    """Bytes del logo de empresa para marcado PDF; ``None`` si no hay/falla.

    Degradación elegante (Fase 5): los documentos PDF son informativos y NO
    deben romperse por un logo ausente o corrupto. Se lee directamente del
    disco (``company_dir`` + ``stored_name``) sin pasar por ``asset_path``
    (que lanza 404 HTTPException); cualquier OSError → None.
    """
    if company is None or not company.logo_asset_id:
        return None
    asset = db.get(models.CompanyFile, company.logo_asset_id)
    if asset is None or asset.company_id != company.id:
        return None
    try:
        return (company_dir(company.id) / asset.stored_name).read_bytes()
    except OSError:
        return None