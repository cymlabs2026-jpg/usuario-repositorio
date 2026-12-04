"""Las cinco etapas en las que Recupera usa Claude.

| Etapa              | Modelo  | Qué recibe Claude                                         | Qué hace el código con la respuesta           |
|--------------------|---------|-----------------------------------------------------------|-----------------------------------------------|
| extraer_terminos   | Sonnet  | Texto del contrato con alias; páginas escaneadas sueltas  | Valida y guarda contratos, ítems y términos   |
| clasificar_lineas  | Haiku   | Descripción, cantidad y precio de líneas + catálogo       | Asigna el ítem solo si existe y hay confianza |
| decidir_dudosos    | Opus    | Resumen y evidencia de los casos dudosos, con alias       | Quita los casi duplicados que no son fuga     |
| explicar_hallazgo  | Sonnet  | Tipo, monto y evidencia de un hallazgo, con alias         | Guarda la explicación (máx. 120 palabras)     |
| resumen_ejecutivo  | Opus    | Totales por categoría y principales hallazgos, con alias  | Guarda el resumen de la auditoría             |

Nunca se envían XML ni archivos completos (solo texto extraído, o una página escaneada a la vez) ni datos de
otro cliente (cada cliente tiene su base y su despliegue). Claude no crea hallazgos ni fija montos.
"""
from __future__ import annotations

import base64
import io
import json
from pathlib import Path

from sqlalchemy import select, update
from sqlalchemy.engine import Engine

from .. import conectores, hallazgos as hz
from ..documentos import extraer_texto
from ..reglas.base import HallazgoPropuesto, pesos
from ..tablas import archivos, auditorias, evidencias, facturas_fe, hallazgos, items_contractuales, lineas_fe
from . import esquemas
from .cliente import ClienteClaude
from .seudonimos import Seudonimos, desde_base

PROMPTS = Path(__file__).resolve().parent / "prompts"


def prompt(nombre: str) -> str:
    return (PROMPTS / f"{nombre}.md").read_text(encoding="utf-8").strip()


def _json(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str)


def _sin_nulos(obj):
    """Quita los null que devuelve el esquema estricto, para que las reglas usen sus valores por defecto."""
    if isinstance(obj, dict):
        return {k: _sin_nulos(v) for k, v in obj.items() if v is not None}
    if isinstance(obj, list):
        return [_sin_nulos(v) for v in obj]
    return obj


def _palabras(*textos: str) -> int:
    return sum(len((t or "").split()) for t in textos)


# --- 1. Leer contratos (Sonnet) -------------------------------------------------------------------------
def _pagina_pdf(contenido: bytes, numero: int) -> bytes:
    from pypdf import PdfReader, PdfWriter
    w = PdfWriter()
    w.add_page(PdfReader(io.BytesIO(contenido)).pages[numero - 1])
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def contenido_contrato(contenido: bytes, nombre: str, seud: Seudonimos) -> tuple[list[dict], str]:
    """Bloques para Claude (texto con alias por página; cada página escaneada va sola como PDF de una página)
    y el texto real completo, para guardar el texto de cada cláusula como evidencia."""
    paginas = extraer_texto(contenido, nombre)
    bloques, texto_real = [], []
    for p in paginas:
        if p.es_imagen and nombre.lower().endswith(".pdf"):
            bloques.append({"type": "document", "source": {
                "type": "base64", "media_type": "application/pdf",
                "data": base64.standard_b64encode(_pagina_pdf(contenido, p.numero)).decode()}})
            bloques.append({"type": "text", "text": f"[Página {p.numero}: escaneada, se adjunta arriba]"})
        else:
            bloques.append({"type": "text", "text": f"[Página {p.numero}]\n{seud.ocultar(p.texto)}"})
            texto_real.append(p.texto)
    return bloques, "\n".join(texto_real)


