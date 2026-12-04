"""Capa 3 de Recupera: lo que las reglas necesitan, leído de la base una sola vez por auditoría.

Las reglas son funciones puras sobre este contexto: no tocan la base ni llaman a Claude, así que se prueban solas.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date

import pandas as pd
from sqlalchemy import select
from sqlalchemy.engine import Engine

from ..db import cargas, decisiones, facturas, recaudos
from .ontologia import normalizar_numero, obtener_empresa
from .tablas import (auditorias, contratos, facturas_fe, items_contractuales, lineas_fe, pagos_proveedor, remisiones,
                     terminos_contractuales)


def normalizar_texto(t: str | None) -> str:
    """'Mantenimiento  preventivo, línea' -> 'mantenimiento preventivo linea'."""
    s = unicodedata.normalize("NFKD", str(t or "")).encode("ascii", "ignore").decode().lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())


@dataclass
class Contrato:
    id: int
    codigo: str
    nit: str
    lado: str                      # compra | venta
    desde: date | None
    hasta: date | None
    items: list[dict]
    terminos: dict[str, list[dict]]

    def vigente(self, f: date) -> bool:
        return (self.desde is None or f >= self.desde) and (self.hasta is None or f <= self.hasta)

    def termino(self, tipo: str) -> dict | None:
        lista = self.terminos.get(tipo) or []
        return lista[0] if lista else None


@dataclass
class Contexto:
    nit_empresa: str
    desde: date
    hasta: date
    corte: date
    parametros: dict
    facturas: pd.DataFrame               # facturas_fe (todas, también fuera del período: notas, cartera)
    lineas: pd.DataFrame                 # lineas_fe con datos de su factura
    contratos: list[Contrato]
    pagos: pd.DataFrame
    remisiones: pd.DataFrame
    recaudos: pd.DataFrame
    cartera: pd.DataFrame | None = None  # último reporte de cartera de Ontara, si existe
    nits_gestionados: set[str] = field(default_factory=set)  # NIT con cobro ejecutado en Cartera

    def contratos_de(self, nit: str, lado: str) -> list[Contrato]:
        return [c for c in self.contratos if c.nit == nit and c.lado == lado]

    def item(self, item_contractual_id) -> tuple[Contrato, dict] | None:
        if item_contractual_id is None or pd.isna(item_contractual_id):
            return None
        for c in self.contratos:
            for it in c.items:
                if it["id"] == int(item_contractual_id):
                    return c, it
        return None

    def en_periodo(self, df: pd.DataFrame, col: str = "fecha_emision") -> pd.DataFrame:
        return df[(df[col] >= self.desde) & (df[col] <= self.hasta)]


def _df(cx, q) -> pd.DataFrame:
    filas = cx.execute(q).mappings().all()
    return pd.DataFrame([dict(r) for r in filas]) if filas else pd.DataFrame(
        columns=[c.name for c in q.selected_columns])


def cargar(motor: Engine, auditoria_id: int, parametros: dict) -> Contexto:
    emp = obtener_empresa(motor)
    if not emp:
        raise ValueError("Falta registrar la empresa.")
    minimo = float(parametros.get("confianza_minima_termino", 0))
    with motor.connect() as cx:
        aud = cx.execute(select(auditorias).where(auditorias.c.id == auditoria_id)).mappings().one()
        fac = _df(cx, select(facturas_fe))
        lin = _df(cx, select(lineas_fe, facturas_fe.c.numero, facturas_fe.c.direccion, facturas_fe.c.tipo,
                             facturas_fe.c.nit_emisor, facturas_fe.c.nit_receptor, facturas_fe.c.fecha_emision)
                  .join(facturas_fe, facturas_fe.c.id == lineas_fe.c.factura_id))
        cons = cx.execute(select(contratos)).mappings().all()
        items = cx.execute(select(items_contractuales)).mappings().all()
        terms = cx.execute(select(terminos_contractuales)).mappings().all()
        pag = _df(cx, select(pagos_proveedor))
        rem = _df(cx, select(remisiones))
        rec = _df(cx, select(recaudos))
        ult = cx.execute(select(cargas.c.id).where(cargas.c.tipo == "cartera", cargas.c.fecha_corte <= aud["fecha_corte"])
                         .order_by(cargas.c.fecha_corte.desc(), cargas.c.id.desc()).limit(1)).scalar()
        cartera = _df(cx, select(facturas).where(facturas.c.carga_id == ult)) if ult else None
        gestionados = set(cx.execute(select(decisiones.c.nit).where(
            decisiones.c.paquete == "cartera", decisiones.c.tipo == "cobrar",
            decisiones.c.estado == "ejecutada")).scalars())
    lista = []
    for c in cons:
        tdict: dict[str, list[dict]] = {}
        for t in terms:
            if t["contrato_id"] == c["id"] and float(t["confianza"]) >= minimo:
                tdict.setdefault(t["tipo"], []).append(dict(t))
        lista.append(Contrato(c["id"], c["codigo"], c["nit_contraparte"], c["lado"], c["vigente_desde"],
                              c["vigente_hasta"], [dict(i) for i in items if i["contrato_id"] == c["id"]], tdict))
    for df, col in ((fac, "numero"), (pag, "factura"), (rec, "factura")):
        df["num_norm"] = [normalizar_numero(x) for x in df[col]] if len(df) else pd.Series(dtype=str)
    return Contexto(emp["nit"], aud["periodo_desde"], aud["periodo_hasta"], aud["fecha_corte"], parametros,
                    fac, lin, lista, pag, rem, rec, cartera, gestionados)
