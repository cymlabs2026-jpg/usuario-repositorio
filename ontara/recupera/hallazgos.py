"""Capa 2 de Recupera: ciclo de vida de un hallazgo y su bitácora.

    detectado -> validado -> presentado -> reclamado -> aceptado -> cobrado -> honorario_facturado
    descartado (con motivo) desde cualquier estado anterior a cobrado

Reglas que no se pueden saltar:
- Nadie valida un hallazgo sin haber abierto antes su evidencia: la app registra el evento "ver" y `validar`
  lo exige al mismo usuario.
- Solo el analista de C&M LABS valida; el gerente del cliente ve todo, puede dejar notas y registrar la respuesta
  del proveedor, pero no valida.
- `reclamar` exige un reclamo registrado y `cobrar` al menos una recuperación (dinero, nota crédito o descuento).
- Cada cambio, y cada vez que alguien abre un hallazgo, queda en `hallazgo_eventos` con usuario, rol y fecha.

Los montos no se escriben en `detalle`: la bitácora no debe repetir datos sensibles que ya están en el hallazgo.
"""
from __future__ import annotations

import hashlib
from datetime import date

from sqlalchemy import func, insert, select, update
from sqlalchemy.engine import Connection, Engine

from ..db import ahora
from .tablas import evidencias, hallazgo_eventos, hallazgos, reclamos, recuperaciones

ESTADOS = ("detectado", "validado", "presentado", "reclamado", "aceptado", "cobrado", "honorario_facturado",
           "descartado")
ABIERTOS = ("detectado", "validado", "presentado", "reclamado", "aceptado")

# Los 9 tipos del detector y su lado y categoría. "manual" es el hallazgo que registra el analista o el contador
# aliado (por ejemplo, una recuperación de impuestos).
TIPOS = {
    "precio_compra": ("Precio distinto al pactado", "compras", "recuperable"),
    "descuento_volumen": ("Descuento por volumen no aplicado", "compras", "recuperable"),
    "pronto_pago": ("Descuento por pronto pago no tomado", "compras", "recuperable"),
    "pago_duplicado": ("Pago duplicado", "compras", "recuperable"),
    "casi_duplicada": ("Factura casi duplicada", "compras", "recuperable"),
    "venta_bajo_contrato": ("Venta por debajo del contrato", "ventas", "recuperable"),
    "despacho_sin_facturar": ("Despacho sin facturar", "ventas", "recuperable"),
    "cartera_riesgo": ("Cartera vencida sin gestión", "tesoreria", "en_riesgo"),
    "iva_mal_liquidado": ("IVA mal liquidado", "impuestos", "impuestos"),
    "impuestos": ("Recuperación de impuestos", "impuestos", "impuestos"),
    "manual": ("Otro hallazgo registrado a mano", "compras", "recuperable"),
}

# acción -> (estados de origen, estado de destino, roles que pueden hacerla)
ANALISTA, GERENTE = "analista", "gerente"
TRANSICIONES: dict[str, tuple[frozenset[str], str | None, frozenset[str]]] = {
    "validar": (frozenset({"detectado"}), "validado", frozenset({ANALISTA})),
    "presentar": (frozenset({"validado"}), "presentado", frozenset({ANALISTA})),
    "reclamar": (frozenset({"presentado"}), "reclamado", frozenset({ANALISTA, GERENTE})),
    "aceptar": (frozenset({"reclamado"}), "aceptado", frozenset({ANALISTA, GERENTE})),
    "cobrar": (frozenset({"aceptado"}), "cobrado", frozenset({ANALISTA})),
    "facturar_honorario": (frozenset({"cobrado"}), "honorario_facturado", frozenset({ANALISTA})),
    "descartar": (frozenset(ABIERTOS), "descartado", frozenset({ANALISTA})),
    "nota": (frozenset(ESTADOS), None, frozenset({ANALISTA, GERENTE, "lider"})),
}

MOTIVOS_DESCARTE = {
    "ya_recuperado": "Ya se había recuperado o compensado",
    "pactado_aparte": "Hay un otrosí o acuerdo que lo explica",
    "dato_incorrecto": "El dato del documento o del ERP está mal",
    "no_es_fuga": "La regla no aplica a este caso",
    "monto_menor": "No vale la pena reclamarlo",
    "relacion_comercial": "La gerencia decide no reclamarlo",
    "otro": "Otro (explicar en el comentario)",
}

TIPOS_RECUPERACION = ("dinero", "nota_credito", "descuento_en_pago")


