"""Regla 6. Venta por debajo del contrato (ventas).

Precio facturado a un cliente menor que el pactado en su contrato de venta. Monto = diferencia × cantidad.
"""
from __future__ import annotations

from .base import HallazgoPropuesto, ev_calculo, ev_clausula, ev_factura, ev_linea, pesos


def detectar(ctx) -> list[HallazgoPropuesto]:
    p = ctx.parametros
    tol_pct = float(p["venta_tolerancia_pct"]) / 100
    lin = ctx.lineas
    lin = ctx.en_periodo(lin[(lin["direccion"] == "emitida") & (lin["tipo"] == "factura")
                             & lin["item_contractual_id"].notna()])
    salida = []
    for fid, grupo in lin.groupby("factura_id"):
        monto, evidencia, contrato = 0.0, [], None
        for _, ln in grupo.iterrows():
            par = ctx.item(ln["item_contractual_id"])
            if not par:
                continue
            c, it = par
            if c.lado != "venta" or not c.vigente(ln["fecha_emision"]):
                continue
            pactado = float(it["precio_unitario"])
            if ln["precio_unitario"] >= pactado * (1 - tol_pct):
                continue
            m = (pactado - ln["precio_unitario"]) * ln["cantidad"]
            if m <= float(p["tolerancia_pesos"]):
                continue
            monto += m
            contrato = c
            evidencia += [
                ev_linea(ln, f"Línea {ln['linea']}: {ln['cantidad']:g} {ln['unidad'] or ''} a {pesos(ln['precio_unitario'])}"),
                ev_clausula(c.termino("precio"), it, f"Contrato {c.codigo}, cláusula {it['clausula']}: "
                                                     f"{pesos(pactado)} por {it['unidad'] or 'unidad'}"),
                ev_calculo("(precio pactado - precio facturado) x cantidad",
                           {"precio_pactado": pactado, "precio_facturado": ln["precio_unitario"],
                            "cantidad": ln["cantidad"]}, m)]
        if monto > 0:
            f = ctx.facturas[ctx.facturas["id"] == fid].iloc[0]
            salida.append(HallazgoPropuesto(
                "venta_bajo_contrato", f["numero"], round(monto), f["nit_receptor"],
                f"Vendido por debajo del precio del contrato {contrato.codigo}", [ev_factura(f)] + evidencia,
                contrato.id))
    return salida
