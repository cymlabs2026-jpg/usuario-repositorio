"""Piso 1 (Datos) y piso 4 (Decisiones): esquema de la base de datos del cliente.

Funciona igual en PostgreSQL (producción) y SQLite (local y pruebas).
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    JSON, Boolean, Column, Date, DateTime, Float, ForeignKey, Integer, MetaData,
    String, Table, Text, create_engine, inspect, text,
)
from sqlalchemy.engine import Engine

from . import config

metadata = MetaData()


def ahora() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# --- Capa 1: integración ----------------------------------------------------
cargas = Table(
    "cargas", metadata,
    Column("id", Integer, primary_key=True),
    Column("tipo", String(20), nullable=False, default="cartera",
           server_default="cartera"),                       # cartera | ventas | lineas | pagos | inventario | recaudos
    Column("creada_en", DateTime, nullable=False, default=ahora),
    Column("fecha_corte", Date, nullable=False),
    Column("archivo", String(255)),
    Column("usuario", String(120)),
    Column("filas_total", Integer, nullable=False),
    Column("filas_validas", Integer, nullable=False),
    Column("semaforo", String(10), nullable=False),        # verde | amarillo | rojo
    Column("calidad", JSON, nullable=False),                # detalle de cada validación
    Column("mapeo", JSON, nullable=False),                  # campo estándar -> columna original
)

# --- Capa 2: ontología ------------------------------------------------------
clientes = Table(
    "clientes", metadata,
    Column("nit", String(20), primary_key=True),
    Column("nombre", String(255), nullable=False),
    Column("cupo", Float),
    Column("vendedor", String(120)),
    Column("actualizado_en", DateTime, default=ahora),
)

facturas = Table(
    "facturas", metadata,
    Column("id", Integer, primary_key=True),
    Column("carga_id", Integer, ForeignKey("cargas.id"), nullable=False, index=True),
    Column("nit", String(20), nullable=False, index=True),
    Column("numero", String(60), nullable=False),
    Column("fecha_emision", Date, nullable=False),
    Column("fecha_vencimiento", Date, nullable=False),
    Column("valor", Float),
    Column("saldo", Float, nullable=False),
    Column("vendedor", String(120)),
)

ventas = Table(
    "ventas", metadata,
    Column("id", Integer, primary_key=True),
    Column("carga_id", Integer, ForeignKey("cargas.id"), nullable=False, index=True),
    Column("nit", String(20), nullable=False, index=True),
    Column("numero", String(60), nullable=False),
    Column("fecha", Date, nullable=False),
    Column("valor", Float, nullable=False),
    Column("vendedor", String(120)),
)

lineas_venta = Table(
    "lineas_venta", metadata,
    Column("id", Integer, primary_key=True),
    Column("carga_id", Integer, ForeignKey("cargas.id"), nullable=False, index=True),
    Column("nit", String(20), nullable=False, index=True),
    Column("numero", String(60), nullable=False),
    Column("fecha", Date, nullable=False),
    Column("producto", String(255), nullable=False, index=True),
    Column("valor", Float, nullable=False),                 # venta neta de la línea
    Column("costo", Float, nullable=False),                 # costo total de la línea
    Column("descuento", Float),                             # descuento en pesos (opcional)
    Column("cantidad", Float),
    Column("vendedor", String(120)),
)

cuentas_por_pagar = Table(
    "cuentas_por_pagar", metadata,
    Column("id", Integer, primary_key=True),
    Column("carga_id", Integer, ForeignKey("cargas.id"), nullable=False, index=True),
    Column("nit", String(20), nullable=False, index=True),
    Column("proveedor", String(255), nullable=False),
    Column("numero", String(60), nullable=False),
    Column("fecha_emision", Date),
    Column("fecha_vencimiento", Date, nullable=False),
    Column("saldo", Float, nullable=False),
    Column("categoria", String(120)),
)

saldos_caja = Table(
    "saldos_caja", metadata,
    Column("id", Integer, primary_key=True),
    Column("carga_id", Integer, ForeignKey("cargas.id"), nullable=False, index=True),
    Column("saldo_bancos", Float, nullable=False),          # saldo en bancos a la fecha de corte
)

existencias = Table(
    "existencias", metadata,
    Column("id", Integer, primary_key=True),
    Column("carga_id", Integer, ForeignKey("cargas.id"), nullable=False, index=True),
    Column("producto", String(255), nullable=False, index=True),
    Column("bodega", String(120)),
    Column("cantidad", Float, nullable=False),
    Column("costo_total", Float, nullable=False),            # cantidad × costo unitario
)

pedidos = Table(
    "pedidos", metadata,
    Column("id", Integer, primary_key=True),
    Column("carga_id", Integer, ForeignKey("cargas.id"), nullable=False, index=True),
    Column("nit", String(40), nullable=False, index=True),
    Column("pedido", String(80), nullable=False),
    Column("producto", String(255)),
    Column("cantidad", Float),
    Column("valor", Float, nullable=False),
    Column("fecha_pedido", Date, nullable=False),
    Column("fecha_compromiso", Date, nullable=False),         # fecha prometida al cliente
    Column("fecha_despacho", Date),                           # vacía = pendiente
    Column("ciudad", String(120)),
)

reglas_version = Table(
    "reglas_version", metadata,
    Column("id", Integer, primary_key=True),
    Column("paquete", String(40), nullable=False),
    Column("version", Integer, nullable=False),
    Column("parametros", JSON, nullable=False),
    Column("creada_en", DateTime, default=ahora),
    Column("creada_por", String(120)),
    Column("nota", Text),
)

# --- Memoria de decisiones ----------------------------------------------------
decisiones = Table(
    "decisiones", metadata,
    Column("id", Integer, primary_key=True),
    Column("paquete", String(40), nullable=False),          # cartera, margen, ...
    Column("tipo", String(40), nullable=False),             # cobrar, congelar_credito
    Column("nit", String(20), nullable=False, index=True),
    Column("estado", String(20), nullable=False),           # ver ESTADOS en decisiones.py
    Column("prioridad", Float, nullable=False),
    Column("recomendacion", Text, nullable=False),
    Column("motivo", Text, nullable=False),
    Column("evidencia", JSON, nullable=False),
    Column("regla_version_id", Integer, ForeignKey("reglas_version.id"), nullable=False),
    Column("carga_origen_id", Integer, ForeignKey("cargas.id"), nullable=False),
    Column("carga_actual_id", Integer, ForeignKey("cargas.id"), nullable=False),
    Column("saldo_vencido_inicial", Float, nullable=False),
    Column("nivel_aprobacion", String(20), nullable=False, default="lider",
           server_default="lider"),                         # lider | gerente (matriz de delegación)
    Column("grupo", String(20), nullable=False, default="tratamiento",
           server_default="tratamiento"),                   # tratamiento | control | fuera
    # Foto de las variables del cliente cuando se detectó la decisión (para aprender después).
    Column("variables", JSON, nullable=False, default=dict, server_default="{}"),
    Column("creada_en", DateTime, default=ahora),
    Column("actualizada_en", DateTime, default=ahora),
)

acciones = Table(
    "acciones", metadata,
    Column("id", Integer, primary_key=True),
    Column("decision_id", Integer, ForeignKey("decisiones.id"), nullable=False, index=True),
    Column("tipo", String(30), nullable=False),             # aprobar, ajustar, descartar, ejecutar, nota, sistema
    Column("usuario", String(120), nullable=False),
    Column("detalle", Text),
    Column("fecha", DateTime, default=ahora),
    # Datos estructurados para aprender (ver aprendizaje.py): por qué se descartó o ajustó,
    # cómo se gestionó y qué se prometió.
    Column("motivo", String(40)),                           # ver decisiones.MOTIVOS
    Column("canal", String(20)),                            # ver decisiones.CANALES
    Column("fecha_compromiso", Date),                       # fecha en que el cliente prometió pagar
    Column("monto_compromiso", Float),                      # monto que prometió pagar
)

resultados = Table(
    "resultados", metadata,
    Column("id", Integer, primary_key=True),
    Column("decision_id", Integer, ForeignKey("decisiones.id"), nullable=False, index=True),
    Column("carga_id", Integer, ForeignKey("cargas.id"), nullable=False),
    Column("saldo_vencido_antes", Float, nullable=False),
    Column("saldo_vencido_despues", Float, nullable=False),
    Column("pesos_recuperados", Float, nullable=False),
    Column("atendida", Boolean, nullable=False),            # hubo aprobación o ejecución antes de medir
    Column("medido_en", DateTime, default=ahora),
)

resultados_comercial = Table(
    "resultados_comercial", metadata,
    Column("id", Integer, primary_key=True),
    Column("decision_id", Integer, ForeignKey("decisiones.id"), nullable=False, index=True),
    Column("carga_id", Integer, ForeignKey("cargas.id"), nullable=False),
    Column("ventas_despues", Float, nullable=False),        # ventas del cliente desde que se detectó
    Column("volvio_a_comprar", Boolean, nullable=False),
    Column("atendida", Boolean, nullable=False),
    Column("medido_en", DateTime, default=ahora),
)

resultados_margen = Table(
    "resultados_margen", metadata,
    Column("id", Integer, primary_key=True),
    Column("decision_id", Integer, ForeignKey("decisiones.id"), nullable=False, index=True),
    Column("carga_id", Integer, ForeignKey("cargas.id"), nullable=False),
    Column("margen_antes_pct", Float, nullable=False),
    Column("margen_despues_pct", Float, nullable=False),
    Column("ventas_despues", Float, nullable=False),
    Column("utilidad_adicional", Float, nullable=False),    # (margen después - antes) × ventas después
    Column("atendida", Boolean, nullable=False),
    Column("medido_en", DateTime, default=ahora),
)

# Recaudos: pagos recibidos de clientes (recibos de caja). Dan la fecha real de pago de cada factura.
recaudos = Table(
    "recaudos", metadata,
    Column("id", Integer, primary_key=True),
    Column("carga_id", Integer, ForeignKey("cargas.id"), nullable=False, index=True),
    Column("nit", String(20), nullable=False, index=True),
    Column("factura", String(60), nullable=False),         # número de la factura que se paga
    Column("fecha_pago", Date, nullable=False),
    Column("valor", Float, nullable=False),
    Column("recibo", String(60)),
)

# Textos que Claude redactó y la versión que la persona aprobó o envió (ejemplos para aprender el tono).
textos_aprobados = Table(
    "textos_aprobados", metadata,
    Column("id", Integer, primary_key=True),
    Column("decision_id", Integer, ForeignKey("decisiones.id"), nullable=False, index=True),
    Column("tipo", String(30), nullable=False),             # mensaje_cobro
    Column("borrador", Text, nullable=False),
    Column("final", Text, nullable=False),
    Column("editado", Boolean, nullable=False),
    Column("usuario", String(120), nullable=False),
    Column("fecha", DateTime, default=ahora),
)

proyecciones_caja = Table(
    "proyecciones_caja", metadata,
    Column("id", Integer, primary_key=True),
    Column("carga_id", Integer, ForeignKey("cargas.id"), nullable=False, index=True),
    Column("semana", Integer, nullable=False),              # 1 a 13
    Column("inicio", Date, nullable=False),
    Column("fin", Date, nullable=False),
    Column("cobros_cartera", Float, nullable=False),
    Column("cobros_ventas_nuevas", Float, nullable=False),
    Column("pagos_proveedores", Float, nullable=False),
    Column("compras_nuevas", Float, nullable=False),
    Column("gastos_fijos", Float, nullable=False),
    Column("saldo_final", Float, nullable=False),
)

resultados_caja = Table(
    "resultados_caja", metadata,
    Column("id", Integer, primary_key=True),
    Column("decision_id", Integer, ForeignKey("decisiones.id"), nullable=False, index=True),
    Column("carga_id", Integer, ForeignKey("cargas.id"), nullable=False),
    Column("monto_antes", Float, nullable=False),           # déficit o pago a mover al detectarla
    Column("monto_despues", Float, nullable=False),         # lo que queda sin resolver en este reporte
    Column("cubierto", Float, nullable=False),
    Column("atendida", Boolean, nullable=False),
    Column("medido_en", DateTime, default=ahora),
)

resultados_inventario = Table(
    "resultados_inventario", metadata,
    Column("id", Integer, primary_key=True),
    Column("decision_id", Integer, ForeignKey("decisiones.id"), nullable=False, index=True),
    Column("carga_id", Integer, ForeignKey("cargas.id"), nullable=False),
    Column("capital_antes", Float, nullable=False),         # capital liberable (o compra sugerida) al detectarla
    Column("capital_despues", Float, nullable=False),
    Column("liberado", Float, nullable=False),
    Column("quiebre", Boolean, nullable=False),             # el producto se agotó (cantidad en cero)
    Column("cobertura_dias", Float),
    Column("atendida", Boolean, nullable=False),
    Column("medido_en", DateTime, default=ahora),
)

resultados_despacho = Table(
    "resultados_despacho", metadata,
    Column("id", Integer, primary_key=True),
    Column("decision_id", Integer, ForeignKey("decisiones.id"), nullable=False, index=True),
    Column("carga_id", Integer, ForeignKey("cargas.id"), nullable=False),
    Column("pedidos", Integer, nullable=False),               # pedidos en alerta (o despachados después de la decisión)
    Column("despachados", Integer, nullable=False),           # despachados (o, en recuperar cumplimiento, a tiempo)
    Column("valor_antes", Float, nullable=False),
    Column("valor_despachado", Float, nullable=False),
    Column("dias_atraso", Float),                             # promedio de días después de la fecha prometida
    Column("cumplimiento_antes", Float),                      # % a tiempo al detectarla (recuperar cumplimiento)
    Column("cumplimiento_despues", Float),
    Column("atendida", Boolean, nullable=False),
    Column("medido_en", DateTime, default=ahora),
)

linea_base = Table(
    "linea_base", metadata,
    Column("id", Integer, primary_key=True),
    Column("carga_id", Integer, ForeignKey("cargas.id"), nullable=False),
    Column("metricas", JSON, nullable=False),
    Column("creada_en", DateTime, default=ahora),
)

consultas_ia = Table(
    "consultas_ia", metadata,
    Column("id", Integer, primary_key=True),
    Column("usuario", String(120), nullable=False),
    Column("pregunta", Text, nullable=False),
    Column("herramientas", JSON, nullable=False),           # qué herramientas usó Claude
    Column("respuesta", Text),
    Column("anonimizado", Boolean, nullable=False),
    Column("modelo", String(60)),
    Column("fecha", DateTime, default=ahora),
)


accesos = Table(
    "accesos", metadata,
    Column("id", Integer, primary_key=True),
    Column("usuario", String(255), nullable=False),
    Column("evento", String(20), nullable=False),           # ingreso | fallido | salida | denegado
    Column("metodo", String(20), nullable=False),           # google | microsoft | clave | demo
    Column("detalle", Text),
    Column("fecha", DateTime, default=ahora),
)


def _migrar(motor: Engine) -> None:
    """Agrega a una base existente las columnas nuevas: las que tienen valor por defecto y las que
    aceptan vacío. Suficiente para el piloto; con varios clientes en producción conviene pasar a Alembic."""
    insp = inspect(motor)
    with motor.begin() as cx:
        for tabla in metadata.sorted_tables:
            if not insp.has_table(tabla.name):
                continue
            existentes = {c["name"] for c in insp.get_columns(tabla.name)}
            for col in tabla.columns:
                if col.name in existentes:
                    continue
                tipo = col.type.compile(dialect=motor.dialect)
                if col.server_default is None:
                    if col.nullable:
                        cx.execute(text(f"ALTER TABLE {tabla.name} ADD COLUMN {col.name} {tipo}"))
                    continue
                defecto = col.server_default.arg
                cx.execute(text(f"ALTER TABLE {tabla.name} ADD COLUMN {col.name} {tipo} "
                                f"NOT NULL DEFAULT '{defecto}'"))


def crear_motor(url: str | None = None) -> Engine:
    from .recupera import tablas as _tablas_recupera  # noqa: F401  registra las tablas de Recupera en metadata
    motor = create_engine(url or config.database_url(), future=True)
    metadata.create_all(motor)
    _migrar(motor)
    return motor
