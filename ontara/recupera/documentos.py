"""Capa 1 de Recupera: texto de contratos, cotizaciones y acuerdos (PDF, DOCX o TXT).

El texto se saca con código. Las páginas de un PDF escaneado (sin texto) quedan marcadas `es_imagen`: solo esas
páginas se enviarán a la visión de Claude en el paso 5. Cada página conserva su número para citar la evidencia.
"""
from __future__ import annotations

import io
from dataclasses import dataclass

MIN_CARACTERES = 20       # menos texto que esto en una página de PDF = probablemente es una imagen


@dataclass
class Pagina:
    numero: int
    texto: str
    es_imagen: bool = False


def _decodificar(contenido: bytes) -> str:
    for cod in ("utf-8-sig", "latin-1"):
        try:
            return contenido.decode(cod)
        except UnicodeDecodeError:
            continue
    return contenido.decode("utf-8", errors="replace")


def extraer_texto(contenido: bytes, nombre: str) -> list[Pagina]:
    ext = nombre.lower().rsplit(".", 1)[-1] if "." in nombre else ""
    if ext in ("txt", "md"):
        return [Pagina(1, _decodificar(contenido).strip())]
    if ext == "docx":
        import docx
        d = docx.Document(io.BytesIO(contenido))
        partes = [p.text for p in d.paragraphs if p.text.strip()]
        for tabla in d.tables:
            for fila in tabla.rows:
                partes.append(" | ".join(c.text.strip() for c in fila.cells))
        return [Pagina(1, "\n".join(partes).strip())]
    if ext == "pdf":
        from pypdf import PdfReader
        lector = PdfReader(io.BytesIO(contenido))
        paginas = []
        for i, p in enumerate(lector.pages, start=1):
            texto = (p.extract_text() or "").strip()
            paginas.append(Pagina(i, texto, es_imagen=len(texto) < MIN_CARACTERES))
        return paginas
    raise ValueError(f"Formato de contrato no soportado: {nombre} (usa PDF, DOCX o TXT)")


def paginas_para_vision(paginas: list[Pagina]) -> list[int]:
    return [p.numero for p in paginas if p.es_imagen]
