"""Capa 2 de Recupera: operaciones básicas sobre la ontología (empresa, terceros, auditorías).

Los conectores del paso 3 usan estas funciones para normalizar lo que leen.
"""
from __future__ import annotations

import re
from datetime import date

from sqlalchemy import insert, select, update
from sqlalchemy.engine import Engine

from ..db import ahora, clientes
from .tablas import auditorias, empresa, terceros


def normalizar_numero(numero: str) -> str:
    """'man-1031 ' -> 'MAN1031'. Sirve para cruzar pagos y facturas que escriben el número distinto."""
    return re.sub(r"[^A-Z0-9]", "", str(numero or "").upper())


# --- Empresa --------------------------------------------------------------------------------------
def fijar_empresa(motor: Engine, nit: str, nombre: str, tarifas: dict | None = None,
                  contrato_firmado_en: date | None = None) -> None:
    """Crea o actualiza la única fila de `empresa` (un despliegue = una empresa)."""
    valores = dict(nit=nit, nombre=nombre, tarifas=tarifas or {}, contrato_firmado_en=contrato_firmado_en,
                   actualizada_en=ahora())
    with motor.begin() as cx:
        if cx.execute(select(empresa.c.id).where(empresa.c.id == 1)).scalar():
            cx.execute(update(empresa).where(empresa.c.id == 1).values(**valores))
        else:
            cx.execute(insert(empresa).values(id=1, **valores))


def obtener_empresa(motor: Engine) -> dict | None:
    with motor.connect() as cx:
        fila = cx.execute(select(empresa).where(empresa.c.id == 1)).mappings().first()
    return dict(fila) if fila else None


# --- Terceros -------------------------------------------------------------------------------------
def guardar_tercero(motor: Engine, nit: str, nombre: str, es_cliente: bool = False,
                    es_proveedor: bool = False) -> None:
    """Crea o actualiza un tercero. Los roles se acumulan: un proveedor que también compra queda con ambos."""
    with motor.begin() as cx:
        previo = cx.execute(select(terceros).where(terceros.c.nit == nit)).mappings().first()
        if previo:
            cx.execute(update(terceros).where(terceros.c.nit == nit).values(
                nombre=nombre or previo["nombre"], es_cliente=previo["es_cliente"] or es_cliente,
                es_proveedor=previo["es_proveedor"] or es_proveedor, actualizado_en=ahora()))
        else:
            cx.execute(insert(terceros).values(nit=nit, nombre=nombre or nit, es_cliente=es_cliente,
                                               es_proveedor=es_proveedor))


def sincronizar_desde_clientes(motor: Engine) -> int:
    """Copia a `terceros` los clientes que ya cargó Cartera (sin tocar la tabla `clientes`)."""
    with motor.connect() as cx:
        filas = cx.execute(select(clientes.c.nit, clientes.c.nombre)).all()
    for nit, nombre in filas:
        guardar_tercero(motor, nit, nombre, es_cliente=True)
    return len(filas)


# --- Auditorías -----------------------------------------------------------------------------------
def crear_auditoria(motor: Engine, periodo_desde: date, periodo_hasta: date, fecha_corte: date,
                    modo: str = "historico", tope_costo_usd: float | None = None, usuario: str | None = None,
                    regla_version_id: int | None = None) -> int:
    if periodo_desde > periodo_hasta:
        raise ValueError("El período empieza después de terminar.")
    if fecha_corte < periodo_hasta:
        raise ValueError("La fecha de corte no puede ser anterior al final del período.")
    if modo not in ("historico", "mensual"):
        raise ValueError(f"Modo desconocido: {modo}")
    with motor.begin() as cx:
        return cx.execute(insert(auditorias).values(
            periodo_desde=periodo_desde, periodo_hasta=periodo_hasta, fecha_corte=fecha_corte, modo=modo,
            tope_costo_usd=tope_costo_usd, creada_por=usuario, regla_version_id=regla_version_id)
        ).inserted_primary_key[0]
