"""Capa 2 de Recupera: tablas de la ontología.

Viven en la misma base del cliente que el resto de Ontara (un cliente = un despliegue = una base) y se registran en
`db.metadata`, así que `db.crear_motor` las crea con `create_all` igual que las demás.

Reutiliza de Ontara: `recaudos` (pagos recibidos de clientes), `clientes` (se copian a `terceros`), `cargas`
(mapeo de columnas y semáforo de cada CSV/Excel) y `reglas_version` (parámetros versionados).

Procedencia: toda fila que sale de un documento guarda `archivo_id` y `ubicacion` ("fila 12", "pagina 3",
"cac:InvoiceLine[2]") para poder mostrar la evidencia de cada hallazgo.
"""
from __future__ import annotations

from sqlalchemy import (
    JSON, Boolean, CheckConstraint, Column, Date, DateTime, Float, ForeignKey, Integer, String, Table, Text,
    UniqueConstraint,
)

from ..db import ahora, metadata

# --- Empresa y terceros -------------------------------------------------------------------------
# Una sola fila: la empresa cliente de C&M LABS en este despliegue, con las tarifas pactadas.
empresa = Table(
    "empresa", metadata,
    Column("id", Integer, primary_key=True),
    Column("nit", String(20), nullable=False),
    Column("nombre", String(255), nullable=False),
    Column("tarifas", JSON, nullable=False, default=dict),         # sobrescribe las de reglas/recupera.yaml
    Column("contrato_firmado_en", Date),                           # vacío = solo diagnóstico (sin detalle)
    Column("actualizada_en", DateTime, default=ahora),
    CheckConstraint("id = 1", name="empresa_una_fila"),
)

terceros = Table(
    "terceros", metadata,
    Column("nit", String(20), primary_key=True),
    Column("nombre", String(255), nullable=False),
    Column("es_cliente", Boolean, nullable=False, default=False),
    Column("es_proveedor", Boolean, nullable=False, default=False),
    Column("actualizado_en", DateTime, default=ahora),
)

# --- Capa 1: archivos originales ----------------------------------------------------------------
archivos = Table(
    "archivos", metadata,
    Column("id", Integer, primary_key=True),
    Column("nombre", String(255), nullable=False),
    Column("tipo", String(30), nullable=False),        # xml_fe | contrato | pagos | remisiones | recaudos
    Column("sha256", String(64), nullable=False, unique=True),
    Column("ruta", String(1024), nullable=False),      # gs://bucket/originales/<sha256> o carpeta local
    Column("bytes", Integer, nullable=False),
    Column("carga_id", Integer, ForeignKey("cargas.id")),  # si entró como CSV/Excel por el flujo de cargas
    Column("subido_por", String(120)),
    Column("subido_en", DateTime, default=ahora),
)

# --- Contratos y lo pactado --------------------------------------------------------------------
contratos = Table(
    "contratos", metadata,
    Column("id", Integer, primary_key=True),
    Column("codigo", String(60), nullable=False),      # CT-2026-014
    Column("nit_contraparte", String(20), ForeignKey("terceros.nit"), nullable=False, index=True),
    Column("lado", String(10), nullable=False),        # compra (proveedor) | venta (cliente)
    Column("vigente_desde", Date),
    Column("vigente_hasta", Date),
    Column("archivo_id", Integer, ForeignKey("archivos.id")),
    Column("dudas", JSON, nullable=False, default=list),  # lo que Claude marcó como ambiguo
    Column("revisado_por", String(120)),               # analista que confirmó los términos
    Column("creado_en", DateTime, default=ahora),
    UniqueConstraint("codigo", "nit_contraparte", name="contrato_unico"),
    CheckConstraint("lado in ('compra', 'venta')", name="contrato_lado"),
)

