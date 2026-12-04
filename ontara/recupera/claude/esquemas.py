"""Esquemas JSON de la salida estructurada de cada etapa.

La API garantiza que la respuesta cumple el esquema; las reglas que el esquema no puede expresar (ítems que
existan, máximo de palabras, ids completos) las revisan los validadores de `etapas`.
"""
from __future__ import annotations


def _obj(props: dict) -> dict:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


TEXTO = {"type": "string"}
TEXTO_O_NULO = {"type": ["string", "null"]}
NUMERO = {"type": "number"}
NUMERO_O_NULO = {"type": ["number", "null"]}
BOOL = {"type": "boolean"}
CONFIANZA = {"type": "number", "description": "0 a 1: qué tan seguro estás de haberlo leído bien"}

# --- Leer contratos (Sonnet) ---------------------------------------------------------------------------
_ITEM = _obj({
    "item_id": {"type": "string", "description": "Código corto en mayúsculas, por ejemplo FLETE_PAL_BUN"},
    "descripcion": TEXTO, "unidad": TEXTO_O_NULO, "precio_unitario": NUMERO,
    "incluye_iva": BOOL, "excluido_iva": BOOL,
    "recurrente": {"type": "boolean", "description": "Se factura repetidamente con el mismo valor (viajes, bultos)"},
    "clausula": TEXTO_O_NULO, "pagina": {"type": ["integer", "null"]}, "confianza": CONFIANZA})
_DESCUENTO = _obj({
    "tipo": {"type": "string", "enum": ["volumen_mensual", "pronto_pago", "otro"]},
    "condicion": TEXTO, "umbral": NUMERO_O_NULO, "comparador": {"type": ["string", "null"], "description": "\">\" o \">=\""},
    "dias_max": {"type": ["integer", "null"]}, "porcentaje": NUMERO, "base": TEXTO_O_NULO, "forma": TEXTO_O_NULO,
    "clausula": TEXTO_O_NULO, "pagina": {"type": ["integer", "null"]}, "confianza": CONFIANZA})
_PAGO = {"anyOf": [_obj({"plazo_dias": {"type": ["integer", "null"]}, "clausula": TEXTO_O_NULO,
                         "confianza": CONFIANZA}), {"type": "null"}]}
_FACTURACION = {"anyOf": [_obj({"facturar_cada_remision": BOOL, "plazo_dias_habiles": {"type": ["integer", "null"]},
                                "clausula": TEXTO_O_NULO, "confianza": CONFIANZA}), {"type": "null"}]}
CONTRATOS = _obj({"contratos": {"type": "array", "items": _obj({
    "contrato": {"type": "string", "description": "Número o código del contrato"},
    "contraparte_nit": {"type": "string", "description": "El alias de la contraparte tal como aparece en el texto"},
    "contraparte": TEXTO,
    "rol_contraparte": {"type": "string", "enum": ["proveedor", "cliente"]},
    "vigencia": _obj({"desde": TEXTO_O_NULO, "hasta": TEXTO_O_NULO}),
    "items": {"type": "array", "items": _ITEM},
    "descuentos": {"type": "array", "items": _DESCUENTO},
    "pago": _PAGO,
    "obligaciones_facturacion": _FACTURACION,
    "dudas": {"type": "array", "items": TEXTO,
              "description": "Lo que no se pudo leer con certeza, para que lo revise el analista"}})}})

# --- Clasificar líneas (Haiku) ------------------------------------------------------------------------
CLASIFICACION = _obj({"lineas": {"type": "array", "items": _obj({
    "linea_id": {"type": "integer"},
    "item": {"type": ["string", "null"], "description": "Código del ítem del catálogo, o null si ninguno aplica"},
    "confianza": CONFIANZA})}})

# --- Decidir casos dudosos (Opus) ---------------------------------------------------------------------
DUDOSOS = _obj({"casos": {"type": "array", "items": _obj({
    "id": TEXTO, "es_fuga": BOOL, "confianza": CONFIANZA,
    "razon": {"type": "string", "description": "Una o dos frases con el motivo, citando la evidencia"}})}})

# --- Explicar un hallazgo (Sonnet) --------------------------------------------------------------------
EXPLICACION = _obj({
    "recuperable": {"type": "string", "description": "Cuánto se puede recuperar o qué está en riesgo, en una frase"},
    "explicacion": {"type": "string", "description": "Qué pasó, en lenguaje de gerente"},
    "soporte": {"type": "string", "description": "Documentos y cláusulas que lo prueban"},
    "accion": {"type": "string", "description": "Qué hacer ahora y con quién"}})

# --- Resumen ejecutivo (Opus) -------------------------------------------------------------------------
RESUMEN = _obj({
    "resumen": TEXTO,
    "recuperable": {"type": "string", "description": "Párrafo solo sobre el dinero recuperable"},
    "en_riesgo": {"type": "string", "description": "Párrafo solo sobre la cartera en riesgo"},
    "impuestos": {"type": "string", "description": "Párrafo solo sobre impuestos; vacío si no hay"},
    "prioridades": {"type": "array", "items": TEXTO},
    "advertencias": {"type": "array", "items": TEXTO}})
