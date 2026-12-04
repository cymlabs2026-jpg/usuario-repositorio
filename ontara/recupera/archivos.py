"""Capa 1 de Recupera: guarda los archivos originales y registra su procedencia.

En producción van a Cloud Storage (`ONTARA_BUCKET`, un bucket por cliente, cifrado en reposo por Google); en local
y en pruebas, a una carpeta (`ONTARA_ARCHIVOS_DIR`). Cada archivo se identifica por su SHA-256: subir dos veces el
mismo archivo no lo duplica.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

from sqlalchemy import insert, select
from sqlalchemy.engine import Engine

from .. import config
from .tablas import archivos

TIPOS = ("xml_fe", "contrato", "pagos", "remisiones", "recaudos")


def bucket() -> str | None:
    return os.environ.get("ONTARA_BUCKET") or None


def carpeta_local() -> Path:
    return Path(os.environ.get("ONTARA_ARCHIVOS_DIR", config.RAIZ / "archivos_recupera"))


def _escribir(sha: str, contenido: bytes) -> str:
    nombre_bucket = bucket()
    if nombre_bucket:
        from google.cloud import storage   # solo se necesita en Cloud Run
        blob = storage.Client().bucket(nombre_bucket).blob(f"originales/{sha}")
        if not blob.exists():
            blob.upload_from_string(contenido)
        return f"gs://{nombre_bucket}/originales/{sha}"
    ruta = carpeta_local() / "originales" / sha
    ruta.parent.mkdir(parents=True, exist_ok=True)
    if not ruta.exists():
        ruta.write_bytes(contenido)
    return str(ruta)


def guardar(motor: Engine, contenido: bytes, nombre: str, tipo: str, usuario: str | None = None,
            carga_id: int | None = None) -> tuple[int, bool]:
    """Guarda el original y lo registra. Devuelve (archivo_id, es_nuevo)."""
    if tipo not in TIPOS:
        raise ValueError(f"Tipo de archivo desconocido: {tipo}")
    sha = hashlib.sha256(contenido).hexdigest()
    with motor.connect() as cx:
        previo = cx.execute(select(archivos.c.id).where(archivos.c.sha256 == sha)).scalar()
    if previo:
        return previo, False
    ruta = _escribir(sha, contenido)
    with motor.begin() as cx:
        aid = cx.execute(insert(archivos).values(nombre=nombre[:255], tipo=tipo, sha256=sha, ruta=ruta,
                                                 bytes=len(contenido), carga_id=carga_id, subido_por=usuario)
                         ).inserted_primary_key[0]
    return aid, True


def leer(motor: Engine, archivo_id: int) -> bytes:
    with motor.connect() as cx:
        ruta = cx.execute(select(archivos.c.ruta).where(archivos.c.id == archivo_id)).scalar_one()
    if ruta.startswith("gs://"):
        from google.cloud import storage
        nombre_bucket, _, objeto = ruta[5:].partition("/")
        return storage.Client().bucket(nombre_bucket).blob(objeto).download_as_bytes()
    return Path(ruta).read_bytes()