items_contractuales = Table(
    "items_contractuales", metadata,
    Column("id", Integer, primary_key=True),
    Column("contrato_id", Integer, ForeignKey("contratos.id"), nullable=False, index=True),
    Column("item_id", String(80), nullable=False),     # FLETE_PAL_BUN
    Column("descripcion", Text, nullable=False),
    Column("unidad", String(30)),
    Column("precio_unitario", Float, nullable=False),
    Column("incluye_iva", Boolean, nullable=False, default=False),
    Column("excluido_iva", Boolean, nullable=False, default=False),
    Column("recurrente", Boolean, nullable=False, default=True),  # viajes, bultos: se excluyen de casi duplicados
    Column("vigente_desde", Date),
    Column("vigente_hasta", Date),
    Column("clausula", String(60)),
    Column("archivo_id", Integer, ForeignKey("archivos.id")),
    Column("ubicacion", String(120)),
    UniqueConstraint("contrato_id", "item_id", name="item_contractual_unico"),
)

terminos_contractuales = Table(
    "terminos_contractuales", metadata,
    Column("id", Integer, primary_key=True),
    Column("contrato_id", Integer, ForeignKey("contratos.id"), nullable=False, index=True),
    # precio | descuento_volumen | pronto_pago | plazo_pago | facturar_remision | vigencia
    Column("tipo", String(30), nullable=False),
    Column("valor", JSON, nullable=False),             # p. ej. {"umbral": 40, "comparador": ">", "porcentaje": 5}
    Column("clausula", String(60)),
    Column("texto_clausula", Text),                    # el texto de la cláusula, para la evidencia
    Column("confianza", Float, nullable=False, default=1.0),
    Column("origen", String(10), nullable=False, default="claude"),  # claude | manual
    Column("archivo_id", Integer, ForeignKey("archivos.id")),
    Column("ubicacion", String(120)),
)

# --- Documentos transaccionales ------------------------------------------------------------------
# Facturas electrónicas (emitidas y recibidas) y notas crédito/débito. Es otro grano que la tabla `facturas` de
# Cartera (foto de saldos por corte); se cruzan por NIT + número.
facturas_fe = Table(
    "facturas_fe", metadata,
    Column("id", Integer, primary_key=True),
    # Deduplicación: mismo CUFE y mismo número = el mismo documento cargado dos veces. Un CUFE repetido con otro
    # número no es un duplicado de carga sino una anomalía (documento copiado): se guarda y se marca.
    Column("cufe", String(120), index=True),           # vacío si el documento no trae CUFE
    Column("cufe_repetido", Boolean, nullable=False, default=False, server_default="0"),
    Column("tipo", String(15), nullable=False, default="factura"),  # factura | nota_credito | nota_debito
    Column("direccion", String(10), nullable=False),   # emitida | recibida
    Column("numero", String(60), nullable=False),
    Column("numero_normalizado", String(60), nullable=False, index=True),  # MAN-1031 -> MAN1031
    Column("nit_emisor", String(20), nullable=False, index=True),
    Column("nit_receptor", String(20), nullable=False, index=True),
    Column("fecha_emision", Date, nullable=False),
    Column("fecha_vencimiento", Date),
    Column("moneda", String(3), nullable=False, default="COP"),
    Column("subtotal", Float),
    Column("impuestos", Float),
    # {"encabezado": [{esquema, nombre, base, tarifa, valor}], "iva_lineas": x}: lo usa la regla 9 (IVA mal liquidado)
    Column("impuestos_detalle", JSON),
    Column("total", Float, nullable=False),
    Column("nota", Text),
    Column("remision", String(60), index=True),        # extraída de la nota con una expresión configurable
    Column("factura_referencia", String(60)),          # notas crédito/débito: factura que afectan
    Column("archivo_id", Integer, ForeignKey("archivos.id")),
    Column("ubicacion", String(120)),
    Column("cargada_en", DateTime, default=ahora),
    UniqueConstraint("cufe", "numero", name="fe_cufe_numero"),
    CheckConstraint("direccion in ('emitida', 'recibida')", name="fe_direccion"),
    CheckConstraint("tipo in ('factura', 'nota_credito', 'nota_debito')", name="fe_tipo"),
)

lineas_fe = Table(
    "lineas_fe", metadata,
    Column("id", Integer, primary_key=True),
    Column("factura_id", Integer, ForeignKey("facturas_fe.id"), nullable=False, index=True),
    Column("linea", Integer, nullable=False),
    Column("descripcion", Text, nullable=False),
    Column("cantidad", Float, nullable=False),
    Column("unidad", String(20)),
    Column("precio_unitario", Float, nullable=False),
    Column("valor", Float, nullable=False),            # LineExtensionAmount
    Column("item_contractual_id", Integer, ForeignKey("items_contractuales.id")),
    Column("sin_contrato", Boolean, nullable=False, default=False),  # Claude la clasificó como SIN_CONTRATO
    Column("confianza", Float),
    Column("clasificada_por", String(10)),             # claude | manual | regla
    Column("ubicacion", String(120)),
    UniqueConstraint("factura_id", "linea", name="linea_fe_unica"),
)

