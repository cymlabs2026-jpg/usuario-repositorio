"""Seudónimos para todo lo que sale hacia Claude (Ley 1581: C&M LABS es encargado del tratamiento).

Los nombres y NIT de los terceros y de la empresa se cambian por alias estables ("Tercero-3f9a1c", "LA EMPRESA").
Los NIT conocidos se reconocen con o sin puntos y dígito de verificación. Un número que no está en el directorio
recibe un alias nuevo cuando va precedido de "NIT", "C.C.", "cédula" o "identificado con" (por ejemplo, la
contraparte de un contrato nuevo o la cédula del representante legal). Los demás números (precios, cantidades) no
se tocan. Lo que
vuelve de Claude se traduce de nuevo a los datos reales antes de guardarlo.

Las razones sociales que terminan en S.A.S., S.A., LTDA. o S. en C. también se ocultan aunque no estén en el
directorio; si van seguidas de su NIT, ambas quedan con el mismo alias.

Límite conocido: el nombre de una persona que no está en el directorio (un firmante) no se puede reconocer con
certeza y puede salir tal cual. Las páginas escaneadas van como imagen y no se pueden seudonimizar.
"""
from __future__ import annotations

import hashlib
import re

from sqlalchemy import select
from sqlalchemy.engine import Engine

from ..ontologia import obtener_empresa
from ..tablas import terceros

ALIAS = re.compile(r"Tercero-[0-9a-f]{6}")
EMPRESA = "LA EMPRESA"
# Cualquier número de 6 a 10 dígitos, con o sin puntos de miles y dígito de verificación.
NUMERO = re.compile(r"(?<![\w.,$])\d{1,3}(?:\.?\d{3}){1,3}(?:\s?-\s?\d)?(?!\d|[.,]\d)")
# Palabras que anuncian una identificación: el número que sigue se oculta aunque no esté en el directorio.
ANUNCIO = re.compile(r"(?i)(?:\bnit|\bc\.\s?c\.?|\bcc\b|c[eé]dula(?:\s+de\s+ciudadan[ií]a)?|identificad[oa]\s+con"
                     r"|documento(?:\s+de\s+identidad)?)\s*(?:no\.?|n[°º.]|n[uú]mero)?\s*[:.]?\s*$")
_PALABRA = r"(?:[A-ZÁÉÍÓÚÑ0-9][\wÁÉÍÓÚÑáéíóúñ&'\-]*\.?|de|del|la|las|los|y|e)"
RAZON_SOCIAL = re.compile(rf"(?<![\w-])((?:{_PALABRA}\s+){{1,8}}"
                          r"(?:S\.\s?A\.\s?S\.?|S\.?A\.?S\b|S\.\s?A\.?|SA\b|LTDA\.?|S\.\s?EN\s?C\.?|E\.\s?U\.?))")
CON_NIT = re.compile(r"^\s*,?\s*\(?\s*(?:identificad[ao]\s+con\s+)?NIT\.?\s*(?:No\.?\s*)?:?\s*"
                     r"(\d{1,3}(?:\.?\d{3}){1,3}(?:\s?-\s?\d)?)", re.IGNORECASE)
INICIO_COMUN = {"entre", "y", "e", "el", "la", "los", "las", "de", "del", "por", "con", "a", "señores", "senores",
                "contratante", "contratista", "proveedor", "cliente", "vendedor", "comprador", "sociedad", "empresa",
                "razon", "razón", "social"}


def _limpiar_razon(nombre: str) -> str:
    palabras = nombre.split()
    while len(palabras) > 2 and palabras[0].lower().strip(":,") in INICIO_COMUN:
        palabras.pop(0)
    return " ".join(palabras)


def _solo_digitos(t: str) -> str:
    return re.sub(r"\D", "", t.split("-")[0])


