"""Capa 1 de Recupera: conectores de solo lectura.

Cada fuente entra al esquema normalizado de la base del cliente, con su procedencia (archivo y fila, página o
línea del XML):

- Facturas electrónicas XML de la DIAN (emitidas y recibidas, notas crédito y débito), deduplicadas por CUFE.
- Pagos a proveedores y remisiones: CSV o Excel con el mapeo de columnas de la plantilla (objetos
  `PagoProveedor` y `Remision`), que el cliente puede corregir; el mapeo queda guardado en `cargas.mapeo`.
- Recaudos: el mismo conector que usa Aprendizaje (`decisiones.registrar_carga(tipo="recaudos")`). Si el archivo
  no trae NIT, se completa con la factura emitida que cruza.
- Términos de contratos: el JSON que produce la etapa de Claude (o el de la demo), a `contratos`,
  `items_contractuales` y `terminos_contractuales`.

Los mensajes y errores nunca incluyen NIT, nombres ni montos.
"""
from __future__ import annotations

from collections import Counter
from datetime import date

import pandas as pd
from sqlalchemy import delete, insert, select
from sqlalchemy.engine import Engine

from .. import calidad, decisiones, ingesta, ontologia
from ..calidad import Informe, _validacion
from ..db import cargas
from . import archivos, fe_dian
from .ontologia import guardar_tercero, normalizar_numero, obtener_empresa
from .tablas import (contratos, facturas_fe, items_contractuales, lineas_fe, pagos_proveedor, remisiones,
                     terminos_contractuales)


# --- Facturas electrónicas -------------------------------------------------------------------------
def cargar_xml(motor: Engine, documentos: list[tuple[str, bytes]], usuario: str | None = None,
               patron_remision: str = fe_dian.PATRON_REMISION) -> dict:
    """Lee y guarda XML de la DIAN. `documentos` = [(nombre de archivo, contenido)].

    Devuelve conteos: nuevos, duplicados (mismo CUFE y número, o mismo emisor + tipo + número si no hay CUFE),
    ajenos (ni emitidos ni recibidos por la empresa), cufe_repetido (mismo CUFE con otro número: se guardan y se
    marcan, porque un XML copiado es justamente una posible fuga) y errores (nombre de archivo y motivo)."""
    emp = obtener_empresa(motor)
    if not emp:
        raise ValueError("Primero hay que registrar la empresa (NIT) para saber qué facturas son emitidas o recibidas.")
    nit_empresa = emp["nit"]
    res = Counter()
    errores: list[dict] = []
    for nombre, contenido in documentos:
        try:
            doc = fe_dian.leer(contenido, patron_remision)
        except fe_dian.XMLNoSoportado as e:
            errores.append({"archivo": nombre, "motivo": str(e)})
            continue
        if doc.nit_emisor == nit_empresa:
            direccion, nit_tercero, nombre_tercero = "emitida", doc.nit_receptor, doc.nombre_receptor
        elif doc.nit_receptor == nit_empresa:
            direccion, nit_tercero, nombre_tercero = "recibida", doc.nit_emisor, doc.nombre_emisor
        else:
            res["ajenos"] += 1
            continue
        if _existe(motor, doc):
            res["duplicados"] += 1
            continue
        repetido = _cufe_repetido(motor, doc)
        if repetido:
            res["cufe_repetido"] += 1
        archivo_id, _ = archivos.guardar(motor, contenido, nombre, "xml_fe", usuario)
        guardar_tercero(motor, nit_tercero, nombre_tercero or nit_tercero,
                        es_cliente=direccion == "emitida", es_proveedor=direccion == "recibida")
        with motor.begin() as cx:
            fid = cx.execute(insert(facturas_fe).values(
                cufe=doc.cufe, cufe_repetido=repetido, tipo=doc.tipo, direccion=direccion, numero=doc.numero,
                numero_normalizado=normalizar_numero(doc.numero), nit_emisor=doc.nit_emisor,
                nit_receptor=doc.nit_receptor, fecha_emision=doc.fecha_emision,
                fecha_vencimiento=doc.fecha_vencimiento, moneda=doc.moneda, subtotal=doc.subtotal,
                impuestos=doc.impuestos, total=doc.total,
                impuestos_detalle={"encabezado": doc.impuestos_detalle, "iva_lineas": doc.iva_lineas}, nota=doc.nota, remision=doc.remision,
                factura_referencia=doc.factura_referencia, archivo_id=archivo_id,
                ubicacion="AttachedDocument/cac:Attachment" if doc.en_contenedor else None,
            )).inserted_primary_key[0]
            if doc.lineas:
                cx.execute(insert(lineas_fe), [dict(
                    factura_id=fid, linea=ln.linea, descripcion=ln.descripcion, cantidad=ln.cantidad,
                    unidad=ln.unidad, precio_unitario=ln.precio_unitario, valor=ln.valor,
                    ubicacion=ln.ubicacion) for ln in doc.lineas])
        res["nuevos"] += 1
        res[doc.tipo] += 1
    return {"nuevos": res["nuevos"], "duplicados": res["duplicados"], "ajenos": res["ajenos"],
            "facturas": res["factura"], "notas_credito": res["nota_credito"], "notas_debito": res["nota_debito"],
            "cufe_repetido": res["cufe_repetido"], "errores": errores}


