"""Regla 3. Descuento por pronto pago no tomado (compras).

La factura se pagó dentro de los días del contrato por el valor completo (sin descontar el porcentaje) y no hay
nota crédito que lo compense. Monto = porcentaje × total de la factura.
"""
from __future__ import annotations

from .base import HallazgoPropuesto, ev_calculo, ev_clausula, ev_factura, ev_tabla, pesos


def detectar(ctx) -> list[HallazgoPropuesto]:
    p = ctx.parametros
    tol = float(p["pronto_pago_tolerancia_pct"]) / 100
    salida = []
    for c in ctx.contratos:
        if c.lado != "compra":
            continue
        for t in c.terminos.get("pronto_pago", []):
            dias_max, pct = int(t["valor"]["dias_max"]), float(t["valor"]["porcentaje"]) / 100
            fac = ctx.en_periodo(ctx.facturas)
            fac = fac[(fac["nit_emisor"] == c.nit) & (fac["tipo"] == "factura") & (fac["direccion"] == "recibida")]
            notas = set(ctx.facturas.loc[(ctx.facturas["tipo"] == "nota_credito") & (ctx.facturas["nit_emisor"] == c.nit),
                                         "factura_referencia"].dropna())
            for _, f in fac.iterrows():
                if not c.vigente(f["fecha_emision"]) or f["numero"] in notas:
                    continue
                pagos = ctx.pagos[(ctx.pagos["num_norm"] == f["num_norm"]) & (ctx.pagos["nit"] == c.nit)]
                if pagos.empty:
                    continue
                primero = pagos.sort_values("fecha_pago").iloc[0]
                dias = (primero["fecha_pago"] - f["fecha_emision"]).days
                if dias > dias_max or primero["valor"] < f["total"] * (1 - tol):
                    continue
                monto = f["total"] * pct
                salida.append(HallazgoPropuesto(
                    "pronto_pago", f["numero"], round(monto), c.nit,
                    f"Pagada en {dias} días sin el {pct*100:g} % de pronto pago del contrato {c.codigo}",
                    [ev_factura(f), ev_tabla("pago", "pagos_proveedor", primero,
                                             f"Pago del {primero['fecha_pago']} por {pesos(primero['valor'])}"),
                     ev_clausula(t), ev_calculo("porcentaje x total de la factura",
                                                {"dias": dias, "dias_max": dias_max, "porcentaje": pct * 100,
                                                 "total": f["total"]}, monto)], c.id))
    return salida
