"""Regla 8. Cartera vencida sin gestión (tesorería): dinero en riesgo, nunca suma al recuperable.

Factura emitida con saldo más de `cartera_dias_vencida` días después de su vencimiento a la fecha de corte.
- Si hay un reporte de cartera de Ontara, se usan esas facturas con saldo (misma fuente que el módulo Cartera).
- Si no, se calcula con las facturas electrónicas emitidas menos los recaudos.
No se marca a los clientes con un cobro ya ejecutado en Cartera (sí tienen gestión). Monto = saldo.
"""
from __future__ import annotations

from datetime import timedelta

import pandas as pd

from .base import HallazgoPropuesto, ev_calculo, ev_factura, pesos


def detectar(ctx) -> list[HallazgoPropuesto]:
    p = ctx.parametros
    dias_min = int(p["cartera_dias_vencida"])
    if ctx.cartera is not None and not ctx.cartera.empty:
        abiertas = ctx.cartera[ctx.cartera["saldo"] > float(p["tolerancia_pesos"])]
        filas = [(r["nit"], r["numero"], r["fecha_vencimiento"], float(r["saldo"]), None)
                 for _, r in abiertas.iterrows()]
        fuente = "reporte de cartera"
    else:
        emit = ctx.facturas[(ctx.facturas["direccion"] == "emitida") & (ctx.facturas["tipo"] == "factura")
                            & (ctx.facturas["fecha_emision"] <= ctx.corte)]
        rec = ctx.recaudos
        if not rec.empty:
            rec = rec[rec["fecha_pago"] <= ctx.corte]
        pagado = rec.groupby("num_norm")["valor"].sum() if not rec.empty else pd.Series(dtype=float)
        filas = []
        for _, f in emit.iterrows():
            saldo = float(f["total"]) - float(pagado.get(f["num_norm"], 0.0))
            vence = f["fecha_vencimiento"]
            if vence is None or pd.isna(vence):
                vence = f["fecha_emision"] + timedelta(days=int(p["cartera_plazo_dias"]))
            filas.append((f["nit_receptor"], f["numero"], vence, saldo, f))
        fuente = "facturas emitidas menos recaudos"
    salida = []
    for nit, numero, vence, saldo, f in filas:
        dias = (ctx.corte - vence).days
        if saldo <= float(p["tolerancia_pesos"]) or dias <= dias_min or nit in ctx.nits_gestionados:
            continue
        evid = [ev_factura(f)] if f is not None else []
        salida.append(HallazgoPropuesto(
            "cartera_riesgo", numero, round(saldo), nit, f"Vencida hace {dias} días, sin recaudo",
            evid + [ev_calculo(f"saldo sin recaudar ({fuente})",
                               {"vencimiento": str(vence), "dias_vencida": dias, "umbral_dias": dias_min,
                                "saldo": saldo}, saldo)]))
    return salida