class Seudonimos:
    def __init__(self, directorio: dict[str, str], nit_empresa: str | None = None, nombre_empresa: str | None = None,
                 activo: bool = True):
        """directorio: nit -> nombre de cada tercero."""
        self.activo = activo
        self.alias_de: dict[str, str] = {}     # texto real (en minúsculas) -> alias
        self.real_de: dict[str, str] = {}      # alias -> nombre real (o NIT si no hay nombre)
        self.nit_de: dict[str, str] = {}       # alias -> NIT real
        for nit, nombre in directorio.items():
            self._agregar(nit, nombre)
        if nit_empresa:
            self.alias_de[nit_empresa.lower()] = EMPRESA
            if nombre_empresa:
                self.alias_de[nombre_empresa.lower()] = EMPRESA
            self.real_de[EMPRESA], self.nit_de[EMPRESA] = nombre_empresa or nit_empresa, nit_empresa
        self._compilar()

    def _agregar(self, nit: str, nombre: str | None) -> str:
        alias = "Tercero-" + hashlib.sha256(nit.encode()).hexdigest()[:6]
        self.alias_de[nit.lower()] = alias
        if nombre and len(nombre) >= 3 and nombre != nit:
            self.alias_de[nombre.lower()] = alias
        self.real_de[alias], self.nit_de[alias] = nombre or nit, nit
        return alias

    def _compilar(self) -> None:
        claves = sorted((k for k in self.alias_de if not k.isdigit()), key=len, reverse=True)
        self._patron = re.compile("|".join(rf"(?<!\w){re.escape(k)}(?!\w)" for k in claves),
                                  re.IGNORECASE) if claves else None

    def ocultar(self, texto: str | None) -> str:
        if texto is None or not self.activo:
            return texto or ""
        self._aprender_razones(texto)
        if self._patron:
            texto = self._patron.sub(lambda m: self.alias_de[m.group(0).lower()], texto)

        def _numero(m: re.Match) -> str:
            nit = _solo_digitos(m.group(0))
            if nit in self.alias_de:
                return self.alias_de[nit]
            if ANUNCIO.search(texto[max(0, m.start() - 40):m.start()]):
                alias = self._agregar(nit, None)
                return alias
            return m.group(0)
        return NUMERO.sub(_numero, texto)

    def _aprender_razones(self, texto: str) -> None:
        """Agrega al directorio las razones sociales del texto que no conoce (con su NIT si lo trae)."""
        nuevas = False
        for m in RAZON_SOCIAL.finditer(texto):
            nombre = _limpiar_razon(m.group(1))
            clave = nombre.lower()
            nit_m = CON_NIT.match(texto[m.end():m.end() + 60])
            nit = _solo_digitos(nit_m.group(1)) if nit_m else None
            if clave in self.alias_de:
                if nit and nit not in self.alias_de:
                    alias = self.alias_de[clave]
                    self.alias_de[nit] = alias
                continue
            if nit and nit in self.alias_de:
                self.alias_de[clave] = self.alias_de[nit]
                if self.real_de.get(self.alias_de[nit]) == nit:
                    self.real_de[self.alias_de[nit]] = nombre
            elif nit:
                self._agregar(nit, nombre)
            else:
                alias = "Tercero-" + hashlib.sha256(clave.encode()).hexdigest()[:6]
                self.alias_de[clave], self.real_de[alias], self.nit_de[alias] = alias, nombre, nombre
            nuevas = True
        if nuevas:
            self._compilar()

    def mostrar(self, texto: str | None) -> str:
        if texto is None or not self.activo:
            return texto or ""
        texto = ALIAS.sub(lambda m: self.real_de.get(m.group(0), m.group(0)), texto)
        return texto.replace(EMPRESA, self.real_de.get(EMPRESA, EMPRESA))

    def nit_real(self, texto: str) -> str:
        return self.nit_de.get((texto or "").strip(), texto)

    def nombre_real(self, texto: str) -> str:
        return self.real_de.get((texto or "").strip(), self.mostrar(texto))


def desde_base(motor: Engine, activo: bool = True) -> Seudonimos:
    with motor.connect() as cx:
        directorio = {r.nit: r.nombre for r in cx.execute(select(terceros.c.nit, terceros.c.nombre))}
    emp = obtener_empresa(motor) or {}
    return Seudonimos(directorio, emp.get("nit"), emp.get("nombre"), activo)