def _cufe_repetido(motor: Engine, doc: fe_dian.DocumentoFE) -> bool:
    """El mismo CUFE en un documento con otro número: un XML copiado. Se marca en los dos documentos."""
    if not doc.cufe:
        return False
    with motor.begin() as cx:
        otros = cx.execute(facturas_fe.update().where(facturas_fe.c.cufe == doc.cufe, facturas_fe.c.numero != doc.numero)
                           .values(cufe_repetido=True)).rowcount
    return otros > 0


def _existe(motor: Engine, doc: fe_dian.DocumentoFE) -> bool:
    with motor.connect() as cx:
        if doc.cufe:
            return cx.execute(select(facturas_fe.c.id).where(
                facturas_fe.c.cufe == doc.cufe, facturas_fe.c.numero == doc.numero)).first() is not None
        return cx.execute(select(facturas_fe.c.id).where(
            facturas_fe.c.nit_emisor == doc.nit_emisor, facturas_fe.c.tipo == doc.tipo,
            facturas_fe.c.numero == doc.numero)).first() is not None


# --- CSV y Excel -----------------------------------------------------------------------------------
def evaluar_tabla(datos: pd.DataFrame, mapeo: dict[str, str], plantilla: ontologia.Plantilla,
                  positivos: tuple[str, ...]) -> tuple[Informe, pd.DataFrame]:
    """Semáforo para pagos y remisiones: campos requeridos, filas incompletas y valores no positivos."""
    faltan = [c for c in plantilla.requeridos if c not in mapeo]
    vals = []
    excluir = pd.Series(False, index=datos.index)
    if not faltan:
        for campo in plantilla.requeridos:
            m = datos[campo].isna()
            if m.any():
                vals.append(_validacion(f"{campo}_vacio", f"Filas sin {campo} o con un valor que no se entiende",
                                        m, datos, True))
                excluir |= m
        for campo in positivos:
            m = datos[campo].notna() & (pd.to_numeric(datos[campo], errors="coerce") <= 0)
            if m.any():
                vals.append(_validacion(f"{campo}_no_positivo", f"Filas con {campo} en cero o negativo",
                                        m, datos, True))
                excluir |= m
    validas = datos[~excluir] if not faltan else datos.iloc[0:0]
    if faltan:
        semaforo = "rojo"
    else:
        semaforo = max((v.nivel for v in vals), key=calidad.ORDEN.get, default="verde")
    informe = Informe(semaforo=semaforo, filas_total=len(datos), filas_validas=len(validas),
                      puede_cargar=not faltan and len(validas) > 0, faltan_campos=faltan, validaciones=vals)
    return informe, validas


def _preparar(contenido: bytes, nombre: str, objeto: str, mapeo: dict | None):
    crudo = ingesta.leer_archivo(contenido, nombre)
    plantilla = ontologia.cargar_plantilla(objeto=objeto)
    mapeo = mapeo or ontologia.sugerir_mapeo(list(crudo.columns), plantilla)
    return crudo, plantilla, mapeo


def _registrar_carga(motor, tipo, informe, mapeo, fecha_corte, nombre, usuario) -> int:
    with motor.begin() as cx:
        return cx.execute(insert(cargas).values(
            tipo=tipo, fecha_corte=fecha_corte, archivo=nombre[:255], usuario=usuario,
            filas_total=informe.filas_total, filas_validas=informe.filas_validas, semaforo=informe.semaforo,
            calidad=decisiones._json_seguro(informe.a_dict()), mapeo=mapeo)).inserted_primary_key[0]


