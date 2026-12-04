"""Regla 5. Factura casi duplicada (compras).

Mismo proveedor, mismo total y la misma descripción (normalizada), con distinto número y a `casi_duplicada_dias` o
menos de diferencia. Se excluyen las facturas cuyos ítems son recurrentes con contrato (un flete por viaje, bultos
de urea): en la demo, no excluirlas produjo 218 falsas alarmas. Monto = total de la factura repetida.

Los candidatos salen con `requiere_decision`: en el paso 5 los decide Claude Opus y siempre el analista.
"""
from __future__ import annotations

from .base import HallazgoPropuesto, ev_calculo, ev_factura
from ..contexto import normalizar_texto


def detectar(ctx) -> list[HallazgoPropuesto]:
    p = ctx.parametros
    dias_max = int(p["casi_duplicada_dias"])
    fac = ctx.en_periodo(ctx.facturas)
    fac = fac[(fac["direccion"] == "recibida") & (fac["tipo"] == "factura")]
    lin = ctx.lineas[ctx.lineas["factura_id"].isin(set(fac["id"]))]
    recurrentes = {it["id"] for c in ctx.contratos for it in c.items if it.get("recurrente", True)}
    descripciones, excluidas = {}, set()
    for fid, g in lin.groupby("factura_id"):
        descripciones[fid] = " | ".join(sorted(normalizar_texto(d) for d in g["descripcion"]))
        if p["casi_duplicada_excluir_recurrentes"] and g["item_contractual_id"].isin(recurrentes).all():
            excluidas.add(fid)
    fac = fac[~fac["id"].isin(excluidas)].assign(desc=lambda d: [descripciones.get(i, "") for i in d["id"]])
    salida = []
    for (_, _, _), grupo in fac.groupby(["nit_emisor", "total", "desc"]):
        grupo = grupo.sort_values(["fecha_emision", "id"])
        filas = list(grupo.itertuples(index=False))
        for a, b in zip(filas, filas[1:]):
            dias = (b.fecha_emision - a.fecha_emision).days
            if a.num_norm == b.num_norm or dias > dias_max:
                continue
            fa, fb = grupo[grupo["id"] == a.id].iloc[0], grupo[grupo["id"] == b.id].iloc[0]
            mismo_cufe = bool(a.cufe and a.cufe == b.cufe)
            salida.append(HallazgoPropuesto(
                "casi_duplicada", b.numero, round(b.total), b.nit_emisor,
                f"Igual a {a.numero} (mismo valor y servicio, {dias} días después)"
                + (", con el mismo CUFE" if mismo_cufe else ""),
                [ev_factura(fb, f"Factura repetida {b.numero} del {b.fecha_emision}"),
                 ev_factura(fa, f"Factura original {a.numero} del {a.fecha_emision}"),
                 ev_calculo("total de la factura repetida", {"dias_entre_facturas": dias, "mismo_cufe": mismo_cufe,
                                                             "total": float(b.total)}, b.total)],
                requiere_decision=True))
    return salida
