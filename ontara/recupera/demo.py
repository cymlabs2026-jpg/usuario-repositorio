"""Carga la demo de Agroindustrial La Ceiba S.A.S. (ficticia) desde fixtures/recupera_demo/.

Sirve para las pruebas y para la corrida de punta a punta. Usa los mismos conectores que un cliente real.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from sqlalchemy.engine import Engine

from .. import config
from . import archivos, conectores, documentos
from .ontologia import fijar_empresa

CARPETA = config.RAIZ / "fixtures" / "recupera_demo"
EMPRESA = ("901555123", "Agroindustrial La Ceiba S.A.S.")
PERIODO = (date(2026, 1, 1), date(2026, 6, 30))
CORTE = date(2026, 7, 15)


def cargar(motor: Engine, carpeta: Path | None = None, usuario: str = "demo") -> dict:
    d = (carpeta or CARPETA) / "datos"
    fijar_empresa(motor, *EMPRESA)
    xml = [(p.name, p.read_bytes()) for sub in ("facturas_recibidas", "facturas_emitidas")
           for p in sorted((d / sub).glob("*.xml"))]
    res = {"xml": conectores.cargar_xml(motor, xml, usuario)}
    ids, textos = {}, {}
    for p in sorted((d / "contratos").glob("*")):
        contenido = p.read_bytes()
        ids[p.name], _ = archivos.guardar(motor, contenido, p.name, "contrato", usuario)
        textos[p.name] = "\n".join(pg.texto for pg in documentos.extraer_texto(contenido, p.name))
    terminos = json.loads((d / "terminos_extraidos_por_claude.json").read_text(encoding="utf-8"))
    res["contratos"] = len(conectores.cargar_terminos(motor, terminos, ids, textos=textos))
    res["pagos"] = conectores.cargar_pagos(motor, (d / "pagos.csv").read_bytes(), "pagos.csv", usuario)
    res["remisiones"] = conectores.cargar_remisiones(motor, (d / "remisiones.csv").read_bytes(), "remisiones.csv",
                                                     usuario)
    res["recaudos"] = conectores.cargar_recaudos(motor, (d / "recaudos.csv").read_bytes(), "recaudos.csv", CORTE,
                                                 usuario)
    return res