def _validar_contratos(seud: Seudonimos):
    def validar(d: dict) -> list[str]:
        errores = []
        for c in d.get("contratos", []):
            nit = seud.nit_real(c["contraparte_nit"])
            if not nit.isdigit():
                errores.append(f"contrato {c['contrato']}: contraparte_nit debe ser el alias de la contraparte")
            for it in c["items"]:
                if it["precio_unitario"] <= 0:
                    errores.append(f"ítem {it['item_id']}: precio no positivo")
            for de in c["descuentos"]:
                if not 0 < de["porcentaje"] < 100:
                    errores.append(f"descuento {de['tipo']}: porcentaje fuera de rango")
        return errores
    return validar


def extraer_terminos(motor: Engine, cliente: ClienteClaude, archivo_ids: list[int]) -> dict:
    """Lee los contratos con Sonnet y los guarda. Devuelve {contratos, para_revision}."""
    seud = desde_base(motor)
    guardados, para_revision = [], []
    for aid in archivo_ids:
        with motor.connect() as cx:
            nombre = cx.execute(select(archivos.c.nombre).where(archivos.c.id == aid)).scalar_one()
        from ..archivos import leer
        bloques, texto_real = contenido_contrato(leer(motor, aid), nombre, seud)
        datos = cliente.pedir("extraer_terminos", prompt("extraer_terminos"), bloques, esquemas.CONTRATOS,
                              _validar_contratos(seud), lote_id=f"archivo-{aid}")
        if datos is None:
            para_revision.append(nombre)
            continue
        terminos = []
        for c in datos["contratos"]:
            c = _sin_nulos(c)
            c["contraparte_nit"] = seud.nit_real(c["contraparte_nit"])
            c["contraparte"] = seud.nombre_real(c.get("contraparte", ""))
            c["dudas"] = [seud.mostrar(x) for x in c.get("dudas", [])]
            c["archivo"] = nombre
            terminos.append(c)
        guardados += conectores.cargar_terminos(motor, terminos, {nombre: aid}, origen="claude",
                                                textos={nombre: texto_real})
    return {"contratos": guardados, "para_revision": para_revision}


# --- 2. Clasificar líneas (Haiku) ------------------------------------------------------------------------
def _lotes(lineas: list[dict], facturas_por_lote: int) -> list[list[dict]]:
    por_factura: dict[int, list[dict]] = {}
    for ln in lineas:
        por_factura.setdefault(ln["factura_id"], []).append(ln)
    ids = sorted(por_factura)
    return [[ln for fid in ids[i:i + facturas_por_lote] for ln in por_factura[fid]]
            for i in range(0, len(ids), facturas_por_lote)]


def _mensaje_lote(lote: list[dict]) -> tuple[str, dict[int, set[str]], dict[str, int]]:
    """Sin NIT ni nombres: solo descripciones, cantidades, precios y el catálogo de cada factura."""
    codigo_de, facturas, permitidos = {}, {}, {}
    for ln in lote:
        cat = []
        for it in ln["candidatos"]:
            codigo = f"I{it['id']}"
            codigo_de[codigo] = it["id"]
            cat.append({"item": codigo, "descripcion": it["descripcion"], "unidad": it["unidad"],
                        "precio_pactado": it["precio_unitario"]})
        f = facturas.setdefault(ln["factura_id"], {"factura": f"F{ln['factura_id']}", "catalogo": cat, "lineas": []})
        f["lineas"].append({"linea_id": ln["id"], "descripcion": ln["descripcion"], "cantidad": ln["cantidad"],
                            "unidad": ln["unidad"], "precio": ln["precio_unitario"]})
        permitidos[ln["id"]] = {c["item"] for c in cat}
    return _json(list(facturas.values())), permitidos, codigo_de


