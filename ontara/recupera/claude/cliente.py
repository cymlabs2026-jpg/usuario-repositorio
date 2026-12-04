"""Cliente de Claude para Recupera: todo lo que sale hacia la API pasa por aquí.

Cada solicitud:
1. Cuenta los tokens con `count_tokens` y estima el costo antes de enviar.
2. Revisa el tope de costo de la auditoría: si se pasaría, pausa la auditoría y levanta `TopeAlcanzado`.
3. Pide salida estructurada (JSON Schema). Las instrucciones fijas van en `system` con `cache_control`, para que
   las solicitudes siguientes lean el prefijo de la caché.
4. Valida la respuesta (además del esquema, las reglas de cada etapa). Si falla, reintenta una vez diciendo qué
   falló; si vuelve a fallar, devuelve `None` y la etapa deja el caso para revisión humana.
5. Registra en `uso_claude` los tokens reales (entrada, salida, caché) y el costo en USD y COP, y suma el costo a
   la auditoría.

`pedir_lote` hace lo mismo con la Batch API (auditorías históricas, 50 % más barato).

Los registros del log no llevan datos personales ni montos: solo etapa, modelo, tokens y resultado.
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any, Callable

from sqlalchemy import insert, select, update
from sqlalchemy.engine import Engine

from ..tablas import auditorias, uso_claude
from . import config as conf_claude

log = logging.getLogger("ontara.recupera.claude")
Validador = Callable[[dict], list[str]]
BETA_RESPALDO = "server-side-fallback-2026-07-01"


class TopeAlcanzado(RuntimeError):
    """El costo de la auditoría llegaría al tope. La auditoría queda pausada."""


class ClienteClaude:
    def __init__(self, motor: Engine, auditoria_id: int | None = None, api: Any = None, conf: dict | None = None,
                 dormir: Callable[[float], None] | None = None):
        self.motor = motor
        self.auditoria_id = auditoria_id
        self.conf = conf or conf_claude.cargar()
        self._api = api
        self.dormir = dormir or time.sleep

    # --- API ----------------------------------------------------------------------------------------------
    @property
    def api(self):
        if self._api is None:
            import anthropic
            self._api = anthropic.Anthropic()   # ANTHROPIC_API_KEY desde Secret Manager; nunca en el código
        return self._api

    def etapa(self, nombre: str) -> dict:
        return conf_claude.etapa(self.conf, nombre)

    def parametros(self, etapa: str, system: str, contenido: str | list, esquema: dict,
                   contexto_fijo: str | None = None) -> dict:
        """Parámetros de `messages.create`. `system` (instrucciones) y `contexto_fijo` (por ejemplo, un catálogo
        que se repite entre lotes) son estables y quedan en la caché; lo que cambia va en el mensaje."""
        e = self.etapa(etapa)
        bloques = [{"type": "text", "text": system}]
        if contexto_fijo:
            bloques.append({"type": "text", "text": contexto_fijo})
        bloques[-1]["cache_control"] = {"type": "ephemeral"}
        return {"model": e["modelo_id"], "max_tokens": int(e["max_tokens"]), "system": bloques,
                "messages": [{"role": "user", "content": contenido}],
                "output_config": {"effort": e["esfuerzo"], "format": {"type": "json_schema", "schema": esquema}}}

    def contar(self, params: dict) -> int:
        r = self.api.messages.count_tokens(model=params["model"], system=params["system"],
                                           messages=params["messages"], output_config=params["output_config"])
        return int(r.input_tokens)

    def _enviar(self, params: dict):
        modelo = params["model"]
        if self.conf.get("respaldo_servidor") and modelo != self.conf["modelos"]["rapido"]:
            return self.api.beta.messages.create(**params, betas=[BETA_RESPALDO], fallbacks="default")
        return self.api.messages.create(**params)

    # --- Costos -------------------------------------------------------------------------------------------
    def _precio(self, modelo: str) -> dict:
        precios = self.conf["precios_usd_mtok"]
        if modelo in precios:
            return precios[modelo]
        # Modelo de respaldo que no está en la tabla: se cobra con el precio más alto, para no subestimar.
        return max(precios.values(), key=lambda p: p["entrada"])

    def costo_usd(self, modelo: str, entrada: int, salida: int, cache_escritura: int = 0, cache_lectura: int = 0,
                  en_batch: bool = False) -> float:
        p = self._precio(modelo)
        usd = (entrada * p["entrada"] + salida * p["salida"] + cache_escritura * p["cache_escritura"]
               + cache_lectura * p["cache_lectura"]) / 1_000_000
        return usd * (float(self.conf["descuento_batch"]) if en_batch else 1.0)

    def estimar_usd(self, etapa: str, tokens_entrada: int, solicitudes: int = 1, en_batch: bool = False) -> float:
        e = self.etapa(etapa)
        return self.costo_usd(e["modelo_id"], tokens_entrada, int(e["salida_estimada"]) * solicitudes,
                              en_batch=en_batch)

    def _revisar_tope(self, adicional_usd: float) -> None:
        if self.auditoria_id is None:
            return
        with self.motor.connect() as cx:
            aud = cx.execute(select(auditorias.c.costo_usd, auditorias.c.tope_costo_usd)
                             .where(auditorias.c.id == self.auditoria_id)).one()
        tope = aud.tope_costo_usd if aud.tope_costo_usd is not None else self.conf.get("tope_costo_usd")
        if tope is not None and float(aud.costo_usd or 0) + adicional_usd > float(tope):
            with self.motor.begin() as cx:
                cx.execute(update(auditorias).where(auditorias.c.id == self.auditoria_id).values(estado="pausada"))
            log.warning("Auditoría %s pausada: tope de costo alcanzado", self.auditoria_id)
            raise TopeAlcanzado(
                f"La auditoría llegaría a USD {float(aud.costo_usd or 0) + adicional_usd:.2f} y el tope es "
                f"USD {float(tope):.2f}. Quedó pausada: sube el tope para continuar.")

    def _registrar(self, etapa: str, msg, resultado: str, tokens_estimados: int | None, en_batch: bool,
                   lote_id: str | None) -> float:
        u = getattr(msg, "usage", None)
        entrada = int(getattr(u, "input_tokens", 0) or 0)
        salida = int(getattr(u, "output_tokens", 0) or 0)
        cw = int(getattr(u, "cache_creation_input_tokens", 0) or 0)
        cr = int(getattr(u, "cache_read_input_tokens", 0) or 0)
        modelo = getattr(msg, "model", None) or self.etapa(etapa)["modelo_id"]
        usd = self.costo_usd(modelo, entrada, salida, cw, cr, en_batch)
        with self.motor.begin() as cx:
            cx.execute(insert(uso_claude).values(
                auditoria_id=self.auditoria_id, etapa=etapa, modelo=modelo, lote_id=lote_id, en_batch=en_batch,
                tokens_estimados=tokens_estimados, tokens_entrada=entrada, tokens_salida=salida,
                tokens_cache_escritura=cw, tokens_cache_lectura=cr, costo_usd=usd,
                costo_cop=usd * float(self.conf["cop_por_usd"]), resultado=resultado))
            if self.auditoria_id is not None:
                cx.execute(update(auditorias).where(auditorias.c.id == self.auditoria_id)
                           .values(costo_usd=auditorias.c.costo_usd + usd))
        log.info("claude etapa=%s modelo=%s batch=%s entrada=%s salida=%s cache_lectura=%s resultado=%s",
                 etapa, modelo, en_batch, entrada, salida, cr, resultado)
        return usd

    # --- Respuestas ---------------------------------------------------------------------------------------
    @staticmethod
    def _leer(msg, validar: Validador | None) -> tuple[dict | None, list[str]]:
        if getattr(msg, "stop_reason", None) == "refusal":
            return None, ["el modelo no respondió esta solicitud"]
        if getattr(msg, "stop_reason", None) == "max_tokens":
            return None, ["la respuesta quedó cortada"]
        texto = next((b.text for b in msg.content if getattr(b, "type", None) == "text"), "")
        try:
            datos = json.loads(texto)
        except (TypeError, ValueError):
            return None, ["la respuesta no es JSON válido"]
        errores = validar(datos) if validar else []
        return (datos, []) if not errores else (None, errores)

    @staticmethod
    def _con_correccion(params: dict, errores: list[str]) -> dict:
        nota = ("Tu respuesta anterior no pasó la validación: " + "; ".join(errores[:10])
                + ". Responde de nuevo corrigiendo eso.")
        contenido = params["messages"][0]["content"]
        bloques = ([{"type": "text", "text": contenido}] if isinstance(contenido, str) else list(contenido))
        return {**params, "messages": [{"role": "user", "content": bloques + [{"type": "text", "text": nota}]}]}

    def pedir(self, etapa: str, system: str, contenido: str | list, esquema: dict, validar: Validador | None = None,
              contexto_fijo: str | None = None, lote_id: str | None = None) -> dict | None:
        """Una solicitud en línea. Devuelve el JSON validado o None (queda para revisión humana)."""
        params = self.parametros(etapa, system, contenido, esquema, contexto_fijo)
        return self._intentar(etapa, params, validar, lote_id, intento_previo=None)

    def _intentar(self, etapa: str, params: dict, validar: Validador | None, lote_id: str | None,
                  intento_previo: list[str] | None) -> dict | None:
        if intento_previo is not None:
            params = self._con_correccion(params, intento_previo)
        tokens = self.contar(params)
        self._revisar_tope(self.estimar_usd(etapa, tokens))
        msg = self._enviar(params)
        datos, errores = self._leer(msg, validar)
        if datos is not None:
            self._registrar(etapa, msg, "ok", tokens, False, lote_id)
            return datos
        if intento_previo is None:
            self._registrar(etapa, msg, "reintento", tokens, False, lote_id)
            return self._intentar(etapa, params, validar, lote_id, errores)
        self._registrar(etapa, msg, "revision_humana", tokens, False, lote_id)
        return None

    def pedir_lote(self, etapa: str, system: str, solicitudes: dict[str, str | list], esquema: dict,
                   validar: Callable[[str, dict], list[str]] | None = None,
                   contexto_fijo: str | None = None) -> dict[str, dict | None]:
        """Varias solicitudes por la Batch API. `solicitudes`: custom_id -> contenido. Las que fallan la
        validación se reintentan una vez en línea. Devuelve custom_id -> JSON validado o None."""
        if not solicitudes:
            return {}
        params = {cid: self.parametros(etapa, system, c, esquema, contexto_fijo) for cid, c in solicitudes.items()}
        tokens = {cid: self.contar(p) for cid, p in params.items()}
        self._revisar_tope(self.estimar_usd(etapa, sum(tokens.values()), len(params), en_batch=True))
        lote = self.api.messages.batches.create(
            requests=[{"custom_id": cid, "params": p} for cid, p in params.items()])
        esperado, limite = 0.0, float(self.conf.get("batch_espera_max_s", 86400))
        while getattr(lote, "processing_status", "ended") != "ended":
            if esperado >= limite:
                self.api.messages.batches.cancel(lote.id)
                raise TimeoutError(f"El batch {lote.id} no terminó en {limite:.0f} s")
            pausa = float(self.conf.get("batch_intervalo_s", 30))
            self.dormir(pausa)
            esperado += pausa
            lote = self.api.messages.batches.retrieve(lote.id)
        salida: dict[str, dict | None] = {cid: None for cid in params}
        pendientes: dict[str, list[str]] = {}
        for r in self.api.messages.batches.results(lote.id):
            cid = r.custom_id
            if r.result.type != "succeeded":
                pendientes[cid] = [f"el batch devolvió {r.result.type}"]
                continue
            val = (lambda d, c=cid: validar(c, d)) if validar else None
            datos, errores = self._leer(r.result.message, val)
            self._registrar(etapa, r.result.message, "ok" if datos is not None else "reintento",
                            tokens.get(cid), True, lote.id)
            if datos is not None:
                salida[cid] = datos
            else:
                pendientes[cid] = errores
        for cid in params:
            if salida[cid] is None and cid not in pendientes:
                pendientes[cid] = ["el batch no devolvió resultado"]
        for cid, errores in pendientes.items():
            val = (lambda d, c=cid: validar(c, d)) if validar else None
            salida[cid] = self._intentar(etapa, params[cid], val, lote.id, errores)
        return salida


def uso_por_etapa(motor: Engine, auditoria_id: int) -> list[dict]:
    """Tokens reales y costo por etapa de una auditoría, para el resumen y el comando de la demo."""
    from sqlalchemy import func
    with motor.connect() as cx:
        filas = cx.execute(select(
            uso_claude.c.etapa, uso_claude.c.modelo, func.count().label("llamadas"),
            func.sum(uso_claude.c.tokens_entrada).label("entrada"), func.sum(uso_claude.c.tokens_salida).label("salida"),
            func.sum(uso_claude.c.tokens_cache_escritura).label("cache_escritura"),
            func.sum(uso_claude.c.tokens_cache_lectura).label("cache_lectura"),
            func.sum(uso_claude.c.costo_usd).label("costo_usd"), func.sum(uso_claude.c.costo_cop).label("costo_cop"))
            .where(uso_claude.c.auditoria_id == auditoria_id)
            .group_by(uso_claude.c.etapa, uso_claude.c.modelo).order_by(func.min(uso_claude.c.id))).mappings().all()
    return [dict(f) for f in filas]