pagos_proveedor = Table(
    "pagos_proveedor", metadata,
    Column("id", Integer, primary_key=True),
    Column("carga_id", Integer, ForeignKey("cargas.id"), index=True),
    Column("factura", String(60), nullable=False, index=True),
    Column("nit", String(20), nullable=False, index=True),
    Column("fecha_pago", Date, nullable=False),
    Column("valor", Float, nullable=False),
    Column("referencia", String(120)),
    Column("archivo_id", Integer, ForeignKey("archivos.id")),
    Column("ubicacion", String(120)),
)

remisiones = Table(
    "remisiones", metadata,
    Column("id", Integer, primary_key=True),
    Column("carga_id", Integer, ForeignKey("cargas.id"), index=True),
    Column("remision", String(60), nullable=False, index=True),
    Column("fecha", Date, nullable=False),
    Column("nit", String(20), nullable=False, index=True),
    Column("producto", String(255)),                   # opcional: si falta, sale del contrato de venta
    Column("cantidad", Float, nullable=False),
    Column("archivo_id", Integer, ForeignKey("archivos.id")),
    Column("ubicacion", String(120)),
)

# --- Auditorías y uso de Claude ------------------------------------------------------------------
auditorias = Table(
    "auditorias", metadata,
    Column("id", Integer, primary_key=True),
    Column("periodo_desde", Date, nullable=False),
    Column("periodo_hasta", Date, nullable=False),
    Column("fecha_corte", Date, nullable=False),
    Column("modo", String(10), nullable=False, default="historico"),     # historico (Batch) | mensual
    Column("estado", String(12), nullable=False, default="en_curso"),    # en_curso | pausada | terminada | fallida
    Column("tope_costo_usd", Float),
    Column("costo_usd", Float, nullable=False, default=0.0),
    Column("regla_version_id", Integer, ForeignKey("reglas_version.id")),
    Column("resumen", Text),                           # resumen ejecutivo (Claude Opus)
    Column("creada_por", String(120)),
    Column("creada_en", DateTime, default=ahora),
    Column("terminada_en", DateTime),
    CheckConstraint("modo in ('historico', 'mensual')", name="auditoria_modo"),
    CheckConstraint("estado in ('en_curso', 'pausada', 'terminada', 'fallida')", name="auditoria_estado"),
)

uso_claude = Table(
    "uso_claude", metadata,
    Column("id", Integer, primary_key=True),
    Column("auditoria_id", Integer, ForeignKey("auditorias.id"), index=True),
    Column("etapa", String(30), nullable=False),       # extraer_terminos | clasificar_lineas | decidir_dudosos | ...
    Column("modelo", String(60), nullable=False),
    Column("lote_id", String(120)),                    # id del batch o del lote de 25 facturas
    Column("en_batch", Boolean, nullable=False, default=False),
    Column("tokens_estimados", Integer),               # conteo de la API antes de enviar
    Column("tokens_entrada", Integer, nullable=False, default=0),
    Column("tokens_salida", Integer, nullable=False, default=0),
    Column("tokens_cache_escritura", Integer, nullable=False, default=0),
    Column("tokens_cache_lectura", Integer, nullable=False, default=0),
    Column("costo_usd", Float, nullable=False, default=0.0),
    Column("costo_cop", Float, nullable=False, default=0.0),
    Column("resultado", String(15), nullable=False, default="ok"),  # ok | reintento | revision_humana | error
    Column("fecha", DateTime, default=ahora),
)

