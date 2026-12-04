"""Las 9 reglas del detector de Recupera. Cada una: `detectar(contexto) -> list[HallazgoPropuesto]`, sin base de
datos ni Claude, para poder probarlas solas."""
from . import (cartera_riesgo, casi_duplicada, descuento_volumen, despacho_sin_facturar, iva_mal_liquidado,
               pago_duplicado, precio_compra, pronto_pago, venta_bajo_contrato)
from .base import HallazgoPropuesto

REGLAS = {
    "precio_compra": precio_compra.detectar,
    "descuento_volumen": descuento_volumen.detectar,
    "pronto_pago": pronto_pago.detectar,
    "pago_duplicado": pago_duplicado.detectar,
    "casi_duplicada": casi_duplicada.detectar,
    "venta_bajo_contrato": venta_bajo_contrato.detectar,
    "despacho_sin_facturar": despacho_sin_facturar.detectar,
    "cartera_riesgo": cartera_riesgo.detectar,
    "iva_mal_liquidado": iva_mal_liquidado.detectar,
}

__all__ = ["REGLAS", "HallazgoPropuesto"]
