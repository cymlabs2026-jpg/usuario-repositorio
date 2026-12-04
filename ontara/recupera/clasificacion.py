"""Clasificar líneas de factura contra el catálogo contractual.

Paso 4 (sin Claude): una línea de una contraparte con contrato vigente se asigna a su ítem cuando no hay duda:
- el contrato tiene un solo ítem, o
- la descripción comparte palabras con un único ítem del contrato.
Lo que queda sin clasificar lo resuelve Claude Haiku (`claude.etapas.clasificar_lineas`, lotes de 25 facturas). El analista puede
corregir cualquier clasificación (`clasificada_por = "manual"`), y esas no se tocan.
"""
from __future__ import annotations

from sqlalchemy import select, update
from sqlalchemy.engine import Engine

from .contexto import normalizar_texto
from .tablas import contratos, facturas_fe, items_contractuales, lineas_fe

PALABRAS_VACIAS = {"de", "la", "el", "x", "kg", "por", "y", "a", "en", "con", "del", "los", "las"}


def _palabras(t: str) -> set[str]:
    return {w for w in normalizar_texto(t).split() if w not in PALABRAS_VACIAS and len(w) > 2}


def elegir_item(descripcion: str, items: list[dict]) -> tuple[dict | None, float]:
    if len(items) == 1:
        return items[0], 0.9
    desc = _palabras(descripcion)
    puntajes = sorted(((len(desc & _palabras(it["descripcion"])), i) for i, it in enumerate(items)), reverse=True)
    if puntajes and puntajes[0][0] > 0 and (len(puntajes) == 1 or puntajes[0][0] > puntajes[1][0]):
        return items[puntajes[0][1]], 0.8
    return None, 0.0


def pendientes(motor: Engine, incluir_vistas_por_claude: bool = True) -> list[dict]:
    """Líneas de facturas (no notas) sin ítem, de contrapartes con contrato vigente, con sus ítems candidatos.

    Con `incluir_vistas_por_claude=False` se omiten las que Claude ya vio (para no volver a enviarlas)."""
    with motor.connect() as cx:
        cons = cx.execute(select(contratos)).mappings().all()
        items = [dict(i) for i in cx.execute(select(items_contractuales)).mappings()]
        q = (select(lineas_fe.c.id, lineas_fe.c.factura_id, lineas_fe.c.descripcion, lineas_fe.c.cantidad,
                    lineas_fe.c.unidad, lineas_fe.c.precio_unitario, facturas_fe.c.direccion,
                    facturas_fe.c.nit_emisor, facturas_fe.c.nit_receptor, facturas_fe.c.fecha_emision)
             .join(facturas_fe, facturas_fe.c.id == lineas_fe.c.factura_id)
             .where(lineas_fe.c.item_contractual_id.is_(None), lineas_fe.c.sin_contrato.is_(False),
                    facturas_fe.c.tipo == "factura"))
        if not incluir_vistas_por_claude:
            q = q.where(lineas_fe.c.clasificada_por.is_(None))
        filas = cx.execute(q).mappings().all()
    salida = []
    for ln in filas:
        nit, lado = ((ln["nit_emisor"], "compra") if ln["direccion"] == "recibida" else (ln["nit_receptor"], "venta"))
        candidatos = [it for c in cons if c["nit_contraparte"] == nit and c["lado"] == lado
                      and (c["vigente_desde"] is None or ln["fecha_emision"] >= c["vigente_desde"])
                      and (c["vigente_hasta"] is None or ln["fecha_emision"] <= c["vigente_hasta"])
                      for it in items if it["contrato_id"] == c["id"]]
        if candidatos:                     # contraparte sin contrato: no hay con qué comparar
            salida.append({**dict(ln), "candidatos": candidatos})
    return salida


def clasificar_sin_claude(motor: Engine) -> dict:
    """Asigna ítems a las líneas que aún no tienen. Devuelve cuántas se asignaron y cuántas quedan para Claude."""
    asignadas, sin_resolver = [], 0
    for ln in pendientes(motor):
        it, conf = elegir_item(ln["descripcion"], ln["candidatos"])
        if it:
            asignadas.append((ln["id"], it["id"], conf))
        else:
            sin_resolver += 1
    with motor.begin() as cx:
        for lid, iid, conf in asignadas:
            cx.execute(update(lineas_fe).where(lineas_fe.c.id == lid).values(
                item_contractual_id=iid, confianza=conf, clasificada_por="regla"))
    return {"asignadas": len(asignadas), "para_claude": sin_resolver}
