"""Festivos de Colombia (Ley 51 de 1983, "ley Emiliani") para contar días hábiles.

- Fijos: 1 de enero, 1 de mayo, 20 de julio, 7 de agosto, 8 y 25 de diciembre.
- Trasladables al lunes siguiente: Reyes (6 ene), San José (19 mar), San Pedro y San Pablo (29 jun),
  Asunción (15 ago), Día de la Raza (12 oct), Todos los Santos (1 nov), Independencia de Cartagena (11 nov).
- Según la Pascua: Jueves y Viernes Santo; Ascensión (+43 días), Corpus Christi (+64) y Sagrado Corazón (+71),
  que ya caen en lunes.
"""
from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache

import numpy as np


def pascua(anio: int) -> date:
    """Domingo de Pascua (algoritmo anónimo gregoriano)."""
    a, b, c = anio % 19, anio // 100, anio % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_) // 451
    mes = (h + l_ - 7 * m + 114) // 31
    dia = (h + l_ - 7 * m + 114) % 31 + 1
    return date(anio, mes, dia)


def _lunes_siguiente(d: date) -> date:
    return d + timedelta(days=(7 - d.weekday()) % 7)


@lru_cache(maxsize=64)
def festivos(anio: int) -> tuple[date, ...]:
    fijos = [date(anio, m, d) for m, d in ((1, 1), (5, 1), (7, 20), (8, 7), (12, 8), (12, 25))]
    trasladables = [_lunes_siguiente(date(anio, m, d))
                    for m, d in ((1, 6), (3, 19), (6, 29), (8, 15), (10, 12), (11, 1), (11, 11))]
    p = pascua(anio)
    religiosos = [p - timedelta(days=3), p - timedelta(days=2),
                  p + timedelta(days=43), p + timedelta(days=64), p + timedelta(days=71)]
    return tuple(sorted(set(fijos + trasladables + religiosos)))


def sumar_dias_habiles(desde: date, dias: int) -> date:
    """Fecha `dias` hábiles después de `desde` (lunes a viernes, sin festivos). Si `desde` no es hábil, se cuenta
    desde el siguiente día hábil."""
    feriados = [np.datetime64(f) for y in (desde.year, desde.year + 1) for f in festivos(y)]
    return np.busday_offset(np.datetime64(desde), dias, roll="forward", holidays=feriados).astype(object)
