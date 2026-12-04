"""Capa 3 de Recupera: corre una auditoría sobre lo que ya se cargó.

    clasificar líneas -> contexto -> 8 reglas -> (decidir dudosos) -> hallazgos en estado `detectado`

Paso 4: sin Claude. `decidir` es el punto donde el paso 5 conecta a Claude Opus para los casos dudosos; sin él,
los candidatos dudosos se registran igual y los decide el analista. En ningún caso Claude crea un hallazgo ni fija
su monto: eso lo hacen las reglas.
"""
from __future__ import annotations

from collections import Counter
from typing import Callable

from sqlalchemy import update
from sqlalchemy.engine import Engine

from .. import reglas as reglas_ontara
from . import clasificacion, contexto, hallazgos
from .ontologia import guardar_tercero
from .reglas import REGLAS, HallazgoPropuesto
from .tablas import auditorias

PAQUETE = "recupera"
Decisor = Callable[[list[HallazgoPropuesto]], list[HallazgoPropuesto]]


def detectar(motor: Engine, auditoria_id: int, parametros: dict | None = None) -> list[HallazgoPropuesto]:
    """Corre las 8 reglas y devuelve los hallazgos propuestos, sin guardarlos."""
    if parametros is None:
        parametros = reglas_ontara.regla_activa(motor, PAQUETE)["parametros"]
    clasificacion.clasificar_sin_claude(motor)
    ctx = contexto.cargar(motor, auditoria_id, parametros)
    propuestos: list[HallazgoPropuesto] = []
    for regla in REGLAS.values():
        propuestos += regla(ctx)
    return propuestos


def ejecutar(motor: Engine, auditoria_id: int, decidir: Decisor | None = None, usuario: str = "sistema") -> dict:
    """Detecta y registra los hallazgos de una auditoría. Devuelve el resumen por tipo y categoría."""
    regla = reglas_ontara.regla_activa(motor, PAQUETE)
    with motor.begin() as cx:
        cx.execute(update(auditorias).where(auditorias.c.id == auditoria_id).values(regla_version_id=regla["id"]))
    propuestos = detectar(motor, auditoria_id, regla["parametros"])
    dudosos = [h for h in propuestos if h.requiere_decision]
    if decidir and dudosos:
        confirmados = decidir(dudosos)
        propuestos = [h for h in propuestos if not h.requiere_decision] + confirmados
    nuevos = 0
    for h in propuestos:
        if h.nit:
            guardar_tercero(motor, h.nit, "")
        evidencia = [{"descripcion": h.resumen, "tipo": "resumen"}] + h.evidencia
        _, es_nuevo = hallazgos.registrar(motor, auditoria_id, h.tipo, h.referencia, h.monto, evidencia,
                                          nit_tercero=h.nit, contrato_id=h.contrato_id,
                                          propuesto_por="regla", usuario=usuario)
        nuevos += es_nuevo
    por_tipo = Counter(h.tipo for h in propuestos)
    return {"hallazgos": len(propuestos), "nuevos": nuevos, "por_tipo": dict(por_tipo),
            "totales": hallazgos.totales(motor, auditoria_id), "dudosos": len(dudosos)}