def cargar_pagos(motor: Engine, contenido: bytes, nombre: str, usuario: str | None = None,
                 mapeo: dict | None = None, fecha_corte: date | None = None) -> dict:
    """Pagos a proveedores (egresos) exportados del ERP."""
    crudo, plantilla, mapeo = _preparar(contenido, nombre, "PagoProveedor", mapeo)
    datos = ingesta.convertir(crudo, mapeo, plantilla)
    informe, validas = evaluar_tabla(datos, mapeo, plantilla, ("valor",))
    if not informe.puede_cargar:
        return {"cargado": False, "informe": informe.a_dict()}
    corte = fecha_corte or max(validas["fecha_pago"])
    carga_id = _registrar_carga(motor, "pagos_proveedor", informe, mapeo, corte, nombre, usuario)
    archivo_id, _ = archivos.guardar(motor, contenido, nombre, "pagos", usuario, carga_id)
    with motor.begin() as cx:
        cx.execute(insert(pagos_proveedor), [dict(
            carga_id=carga_id, factura=str(r.factura).strip(), nit=r.nit, fecha_pago=r.fecha_pago,
            valor=float(r.valor), referencia=r.referencia if isinstance(r.referencia, str) else None,
            archivo_id=archivo_id, ubicacion=f"fila {r.fila_origen}") for r in _filas(validas)])
    return {"cargado": True, "carga_id": carga_id, "filas": len(validas), "informe": informe.a_dict()}


def cargar_remisiones(motor: Engine, contenido: bytes, nombre: str, usuario: str | None = None,
                      mapeo: dict | None = None, fecha_corte: date | None = None) -> dict:
    """Remisiones o despachos a clientes."""
    crudo, plantilla, mapeo = _preparar(contenido, nombre, "Remision", mapeo)
    datos = ingesta.convertir(crudo, mapeo, plantilla)
    informe, validas = evaluar_tabla(datos, mapeo, plantilla, ("cantidad",))
    if not informe.puede_cargar:
        return {"cargado": False, "informe": informe.a_dict()}
    corte = fecha_corte or max(validas["fecha"])
    carga_id = _registrar_carga(motor, "remisiones", informe, mapeo, corte, nombre, usuario)
    archivo_id, _ = archivos.guardar(motor, contenido, nombre, "remisiones", usuario, carga_id)
    with motor.begin() as cx:
        cx.execute(insert(remisiones), [dict(
            carga_id=carga_id, remision=str(r.remision).strip().upper(), fecha=r.fecha, nit=r.nit,
            producto=r.producto if isinstance(r.producto, str) else None, cantidad=float(r.cantidad),
            archivo_id=archivo_id, ubicacion=f"fila {r.fila_origen}") for r in _filas(validas)])
    return {"cargado": True, "carga_id": carga_id, "filas": len(validas), "informe": informe.a_dict()}


def cargar_recaudos(motor: Engine, contenido: bytes, nombre: str, fecha_corte: date,
                    usuario: str = "recupera", mapeo: dict | None = None) -> dict:
    """Reutiliza el conector de recaudos de Ontara. Si el archivo no trae NIT, lo toma de la factura emitida."""
    crudo, plantilla, mapeo = _preparar(contenido, nombre, "Recaudo", mapeo)
    completados = 0
    if "nit" not in mapeo and "factura" in mapeo:
        with motor.connect() as cx:
            nits = {n: r for n, r in cx.execute(select(facturas_fe.c.numero_normalizado, facturas_fe.c.nit_receptor)
                                                 .where(facturas_fe.c.direccion == "emitida"))}
        crudo = crudo.copy()
        crudo["_nit_por_factura"] = [nits.get(normalizar_numero(f), "") for f in crudo[mapeo["factura"]]]
        completados = int((crudo["_nit_por_factura"] != "").sum())
        mapeo = {**mapeo, "nit": "_nit_por_factura"}
    datos = ingesta.convertir(crudo, mapeo, plantilla)
    informe, validas = calidad.evaluar_recaudos(datos, mapeo, plantilla)
    if not informe.puede_cargar:
        return {"cargado": False, "informe": informe.a_dict(), "nit_completados": completados}
    r = decisiones.registrar_carga(motor, validas, informe, mapeo, fecha_corte, nombre, usuario, tipo="recaudos")
    archivos.guardar(motor, contenido, nombre, "recaudos", usuario, r["carga_id"])
    return {"cargado": True, "carga_id": r["carga_id"], "filas": len(validas), "nit_completados": completados,
            "informe": informe.a_dict()}


# --- Términos de contratos ---------------------------------------------------------------------------
LADO = {"proveedor": "compra", "cliente": "venta"}
TIPO_DESCUENTO = {"volumen_mensual": "descuento_volumen", "volumen": "descuento_volumen",
                  "pronto_pago": "pronto_pago"}


