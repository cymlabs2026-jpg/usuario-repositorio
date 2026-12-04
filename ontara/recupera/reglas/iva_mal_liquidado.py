"""Regla 9. IVA mal liquidado (compras).

En una factura recibida, el IVA cobrado (cac:TaxSubtotal del encabezado, esquema DIAN 01) es mayor que la base
gravable por la tarifa que la misma factura declara. Monto = IVA cobrado - base x tarifa. Solo se marca el exceso:
un IVA cobrado de menos no es dinero que la empresa haya perdido.

Es una regla aritmética sobre el XML, sin contrato ni Claude. Va en la categoría "impuestos": la corrección la pide
el proveedor con una nota crédito, y el contador revisa el efecto en la declaración de IVA.
"""
from __future__ import annotations

from .base import HallazgoPropuesto, ev_calculo, ev_factura, pesos

ESQUEMA_IVA = "01"


def _subtotales_iva(detalle) -> list[dict]:
    if not isinstance(detalle, dict):
        return []
    return [s for s in detalle.get("encabezado") or []
            if (s.get("esquema") == ESQUEMA_IVA or (s.get("nombre") or "").upper() == "IVA")
            and s.get("base") is not None and s.get("tarifa") is not None and s.get("valor") is not None]


def detectar(ctx) -> list[HallazgoPropuesto]:
    tol = float(ctx.parametros["tolerancia_pesos"])
    fac = ctx.facturas
    if "impuestos_detalle" not in fac.columns:
        return []
    fac = ctx.en_periodo(fac[(fac["direccion"] == "recibida") & (fac["tipo"] == "factura")])
    salida = []
    for _, f in fac.iterrows():
        subtotales = _subtotales_iva(f["impuestos_detalle"])
        if not subtotales:
            continue
        cobrado = sum(float(s["valor"]) for s in subtotales)
        base = sum(float(s["base"]) for s in subtotales)
        esperado = sum(float(s["base"]) * float(s["tarifa"]) / 100 for s in subtotales)
        exceso = cobrado - esperado
        if exceso <= tol:
            continue
        tarifas = ", ".join(f"{float(s['tarifa']):g} %" for s in subtotales)
        valores = {"base_gravable": base, "tarifa": tarifas, "iva_cobrado": cobrado, "iva_correcto": round(esperado, 2)}
        iva_lineas = (f["impuestos_detalle"] or {}).get("iva_lineas")
        if iva_lineas is not None:
            valores["iva_en_lineas"] = iva_lineas
        salida.append(HallazgoPropuesto(
            "iva_mal_liquidado", f["numero"], round(exceso), f["nit_emisor"],
            f"IVA cobrado de más: {pesos(cobrado)} sobre una base de {pesos(base)} al {tarifas}",
            [ev_factura(f), ev_calculo("IVA cobrado - base gravable x tarifa", valores, exceso)]))
    return salida
