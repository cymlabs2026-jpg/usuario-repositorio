"""Regla 1. Precio distinto al pactado (compras).

Precio de una línea recibida mayor que el del ítem contractual vigente. Monto = diferencia × cantidad, más IVA si
el contrato fija el precio antes de IVA. Un hallazgo por factura (suma de sus líneas).
"""
from __future__ import annotations

from .base import HallazgoPropuesto, ev_calculo, ev_clausula, ev_factura, ev_linea, pesos


def detectar(ctx) -> list[HallazgoPropuesto]:
    p = ctx.parametros
    tol_pct = float(p["precio_tolerancia_pct"]) / 100
    tol = float(p["tolerancia_pesos"])
    iva = float(p["iva_tasa"])
    lin = ctx.lineas
    lin = lin[(lin["direccion"] == "recibida") & (lin["tipo"] == "factura") & lin["item_contractual_id"].notna()]
    lin = ctx.en_periodo(lin)
    salida = []
    for fid, grupo in lin.groupby("factura_id"):
        monto, evidencia, contrato = 0.0, [], None
        for _, ln in grupo.iterrows():
            par = ctx.item(ln["item_contractual_id"])
            if not par:
                continue
            c, it = par
            if c.lado != "compra" or not c.vigente(ln["fecha_emision"]):
                continue
            pactado = float(it["precio_unitario"])
            if ln["precio_unitario"] <= pactado * (1 + tol_pct):
                continue
            factor_iva = 1 + iva if not (it["incluye_iva"] or it["excluido_iva"]) else 1
            m = (ln["precio_unitario"] - pactado) * ln["cantidad"] * factor_iva
            if m <= tol:
                continue
            monto += m
            contrato = c
            evidencia += [
                ev_linea(ln, f"Línea {ln['linea']}: {ln['descripcion']} a {pesos(ln['precio_unitario'])}"),
                ev_clausula(c.termino("precio"), it, f"Contrato {c.codigo}, cláusula {it['clausula']}: "
                                                     f"{pesos(pactado)} por {it['unidad'] or 'unidad'}"),
                ev_calculo("(precio facturado - precio pactado) x cantidad" + (" x (1 + IVA)" if factor_iva > 1 else ""),
                           {"precio_facturado": ln["precio_unitario"], "precio_pactado": pactado,
                            "cantidad": ln["cantidad"], "iva": iva if factor_iva > 1 else 0}, m)]
        if monto > 0:
            f = ctx.facturas[ctx.facturas["id"] == fid].iloc[0]
            salida.append(HallazgoPropuesto(
                "precio_compra", f["numero"], round(monto), f["nit_emisor"],
                f"Facturado por encima del precio del contrato {contrato.codigo}",
                [ev_factura(f)] + evidencia, contrato.id))
    return salida
