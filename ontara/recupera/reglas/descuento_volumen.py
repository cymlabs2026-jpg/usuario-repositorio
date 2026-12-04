"""Regla 2. Descuento por volumen no aplicado (compras).

En un mes calendario la cantidad de ítems del contrato supera el umbral y no llegó la nota crédito esperada dentro
del plazo. Monto = porcentaje × base de la cláusula (total con IVA o subtotal, según el parámetro) menos las notas
crédito que sí llegaron. Solo se evalúan meses cuyo plazo ya venció a la fecha de corte.
"""
from __future__ import annotations

import calendar
import operator
from datetime import date, timedelta

from .base import HallazgoPropuesto, ev_calculo, ev_clausula, ev_factura, pesos

COMPARADORES = {">": operator.gt, ">=": operator.ge}


def detectar(ctx) -> list[HallazgoPropuesto]:
    p = ctx.parametros
    salida = []
    for c in ctx.contratos:
        if c.lado != "compra":
            continue
        for t in c.terminos.get("descuento_volumen", []):
            v = t["valor"]
            comparar = COMPARADORES.get(v.get("comparador", ">"), operator.gt)
            umbral, pct = float(v["umbral"]), float(v["porcentaje"]) / 100
            plazo = int(v.get("plazo_dias", p["volumen_plazo_nc_dias"]))
            ids_items = {it["id"] for it in c.items}
            lin = ctx.en_periodo(ctx.lineas)
            lin = lin[(lin["nit_emisor"] == c.nit) & (lin["tipo"] == "factura") & (lin["direccion"] == "recibida")
                      & lin["item_contractual_id"].isin(ids_items)]
            if lin.empty:
                continue
            lin = lin.assign(mes=[(f.year, f.month) for f in lin["fecha_emision"]])
            for (anio, mes), grupo in sorted(lin.groupby("mes")):
                inicio = date(anio, mes, 1)
                cierre = date(anio, mes, calendar.monthrange(anio, mes)[1])
                if not c.vigente(inicio) or ctx.corte <= cierre + timedelta(days=plazo):
                    continue
                cantidad = float(grupo["cantidad"].sum())
                if not comparar(cantidad, umbral):
                    continue
                fac = ctx.facturas[ctx.facturas["id"].isin(set(grupo["factura_id"]))]
                base = float(fac["total"].sum() if p["volumen_base_incluye_iva"] else fac["subtotal"].sum())
                esperado = base * pct
                nc = ctx.facturas[(ctx.facturas["tipo"] == "nota_credito") & (ctx.facturas["nit_emisor"] == c.nit)
                                  & (ctx.facturas["fecha_emision"] >= inicio)
                                  & (ctx.facturas["fecha_emision"] <= cierre + timedelta(days=plazo))]
                recibido = float(nc["total"].sum())
                faltante = esperado - recibido
                if faltante <= float(p["tolerancia_pesos"]):
                    continue
                salida.append(HallazgoPropuesto(
                    "descuento_volumen", f"Descuento por volumen {c.codigo} {anio}-{mes:02d}", round(faltante), c.nit,
                    f"{cantidad:g} en {anio}-{mes:02d} (umbral {umbral:g}) sin la nota crédito del {pct*100:g} %",
                    [ev_clausula(t), ev_calculo(
                        "porcentaje x base del mes - notas crédito recibidas",
                        {"cantidad_mes": cantidad, "umbral": umbral, "porcentaje": pct * 100, "base": base,
                         "base_incluye_iva": bool(p["volumen_base_incluye_iva"]), "notas_credito": recibido,
                         "facturas": len(fac)}, faltante)]
                    + [ev_factura(f) for _, f in fac.iterrows()], c.id))
    return salida