def cargar_terminos(motor: Engine, terminos: list[dict], archivo_ids: dict[str, int] | None = None,
                    origen: str = "claude", textos: dict[str, str] | None = None) -> list[int]:
    """Guarda los términos extraídos de cada contrato. Si el contrato ya existe, reemplaza sus ítems y términos.

    `archivo_ids`: nombre de archivo del contrato -> id en `archivos`. `textos`: nombre -> texto del contrato,
    para guardar el texto de cada cláusula como evidencia."""
    archivo_ids = archivo_ids or {}
    textos = textos or {}
    ids = []
    for t in terminos:
        lado = LADO.get(t.get("rol_contraparte", ""))
        if not lado:
            raise ValueError(f"Contrato {t.get('contrato')}: rol de la contraparte desconocido")
        nit = ingesta.a_nit(t["contraparte_nit"])
        guardar_tercero(motor, nit, t.get("contraparte") or nit, es_cliente=lado == "venta",
                        es_proveedor=lado == "compra")
        vig = t.get("vigencia") or {}
        desde, hasta = _fecha(vig.get("desde")), _fecha(vig.get("hasta"))
        aid = archivo_ids.get(t.get("archivo", ""))
        texto = textos.get(t.get("archivo", ""), "")
        with motor.begin() as cx:
            cid = cx.execute(select(contratos.c.id).where(contratos.c.codigo == t["contrato"],
                                                          contratos.c.nit_contraparte == nit)).scalar()
            if cid:
                cx.execute(delete(items_contractuales).where(items_contractuales.c.contrato_id == cid))
                cx.execute(delete(terminos_contractuales).where(terminos_contractuales.c.contrato_id == cid))
                cx.execute(contratos.update().where(contratos.c.id == cid).values(
                    lado=lado, vigente_desde=desde, vigente_hasta=hasta, archivo_id=aid, dudas=t.get("dudas", [])))
            else:
                cid = cx.execute(insert(contratos).values(
                    codigo=t["contrato"], nit_contraparte=nit, lado=lado, vigente_desde=desde, vigente_hasta=hasta,
                    archivo_id=aid, dudas=t.get("dudas", []))).inserted_primary_key[0]
            for it in t.get("items", []):
                cx.execute(insert(items_contractuales).values(
                    contrato_id=cid, item_id=it["item_id"], descripcion=it["descripcion"], unidad=it.get("unidad"),
                    precio_unitario=float(it["precio_unitario"]), incluye_iva=bool(it.get("incluye_iva")),
                    excluido_iva=bool(it.get("excluido_iva")), recurrente=bool(it.get("recurrente", True)),
                    vigente_desde=desde, vigente_hasta=hasta, clausula=_s(it.get("clausula")), archivo_id=aid))
            filas = [("vigencia", vig, None)]
            for d in t.get("descuentos", []):
                filas.append((TIPO_DESCUENTO.get(d.get("tipo"), d.get("tipo", "otro")), d, d.get("clausula")))
            if t.get("pago"):
                filas.append(("plazo_pago", t["pago"], t["pago"].get("clausula")))
            if t.get("obligaciones_facturacion"):
                filas.append(("facturar_remision", t["obligaciones_facturacion"],
                              t["obligaciones_facturacion"].get("clausula")))
            for it in t.get("items", []):
                filas.append(("precio", it, it.get("clausula")))
            for tipo, valor, clausula in filas:
                cx.execute(insert(terminos_contractuales).values(
                    contrato_id=cid, tipo=tipo, valor=valor, clausula=_s(clausula),
                    texto_clausula=_texto_clausula(texto, _s(clausula)), confianza=float(valor.get("confianza", 1.0))
                    if isinstance(valor, dict) else 1.0, origen=origen, archivo_id=aid))
        ids.append(cid)
    return ids


def _s(v) -> str | None:
    return None if v is None else str(v)


def _fecha(v) -> date | None:
    return date.fromisoformat(v) if v else None


def _texto_clausula(texto: str, clausula: str | None) -> str | None:
    """Párrafo del contrato que empieza con la cláusula ("CUARTA.", "3.", "CLAUSULA 2.")."""
    if not texto or not clausula:
        return None
    c = clausula.strip().upper()
    for parrafo in (p.strip() for p in texto.split("\n") if p.strip()):
        cab = parrafo.upper()
        if cab.startswith(f"{c}.") or cab.startswith(f"{c} ") or cab.startswith(f"CLAUSULA {c}."):
            return parrafo
    return None


def _filas(df: pd.DataFrame):
    """itertuples renombra las columnas que empiezan con guion bajo; `_fila` pasa a `fila_origen`."""
    return df.rename(columns={"_fila": "fila_origen"}).itertuples(index=False)
