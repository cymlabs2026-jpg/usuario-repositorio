"""Capa 3 de Recupera: corre una auditoría sobre lo que ya se cargó.

    clasificar líneas (reglas, luego Claude Haiku) -> contexto -> 9 reglas -> casos dudosos (Claude Opus)
    -> hallazgos en estado `detectado` -> explicación (Claude Sonnet) -> resumen ejecutivo (Claude Opus)

`ejecutar` funciona sin Claude (los dudosos se registran y los decide el analista). `auditar` agrega las etapas de
Claude. En ningún caso Claude crea un hallazgo ni fija su monto: eso lo hacen las reglas, y el analista confirma.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Callable

from sqlalchemy import select, update
from sqlalchemy.engine import Engine

from .. import reglas as reglas_ontara
from . import clasificacion, contexto, hallazgos
from .ontologia import guardar_tercero
from .reglas import REGLAS, HallazgoPropuesto
from .tablas import auditorias

PAQUETE = "recupera"
Decisor = Callable[[list[HallazgoPropuesto]], list[HallazgoPropuesto]]


def detectar(motor: Engine, auditoria_id: int, parametros: dict | None = None) -> list[HallazgoPropuesto]:
    """Corre las reglas y devuelve los hallazgos propuestos, sin guardarlos."""
    if parametros is None:
        parametros = reglas_ontara.regla_activa(motor, PAQUETE)["parametros"]
    clasificacion.clasificar_sin_claude(motor)
    ctx = contexto.cargar(motor, auditoria_id, parametros)
    propuestos: list[HallazgoPropuesto] = []
    for regla in REGLAS.values():
        propuestos += regla(ctx)
    return propuestos


def ejecutar(motor: Engine, auditoria_id: int, decidir: Decisor | None = None, usuario: str = "sistema") -> dict:
    """Detecta y registra los hallazgos de una auditoría. Devuelve el resumen por tipo y categoría.

    `decidir` recibe los casos dudosos de las reglas y los de monto alto (parámetro `monto_revision_opus_cop`);
    solo puede quitar los dudosos."""
    regla = reglas_ontara.regla_activa(motor, PAQUETE)
    p = regla["parametros"]
    with motor.begin() as cx:
        cx.execute(update(auditorias).where(auditorias.c.id == auditoria_id).values(regla_version_id=regla["id"]))
    propuestos = detectar(motor, auditoria_id, p)
    alto = float(p.get("monto_revision_opus_cop") or float("inf"))
    revisar = [h for h in propuestos if h.requiere_decision or h.monto >= alto]
    dudosos = sum(1 for h in revisar if h.requiere_decision)
    if decidir and revisar:
        devueltos = decidir(revisar)
        ids_devueltos = {id(h) for h in devueltos}
        # El decisor solo puede quitar casos dudosos: un caso de monto alto que no devuelva se conserva.
        perdidos = [h for h in revisar if not h.requiere_decision and id(h) not in ids_devueltos]
        propuestos = [h for h in propuestos if not (h.requiere_decision or h.monto >= alto)] + devueltos + perdidos
    nuevos, ids = 0, []
    for h in propuestos:
        if h.nit:
            guardar_tercero(motor, h.nit, "")
        evidencia = [{"descripcion": h.resumen, "tipo": "resumen"}] + h.evidencia
        hid, es_nuevo = hallazgos.registrar(motor, auditoria_id, h.tipo, h.referencia, h.monto, evidencia,
                                            nit_tercero=h.nit, contrato_id=h.contrato_id, propuesto_por="regla",
                                            confianza=h.confianza, usuario=usuario)
        nuevos += es_nuevo
        ids.append(hid)
    por_tipo = Counter(h.tipo for h in propuestos)
    return {"hallazgos": len(propuestos), "nuevos": nuevos, "por_tipo": dict(por_tipo), "ids": ids,
            "totales": hallazgos.totales(motor, auditoria_id), "dudosos": dudosos, "revisados": len(revisar)}


def auditar(motor: Engine, auditoria_id: int, cliente=None, usuario: str = "sistema") -> dict:
    """Auditoría completa con Claude. Las auditorías históricas usan la Batch API.

    Si se alcanza el tope de costo, la auditoría queda `pausada` y se devuelve lo hecho hasta ese punto; correrla
    de nuevo (con un tope mayor) continúa sin duplicar hallazgos ni volver a pagar lo ya hecho."""
    from .claude import etapas
    from .claude.cliente import ClienteClaude, TopeAlcanzado, uso_por_etapa
    cliente = cliente or ClienteClaude(motor, auditoria_id)
    with motor.connect() as cx:
        modo = cx.execute(select(auditorias.c.modo).where(auditorias.c.id == auditoria_id)).scalar_one()
    with motor.begin() as cx:
        cx.execute(update(auditorias).where(auditorias.c.id == auditoria_id).values(estado="en_curso"))
    usar_batch = modo == "historico"
    p = reglas_ontara.regla_activa(motor, PAQUETE)["parametros"]
    res: dict = {"etapas": {}}
    decisor = etapas.Decisor(motor, cliente)
    try:
        res["etapas"]["clasificar_reglas"] = clasificacion.clasificar_sin_claude(motor)
        res["etapas"]["clasificar_lineas"] = etapas.clasificar_lineas(
            motor, cliente, usar_batch, float(p.get("confianza_minima_clasificacion", 0.7)))
        res.update(ejecutar(motor, auditoria_id, decidir=decisor, usuario=usuario))
        res["descartados_por_claude"] = decisor.descartados
        res["etapas"]["explicar_hallazgo"] = etapas.explicar_hallazgos(motor, cliente, res["ids"], usar_batch)
        res["resumen"] = etapas.resumen_ejecutivo(motor, cliente, auditoria_id, res["ids"], decisor.descartados)
        estado = "terminada"
    except TopeAlcanzado as e:
        res["pausada"] = str(e)
        estado = "pausada"
    with motor.begin() as cx:
        cx.execute(update(auditorias).where(auditorias.c.id == auditoria_id).values(
            estado=estado, terminada_en=datetime.now(timezone.utc).replace(tzinfo=None) if estado == "terminada"
            else None))
    res["estado"] = estado
    res["uso"] = uso_por_etapa(motor, auditoria_id)
    if "totales" not in res:
        res["totales"] = hallazgos.totales(motor, auditoria_id)
    return res