def huella(tipo: str, referencia: str, nit: str | None = None) -> str:
    """Identidad estable de un hallazgo: la misma fuga encontrada en otra corrida no se duplica."""
    return hashlib.sha256(f"{tipo}|{nit or ''}|{referencia}".encode()).hexdigest()


def _evento(cx: Connection, hallazgo_id: int, evento: str, usuario: str, rol: str | None,
            antes: str | None = None, despues: str | None = None, motivo: str | None = None,
            detalle: str | None = None) -> None:
    cx.execute(insert(hallazgo_eventos).values(
        hallazgo_id=hallazgo_id, evento=evento, usuario=usuario, rol=rol, estado_antes=antes,
        estado_despues=despues, motivo=motivo, detalle=(detalle or "").strip() or None))


# --- Crear --------------------------------------------------------------------------------------
def registrar(motor: Engine, auditoria_id: int, tipo: str, referencia: str, monto: float,
              evidencia: list[dict], nit_tercero: str | None = None, contrato_id: int | None = None,
              propuesto_por: str = "regla", confianza: float | None = None,
              usuario: str = "sistema") -> tuple[int, bool]:
    """Guarda un hallazgo en estado `detectado` con su evidencia. Devuelve (id, es_nuevo).

    Si la misma fuga ya existe (misma huella) no se crea otra: se deja constancia de que la corrida volvió a
    encontrarla. El monto lo calcula una regla o el analista; Claude nunca crea hallazgos por su cuenta."""
    if tipo not in TIPOS:
        raise ValueError(f"Tipo de hallazgo desconocido: {tipo}")
    if monto is None or monto < 0:
        raise ValueError("El monto de un hallazgo no puede ser negativo.")
    if not evidencia:
        raise ValueError("Un hallazgo necesita al menos una evidencia.")
    if propuesto_por not in ("regla", "claude", "manual"):
        raise ValueError(f"Origen desconocido: {propuesto_por}")
    _, lado, categoria = TIPOS[tipo]
    h = huella(tipo, referencia, nit_tercero)
    with motor.begin() as cx:
        existente = cx.execute(select(hallazgos.c.id).where(hallazgos.c.huella == h)).scalar()
        if existente:
            _evento(cx, existente, "sistema", usuario, None, detalle=f"Encontrado de nuevo en la auditoría {auditoria_id}")
            return existente, False
        hid = cx.execute(insert(hallazgos).values(
            auditoria_id=auditoria_id, tipo=tipo, lado=lado, categoria=categoria, nit_tercero=nit_tercero,
            referencia=referencia, contrato_id=contrato_id, monto=float(monto), estado="detectado",
            propuesto_por=propuesto_por, confianza=confianza, huella=h)).inserted_primary_key[0]
        for ev in evidencia:
            cx.execute(insert(evidencias).values(hallazgo_id=hid, **ev))
        _evento(cx, hid, "detectar", usuario, None, despues="detectado")
    return hid, True


# --- Ver y cambiar de estado ---------------------------------------------------------------------
def registrar_vista(motor: Engine, hallazgo_id: int, usuario: str, rol: str) -> None:
    """La app lo llama cada vez que alguien abre la evidencia de un hallazgo."""
    with motor.begin() as cx:
        _evento(cx, hallazgo_id, "ver", usuario, rol)


def registrar_reclamo(motor: Engine, hallazgo_id: int, fecha: date, usuario: str, canal: str | None = None,
                      carta: str | None = None) -> int:
    with motor.begin() as cx:
        rid = cx.execute(insert(reclamos).values(hallazgo_id=hallazgo_id, fecha=fecha, canal=canal, carta=carta,
                                                 usuario=usuario)).inserted_primary_key[0]
        _evento(cx, hallazgo_id, "reclamo", usuario, None, detalle=f"Reclamo #{rid} por {canal or 'sin canal'}")
    return rid


def registrar_recuperacion(motor: Engine, hallazgo_id: int, tipo: str, valor: float, fecha: date, usuario: str,
                           soporte: str | None = None) -> int:
    """Dinero que entró, nota crédito recibida o descuento aplicado en un pago posterior."""
    if tipo not in TIPOS_RECUPERACION:
        raise ValueError(f"Tipo de recuperación desconocido: {tipo}")
    if valor is None or valor <= 0:
        raise ValueError("El valor recuperado debe ser mayor que cero.")
    with motor.begin() as cx:
        rid = cx.execute(insert(recuperaciones).values(hallazgo_id=hallazgo_id, tipo=tipo, valor=float(valor),
                                                       fecha=fecha, soporte=soporte, usuario=usuario)
                         ).inserted_primary_key[0]
        _evento(cx, hallazgo_id, "recuperacion", usuario, None, detalle=f"Recuperación #{rid} ({tipo})")
    return rid


