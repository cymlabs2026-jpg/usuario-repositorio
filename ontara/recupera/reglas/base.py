"""Lo común a las reglas: el hallazgo propuesto y la forma de citar la evidencia."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class HallazgoPropuesto:
    tipo: str                       # clave de hallazgos.TIPOS
    referencia: str                 # factura, remisión o período
    monto: float                    # calculado aquí, nunca por Claude
    nit: str | None
    resumen: str                    # una línea para la bandeja del analista
    evidencia: list[dict] = field(default_factory=list)
    contrato_id: int | None = None
    requiere_decision: bool = False  # casos dudosos: los decide Claude (paso 5) y siempre el analista
    confianza: float | None = None   # la que da Claude Opus al revisarlo; None si no pasó por Claude


def ev_factura(fila, descripcion: str | None = None) -> dict:
    return {"tipo": "factura", "descripcion": descripcion or f"Factura {fila['numero']} del {fila['fecha_emision']}",
            "tabla": "facturas_fe", "fila_id": int(fila["id"]),
            "archivo_id": None if _vacio(fila.get("archivo_id")) else int(fila["archivo_id"])}


def ev_linea(fila, descripcion: str) -> dict:
    return {"tipo": "linea", "descripcion": descripcion, "tabla": "lineas_fe", "fila_id": int(fila["id"]),
            "ubicacion": fila.get("ubicacion")}


def ev_tabla(tipo: str, tabla: str, fila, descripcion: str) -> dict:
    return {"tipo": tipo, "descripcion": descripcion, "tabla": tabla, "fila_id": int(fila["id"]),
            "archivo_id": None if _vacio(fila.get("archivo_id")) else int(fila["archivo_id"]),
            "ubicacion": fila.get("ubicacion")}


def ev_clausula(termino: dict | None, item: dict | None = None, descripcion: str | None = None) -> dict:
    clausula = (termino or {}).get("clausula") or (item or {}).get("clausula")
    texto = (termino or {}).get("texto_clausula")
    return {"tipo": "clausula", "descripcion": descripcion or texto or f"Cláusula {clausula}",
            "termino_id": (termino or {}).get("id"),
            "archivo_id": (termino or {}).get("archivo_id") or (item or {}).get("archivo_id"),
            "ubicacion": f"cláusula {clausula}" if clausula else None}


def ev_calculo(formula: str, valores: dict, resultado: float) -> dict:
    return {"tipo": "calculo", "descripcion": formula,
            "calculo": {"formula": formula, "valores": {k: _nativo(v) for k, v in valores.items()},
                        "resultado": round(float(resultado))}}


def _nativo(v):
    """Tipos de numpy y fechas a tipos que se pueden guardar como JSON."""
    if isinstance(v, bool) or v is None or isinstance(v, str):
        return v
    if hasattr(v, "item"):
        v = v.item()
    if isinstance(v, (int, float)):
        return v
    return str(v)


def pesos(x: float) -> str:
    return "$" + f"{x:,.0f}".replace(",", ".")


def _vacio(v) -> bool:
    return v is None or (isinstance(v, float) and v != v)
