"""Regla 7. Despacho sin facturar (ventas).

Remisión de un cliente con contrato que exige facturar cada remisión, sin una factura emitida que la cite, después
del plazo del contrato en días hábiles (sin sábados, domingos ni festivos de Colombia). Monto = cantidad × precio
pactado. Las remisiones de clientes sin contrato no se pueden valorar y no generan hallazgos.
"""
from __future__ import annotations

from .base import HallazgoPropuesto, ev_calculo, ev_clausula, ev_tabla, pesos
from ..contexto import normalizar_texto
from ..festivos import sumar_dias_habiles


def _item(c, producto):
    if len(c.items) == 1 or not producto:
        return c.items[0] if c.items else None
    prod = set(normalizar_texto(producto).split())
    mejor = max(c.items, key=lambda it: len(prod & set(normalizar_texto(it["descripcion"]).split())))
    return mejor if prod & set(normalizar_texto(mejor["descripcion"]).split()) else None


def detectar(ctx) -> list[HallazgoPropuesto]:
    p = ctx.parametros
    emitidas = ctx.facturas[(ctx.facturas["direccion"] == "emitida") & ctx.facturas["remision"].notna()]
    facturadas = {str(r).upper() for r in emitidas["remision"]}
    rem = ctx.en_periodo(ctx.remisiones, "fecha") if not ctx.remisiones.empty else ctx.remisiones
    salida = []
    for _, r in rem.iterrows():
        if r["remision"].upper() in facturadas:
            continue
        for c in ctx.contratos_de(r["nit"], "venta"):
            t = c.termino("facturar_remision")
            if not t or not t["valor"].get("facturar_cada_remision", True) or not c.vigente(r["fecha"]):
                continue
            plazo = int(t["valor"].get("plazo_dias_habiles", p["despacho_plazo_dias_habiles"]))
            limite = sumar_dias_habiles(r["fecha"], plazo)
            it = _item(c, r.get("producto"))
            if ctx.corte <= limite or it is None:
                continue
            monto = float(r["cantidad"]) * float(it["precio_unitario"])
            salida.append(HallazgoPropuesto(
                "despacho_sin_facturar", r["remision"], round(monto), r["nit"],
                f"{r['cantidad']:g} {it['unidad'] or ''} despachados el {r['fecha']} sin factura",
                [ev_tabla("remision", "remisiones", r, f"Remisión {r['remision']} del {r['fecha']}"),
                 ev_clausula(t, None, f"Contrato {c.codigo}, cláusula {t['clausula']}: facturar cada remisión en "
                                      f"{plazo} días hábiles"),
                 ev_calculo("cantidad despachada x precio pactado",
                            {"cantidad": float(r["cantidad"]), "precio_pactado": float(it["precio_unitario"]),
                             "limite_para_facturar": str(limite)}, monto)], c.id))
            break
    return salida