def cambiar_estado(motor: Engine, hallazgo_id: int, accion: str, usuario: str, rol: str,
                   motivo: str | None = None, detalle: str | None = None) -> str:
    """Aplica una acción del ciclo de vida y devuelve el estado nuevo. Lanza ValueError si no se puede."""
    if accion not in TRANSICIONES:
        raise ValueError(f"Acción desconocida: {accion}")
    desde, hacia, roles = TRANSICIONES[accion]
    if rol not in roles:
        raise ValueError(f"El rol {rol} no puede '{accion}' un hallazgo.")
    if accion == "descartar":
        if motivo not in MOTIVOS_DESCARTE:
            raise ValueError("Para descartar hay que elegir un motivo de la lista.")
        if motivo == "otro" and not (detalle and detalle.strip()):
            raise ValueError("Con el motivo 'otro' hace falta un comentario.")
    elif motivo:
        raise ValueError("Solo el descarte lleva motivo.")
    if accion == "nota" and not (detalle and detalle.strip()):
        raise ValueError("La nota está vacía.")
    with motor.begin() as cx:
        estado = cx.execute(select(hallazgos.c.estado).where(hallazgos.c.id == hallazgo_id)).scalar()
        if estado is None:
            raise ValueError(f"No existe el hallazgo #{hallazgo_id}.")
        if estado not in desde:
            raise ValueError(f"No se puede '{accion}' un hallazgo en estado '{estado}'.")
        if accion == "validar" and not _vio_evidencia(cx, hallazgo_id, usuario):
            raise ValueError("Antes de validar hay que abrir la evidencia del hallazgo.")
        if accion == "reclamar" and not _cuenta(cx, reclamos, hallazgo_id):
            raise ValueError("Antes de marcarlo reclamado hay que registrar el reclamo.")
        if accion == "cobrar" and not _cuenta(cx, recuperaciones, hallazgo_id):
            raise ValueError("Para marcarlo cobrado hay que registrar lo recuperado.")
        _evento(cx, hallazgo_id, accion, usuario, rol, estado, hacia or estado, motivo, detalle)
        if hacia:
            cx.execute(update(hallazgos).where(hallazgos.c.id == hallazgo_id).values(
                estado=hacia, motivo_descarte=motivo if accion == "descartar" else hallazgos.c.motivo_descarte,
                actualizado_en=ahora()))
            return hacia
        return estado


def _vio_evidencia(cx: Connection, hallazgo_id: int, usuario: str) -> bool:
    return bool(cx.execute(select(func.count()).select_from(hallazgo_eventos).where(
        hallazgo_eventos.c.hallazgo_id == hallazgo_id, hallazgo_eventos.c.evento == "ver",
        hallazgo_eventos.c.usuario == usuario)).scalar())


def _cuenta(cx: Connection, tabla, hallazgo_id: int) -> int:
    return cx.execute(select(func.count()).select_from(tabla).where(tabla.c.hallazgo_id == hallazgo_id)).scalar()


# --- Consultas ----------------------------------------------------------------------------------
def detalle(motor: Engine, hallazgo_id: int) -> dict | None:
    with motor.connect() as cx:
        h = cx.execute(select(hallazgos).where(hallazgos.c.id == hallazgo_id)).mappings().first()
        if not h:
            return None
        hijos = {
            nombre: [dict(r) for r in cx.execute(select(t).where(t.c.hallazgo_id == hallazgo_id)
                                                  .order_by(t.c.id)).mappings()]
            for nombre, t in (("evidencias", evidencias), ("eventos", hallazgo_eventos),
                              ("reclamos", reclamos), ("recuperaciones", recuperaciones))
        }
    return {**dict(h), **hijos}


def totales(motor: Engine, auditoria_id: int | None = None) -> dict[str, float]:
    """Monto por categoría, sin descartados. La cartera en riesgo nunca se suma al recuperable."""
    q = (select(hallazgos.c.categoria, func.sum(hallazgos.c.monto))
         .where(hallazgos.c.estado != "descartado").group_by(hallazgos.c.categoria))
    if auditoria_id is not None:
        q = q.where(hallazgos.c.auditoria_id == auditoria_id)
    with motor.connect() as cx:
        filas = dict(cx.execute(q).all())
    return {c: float(filas.get(c) or 0.0) for c in ("recuperable", "en_riesgo", "impuestos")}