def clasificar_lineas(motor: Engine, cliente: ClienteClaude, usar_batch: bool, confianza_minima: float = 0.7) -> dict:
    """Clasifica con Haiku las líneas que las reglas no resolvieron. Solo acepta ítems del catálogo de cada
    factura; con poca confianza la línea queda sin ítem para el analista."""
    from ..clasificacion import pendientes
    lineas = pendientes(motor, incluir_vistas_por_claude=False)
    e = cliente.etapa("clasificar_lineas")
    lotes = _lotes(lineas, int(e.get("facturas_por_lote", 25)))
    mensajes, permitidos, codigos = {}, {}, {}
    for i, lote in enumerate(lotes, start=1):
        cid = f"lineas-{i}"
        mensajes[cid], permitidos[cid], cod = _mensaje_lote(lote)
        codigos.update(cod)

    def validar(cid: str, d: dict) -> list[str]:
        vistos = {x["linea_id"] for x in d["lineas"]}
        errores = [f"falta la línea {lid}" for lid in permitidos[cid] if lid not in vistos]
        errores += [f"línea {x['linea_id']}: el ítem {x['item']} no está en su catálogo" for x in d["lineas"]
                    if x["linea_id"] in permitidos[cid] and x["item"] is not None
                    and x["item"] not in permitidos[cid][x["linea_id"]]]
        return errores

    sistema = prompt("clasificar_lineas")
    if usar_batch:
        respuestas = cliente.pedir_lote("clasificar_lineas", sistema, mensajes, esquemas.CLASIFICACION, validar)
    else:
        respuestas = {cid: cliente.pedir("clasificar_lineas", sistema, m, esquemas.CLASIFICACION,
                                         lambda d, c=cid: validar(c, d), lote_id=cid) for cid, m in mensajes.items()}
    asignadas = sin_item = dudosas = 0
    with motor.begin() as cx:
        for cid, d in respuestas.items():
            if d is None:
                continue
            for x in d["lineas"]:
                if x["linea_id"] not in permitidos[cid]:
                    continue
                valores = {"confianza": x["confianza"], "clasificada_por": "claude"}
                if x["confianza"] >= confianza_minima and x["item"]:
                    valores["item_contractual_id"] = codigos[x["item"]]
                    asignadas += 1
                elif x["confianza"] >= confianza_minima:
                    valores["sin_contrato"] = True
                    sin_item += 1
                else:
                    dudosas += 1
                cx.execute(update(lineas_fe).where(lineas_fe.c.id == x["linea_id"]).values(**valores))
    return {"enviadas": len(lineas), "lotes": len(lotes), "asignadas": asignadas, "sin_item": sin_item,
            "para_analista": dudosas, "sin_respuesta": sum(1 for d in respuestas.values() if d is None)}


