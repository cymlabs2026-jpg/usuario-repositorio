"""Regla 4. Pago duplicado (compras).

La misma factura (por número normalizado y NIT) pagada más de una vez. Monto = lo pagado de más: suma de los pagos
menos el total de la factura. Así los abonos parciales legítimos no son hallazgos.

El período se aplica a la factura (o, si no está cargada, al primer pago). Los pagos se toman todos los cargados,
aunque sean posteriores al corte: un segundo pago de una factura del período es plata que ya salió (en la demo,
SEG-1015 se pagó otra vez el 16 de julio).
"""
from __future__ import annotations

from .base import HallazgoPropuesto, ev_calculo, ev_factura, ev_tabla, pesos


def detectar(ctx) -> list[HallazgoPropuesto]:
    tol = float(ctx.parametros["tolerancia_pesos"])
    pagos = ctx.pagos
    recibidas = ctx.facturas[(ctx.facturas["direccion"] == "recibida") & (ctx.facturas["tipo"] == "factura")]
    salida = []
    for (nit, num), grupo in pagos.groupby(["nit", "num_norm"]):
        if len(grupo) < 2:
            continue
        fac = recibidas[(recibidas["nit_emisor"] == nit) & (recibidas["num_norm"] == num)]
        grupo = grupo.sort_values("fecha_pago")
        pagado = float(grupo["valor"].sum())
        if fac.empty and not ctx.desde <= grupo["fecha_pago"].iloc[0] <= ctx.hasta:
            continue
        if not fac.empty and not ctx.desde <= fac.iloc[0]["fecha_emision"] <= ctx.hasta:
            continue
        if fac.empty:
            total, evid = float(grupo["valor"].iloc[0]), []   # sin la factura: lo que sobra después del primer pago
        else:
            f = fac.iloc[0]
            total, evid = float(f["total"]), [ev_factura(f)]
        sobrante = pagado - total
        if sobrante <= tol:
            continue
        salida.append(HallazgoPropuesto(
            "pago_duplicado", fac.iloc[0]["numero"] if not fac.empty else grupo.iloc[0]["factura"], round(sobrante),
            nit, f"Factura pagada {len(grupo)} veces",
            evid + [ev_tabla("pago", "pagos_proveedor", r, f"Pago del {r['fecha_pago']} por {pesos(r['valor'])}")
                    for _, r in grupo.iterrows()]
            + [ev_calculo("suma de los pagos - total de la factura",
                          {"pagos": len(grupo), "pagado": pagado, "total": total}, sobrante)]))
    return salida