# --- Hallazgos -----------------------------------------------------------------------------------
hallazgos = Table(
    "hallazgos", metadata,
    Column("id", Integer, primary_key=True),
    Column("auditoria_id", Integer, ForeignKey("auditorias.id"), nullable=False, index=True),
    Column("tipo", String(30), nullable=False),        # ver hallazgos.TIPOS
    Column("lado", String(10), nullable=False),        # compras | ventas | tesoreria | impuestos
    # recuperable | en_riesgo (cartera, nunca se suma al recuperable) | impuestos
    Column("categoria", String(12), nullable=False),
    Column("nit_tercero", String(20), ForeignKey("terceros.nit"), index=True),
    Column("referencia", String(120), nullable=False),  # factura, remisión o "Fletes 2026-03"
    Column("contrato_id", Integer, ForeignKey("contratos.id")),
    Column("monto", Float, nullable=False),            # siempre lo calcula una regla o el analista, nunca Claude
    Column("estado", String(20), nullable=False, default="detectado"),
    Column("motivo_descarte", String(40)),
    Column("propuesto_por", String(10), nullable=False, default="regla"),  # regla | claude | manual
    Column("confianza", Float),
    Column("explicacion", Text),                       # para el gerente (Claude Sonnet, máx. 120 palabras)
    Column("accion_sugerida", Text),
    Column("huella", String(64), nullable=False, unique=True),  # tipo + referencia: no se duplica al re-auditar
    Column("creado_en", DateTime, default=ahora),
    Column("actualizado_en", DateTime, default=ahora),
    CheckConstraint("categoria in ('recuperable', 'en_riesgo', 'impuestos')", name="hallazgo_categoria"),
    CheckConstraint("monto >= 0", name="hallazgo_monto"),
)

evidencias = Table(
    "evidencias", metadata,
    Column("id", Integer, primary_key=True),
    Column("hallazgo_id", Integer, ForeignKey("hallazgos.id"), nullable=False, index=True),
    Column("tipo", String(15), nullable=False),        # factura | linea | pago | remision | recaudo | clausula | calculo
    Column("descripcion", Text, nullable=False),
    Column("tabla", String(40)),                       # tabla de origen (facturas_fe, pagos_proveedor, ...)
    Column("fila_id", Integer),                        # id en esa tabla
    Column("termino_id", Integer, ForeignKey("terminos_contractuales.id")),
    Column("archivo_id", Integer, ForeignKey("archivos.id")),
    Column("ubicacion", String(120)),
    Column("calculo", JSON),                           # {"formula": "...", "valores": {...}, "resultado": 119000}
)

reclamos = Table(
    "reclamos", metadata,
    Column("id", Integer, primary_key=True),
    Column("hallazgo_id", Integer, ForeignKey("hallazgos.id"), nullable=False, index=True),
    Column("fecha", Date, nullable=False),
    Column("canal", String(20)),                       # correo | carta | reunion | otro
    Column("carta", Text),                             # carta enviada (borrador de Claude editado)
    Column("respuesta", Text),
    Column("usuario", String(120), nullable=False),
    Column("creado_en", DateTime, default=ahora),
)

recuperaciones = Table(
    "recuperaciones", metadata,
    Column("id", Integer, primary_key=True),
    Column("hallazgo_id", Integer, ForeignKey("hallazgos.id"), nullable=False, index=True),
    Column("tipo", String(20), nullable=False),        # dinero | nota_credito | descuento_en_pago
    Column("valor", Float, nullable=False),
    Column("fecha", Date, nullable=False),
    Column("soporte", Text),                           # número de nota crédito, consignación, etc.
    Column("usuario", String(120), nullable=False),
    Column("creado_en", DateTime, default=ahora),
    CheckConstraint("valor > 0", name="recuperacion_valor"),
    CheckConstraint("tipo in ('dinero', 'nota_credito', 'descuento_en_pago')", name="recuperacion_tipo"),
)

# Bitácora: quién vio o cambió cada hallazgo (Ley 1581 y control interno).
hallazgo_eventos = Table(
    "hallazgo_eventos", metadata,
    Column("id", Integer, primary_key=True),
    Column("hallazgo_id", Integer, ForeignKey("hallazgos.id"), nullable=False, index=True),
    Column("evento", String(20), nullable=False),      # ver | validar | presentar | ... | nota | sistema
    Column("usuario", String(120), nullable=False),
    Column("rol", String(20)),
    Column("estado_antes", String(20)),
    Column("estado_despues", String(20)),
    Column("motivo", String(40)),
    Column("detalle", Text),
    Column("fecha", DateTime, default=ahora),
)