# --- 3. Casos dudosos (Opus) -----------------------------------------------------------------------------
class Decisor:
    """Se pasa a `auditoria.ejecutar(decidir=...)`. Recibe los casos dudosos y los de monto alto.

    - Un caso que la regla marcó como dudoso (`requiere_decision`) y que Opus considera que no es fuga se quita;
      queda en `descartados` con la razón, para el resumen y para el analista.
    - Un caso de monto alto nunca se quita: la opinión de Opus se agrega como evidencia.
    - Si Opus no responde bien dos veces, todos los casos siguen y los decide el analista."""

    def __init__(self, motor: Engine, cliente: ClienteClaude):
        self.motor, self.cliente = motor, cliente
        self.descartados: list[dict] = []

    def _factura(self, fila_id: int, seud: Seudonimos) -> dict:
        with self.motor.connect() as cx:
            f = cx.execute(select(facturas_fe).where(facturas_fe.c.id == fila_id)).mappings().one()
            lns = cx.execute(select(lineas_fe.c.descripcion, lineas_fe.c.cantidad, lineas_fe.c.unidad,
                                    lineas_fe.c.precio_unitario, items_contractuales.c.recurrente)
                             .outerjoin(items_contractuales,
                                        items_contractuales.c.id == lineas_fe.c.item_contractual_id)
                             .where(lineas_fe.c.factura_id == fila_id)).mappings().all()
        return {"numero": f["numero"], "fecha": f["fecha_emision"], "total": f["total"],
                "nota": seud.ocultar(f["nota"]),
                "lineas": [{"descripcion": seud.ocultar(x["descripcion"]), "cantidad": x["cantidad"],
                            "unidad": x["unidad"], "precio": x["precio_unitario"],
                            "item_de_contrato_recurrente": x["recurrente"]} for x in lns]}

    def _caso(self, cid: str, h: HallazgoPropuesto, seud: Seudonimos) -> dict:
        facturas = [self._factura(e["fila_id"], seud) for e in h.evidencia
                    if e.get("tabla") == "facturas_fe" and e.get("fila_id")]
        return {"id": cid, "tipo": hz.TIPOS[h.tipo][0], "por_que_se_revisa":
                "la regla no puede decidir sola" if h.requiere_decision else "monto alto",
                "monto": pesos(h.monto), "contraparte": seud.ocultar(h.nit or ""), "resumen": seud.ocultar(h.resumen),
                "evidencia": [seud.ocultar(e["descripcion"]) for e in h.evidencia], "facturas": facturas}

    def __call__(self, casos: list[HallazgoPropuesto]) -> list[HallazgoPropuesto]:
        if not casos:
            return []
        seud = desde_base(self.motor)
        por_lote = int(self.cliente.etapa("decidir_dudosos").get("casos_por_lote", 20))
        salida = []
        for i in range(0, len(casos), por_lote):
            grupo = {f"c{i + j + 1}": h for j, h in enumerate(casos[i:i + por_lote])}
            mensaje = _json([self._caso(cid, h, seud) for cid, h in grupo.items()])

            def validar(d: dict, ids=frozenset(grupo)) -> list[str]:
                vistos = {c["id"] for c in d["casos"]}
                return [f"falta el caso {x}" for x in sorted(ids - vistos)]
            d = self.cliente.pedir("decidir_dudosos", prompt("decidir_dudosos"), mensaje, esquemas.DUDOSOS, validar,
                                   lote_id=f"dudosos-{i // por_lote + 1}")
            opiniones = {c["id"]: c for c in (d or {"casos": []})["casos"]}
            for cid, h in grupo.items():
                op = opiniones.get(cid)
                if op is None:
                    salida.append(h)
                    continue
                razon = seud.mostrar(op["razon"])
                if h.requiere_decision and not op["es_fuga"]:
                    self.descartados.append({"tipo": h.tipo, "referencia": h.referencia, "nit": h.nit,
                                             "razon": razon, "confianza": op["confianza"]})
                    continue
                h.evidencia = h.evidencia + [{
                    "tipo": "opinion_claude",
                    "descripcion": ("Claude Opus: " + ("parece una fuga. " if op["es_fuga"] else "no cuadra. ") + razon),
                    "calculo": {"es_fuga": op["es_fuga"], "confianza": op["confianza"]}}]
                h.confianza = float(op["confianza"])
                salida.append(h)
        return salida


# --- 4. Explicar hallazgos (Sonnet) ----------------------------------------------------------------------
def _mensaje_hallazgo(motor: Engine, hid: int, seud: Seudonimos) -> str:
    with motor.connect() as cx:
        h = cx.execute(select(hallazgos).where(hallazgos.c.id == hid)).mappings().one()
        evs = cx.execute(select(evidencias.c.tipo, evidencias.c.descripcion, evidencias.c.calculo)
                         .where(evidencias.c.hallazgo_id == hid).order_by(evidencias.c.id)).mappings().all()
    return _json({"tipo": hz.TIPOS[h["tipo"]][0], "categoria": h["categoria"], "lado": h["lado"],
                  "referencia": h["referencia"], "contraparte": seud.ocultar(h["nit_tercero"] or ""),
                  "monto": pesos(h["monto"]),
                  "evidencia": [{"tipo": e["tipo"], "descripcion": seud.ocultar(e["descripcion"]),
                                 "calculo": e["calculo"]} for e in evs]})


