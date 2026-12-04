"""Configuración de Claude para Recupera: reglas/recupera_claude.yaml (o la ruta en ONTARA_RECUPERA_CLAUDE)."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import yaml

from ...config import DIR_REGLAS


@lru_cache(maxsize=4)
def _leer(ruta: str) -> dict:
    with open(ruta, encoding="utf-8") as f:
        return yaml.safe_load(f)


def cargar() -> dict:
    return _leer(os.environ.get("ONTARA_RECUPERA_CLAUDE", str(Path(DIR_REGLAS) / "recupera_claude.yaml")))


def etapa(conf: dict, nombre: str) -> dict:
    e = dict(conf["etapas"][nombre])
    e["modelo_id"] = conf["modelos"][e["modelo"]]
    return e