def explicar_hallazgos(motor: Engine, cliente: ClienteClaude, ids: list[int], usar_batch: bool) -> dict:
    """Explicación para el gerente de cada hallazgo que aún no la tiene."""
    with motor.connect() as cx:
        ids = list(cx.execute(select(hallazgos.c.id).where(hallazgos.c.id.in_(ids),
                                                           hallazgos.c.explicacion.is_(None))).scalars())
    seud = desde_base(motor)
    maximo = int(cliente.etapa("explicar_hallazgo").get("max_palabras", 120))
    mensajes = {f"h{hid}": _mensaje_hallazgo(motor, hid, seud) for hid in ids}

    def validar(_cid: str, d: dict) -> list[str]:
        n = _palabras(d["recuperable"], d["explicacion"], d["soporte"], d["accion"])
        return [f"usaste {n} palabras y el máximo es {maximo}"] if n > maximo else []

    sistema = prompt("explicar_hallazgo")
    if usar_batch:
        respuestas = cliente.pedir_lote("explicar_hallazgo", sistema, mensajes, esquemas.EXPLICACION, validar)
    else:
        respuestas = {cid: cliente.pedir("explicar_hallazgo", sistema, m, esquemas.EXPLICACION,
                                         lambda d, c=cid: validar(c, d), lote_id=cid) for cid, m in mensajes.items()}
    hechas = 0
    with motor.begin() as cx:
        for cid, d in respuestas.items():
            if d is None:
                continue
            real = {k: seud.mostrar(v) for k, v in d.items()}
            cx.execute(update(hallazgos).where(hallazgos.c.id == int(cid[1:])).values(
                explicacion=_json(real), accion_sugerida=real["accion"]))
            hechas += 1
    return {"explicados": hechas, "para_revision": len(ids) - hechas}


# --- 5. Resumen ejecutivo (Opus) -------------------------------------------------------------------------
def resumen_ejecutivo(motor: Engine, cliente: ClienteClaude, auditoria_id: int, ids: list[int],
                      descartados: list[dict] | None = None, principales: int = 5) -> dict | None:
    """Resumen para la gerencia. Recuperable, en riesgo e impuestos van separados y nunca se suman."""
    seud = desde_base(motor)
    with motor.connect() as cx:
        filas = cx.execute(select(hallazgos).where(hallazgos.c.id.in_(ids))).mappings().all()
        aud = cx.execute(select(auditorias).where(auditorias.c.id == auditoria_id)).mappings().one()
    categorias = {}
    for cat in ("recuperable", "en_riesgo", "impuestos"):
        del_cat = sorted((f for f in filas if f["categoria"] == cat), key=lambda f: -f["monto"])
        por_tipo: dict[str, dict] = {}
        for f in del_cat:
            t = por_tipo.setdefault(hz.TIPOS[f["tipo"]][0], {"hallazgos": 0, "monto": 0.0})
            t["hallazgos"] += 1
            t["monto"] += f["monto"]
        categorias[cat] = {
            "total": pesos(sum(f["monto"] for f in del_cat)), "hallazgos": len(del_cat),
            "por_tipo": {k: {"hallazgos": v["hallazgos"], "monto": pesos(v["monto"])} for k, v in por_tipo.items()},
            "principales": [{"tipo": hz.TIPOS[f["tipo"]][0], "referencia": f["referencia"],
                             "contraparte": seud.ocultar(f["nit_tercero"] or ""), "monto": pesos(f["monto"])}
                            for f in del_cat[:principales]]}
    mensaje = _json({"periodo": f"{aud['periodo_desde']} a {aud['periodo_hasta']}", "corte": aud["fecha_corte"],
                     "categorias": categorias,
                     "descartados_por_revision": len(descartados or []),
                     "sin_explicacion": sum(1 for f in filas if f["explicacion"] is None)})
    d = cliente.pedir("resumen_ejecutivo", prompt("resumen_ejecutivo"), mensaje, esquemas.RESUMEN,
                      lote_id=f"auditoria-{auditoria_id}")
    if d is None:
        return None
    real = {k: ([seud.mostrar(x) for x in v] if isinstance(v, list) else seud.mostrar(v)) for k, v in d.items()}
    with motor.begin() as cx:
        cx.execute(update(auditorias).where(auditorias.c.id == auditoria_id).values(resumen=_json(real)))
    return real
