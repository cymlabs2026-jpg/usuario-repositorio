"""Paso 3 de Recupera: lector XML DIAN, contratos, archivos y conectores, y la carga completa de la demo."""
import io
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import func, select

from ontara.db import recaudos
from ontara.recupera import archivos, conectores, demo, documentos, fe_dian
from ontara.recupera.ontologia import fijar_empresa
from ontara.recupera.tablas import (archivos as t_archivos, contratos, facturas_fe, items_contractuales, lineas_fe,
                                    pagos_proveedor, remisiones, terminos_contractuales, terceros)

AQUI = Path(__file__).parent
DATOS = AQUI / "datos_recupera"
DEMO = AQUI.parent / "fixtures" / "recupera_demo" / "datos"


@pytest.fixture(autouse=True)
def carpeta_archivos(tmp_path, monkeypatch):
    monkeypatch.setenv("ONTARA_ARCHIVOS_DIR", str(tmp_path / "archivos"))
    monkeypatch.delenv("ONTARA_BUCKET", raising=False)


def _contar(motor, tabla, *cond):
    with motor.connect() as cx:
        return cx.execute(select(func.count()).select_from(tabla).where(*cond)).scalar()


# --- XML DIAN --------------------------------------------------------------------------------------
def test_lee_invoice_directo():
    d = fe_dian.leer((DEMO / "facturas_recibidas" / "TRA-1007.xml").read_bytes())
    assert (d.tipo, d.numero, d.nit_emisor, d.nit_receptor) == ("factura", "TRA-1007", "900111222", "901555123")
    assert d.fecha_emision == date(2026, 1, 3) and d.fecha_vencimiento == date(2026, 2, 2)
    assert d.total == 2320500 and d.impuestos == 370500 and d.subtotal == 1950000
    assert d.cufe.startswith("576766bb") and not d.en_contenedor
    (ln,) = d.lineas
    assert (ln.cantidad, ln.precio_unitario, ln.unidad) == (1, 1950000, "VJE")
    assert ln.descripcion == "Flete tractomula Palmira - Buenaventura"


def test_remision_sale_de_la_nota():
    d = fe_dian.leer((DEMO / "facturas_emitidas" / "LCE-5001.xml").read_bytes())
    assert d.remision == "REM-2001" and d.nota == "Remision REM-2001"


def test_lee_factura_dentro_de_attached_document():
    d = fe_dian.leer((DATOS / "attached_factura_provisional.xml").read_bytes())
    assert d.en_contenedor and d.tipo == "factura" and d.numero == "TRA-1007"
    assert d.nit_emisor == "900111222" and d.nit_receptor == "901555123"
    assert d.impuestos == 370500          # las retenciones (WithholdingTaxTotal) no se suman
    assert d.lineas[0].precio_unitario == 1950000


def test_lee_nota_credito_en_attached_document():
    d = fe_dian.leer((DATOS / "attached_nota_credito_provisional.xml").read_bytes())
    assert d.tipo == "nota_credito" and d.numero == "NC-88" and d.factura_referencia == "TRA-1101"
    assert d.nit_emisor == "900111222" and d.total == 4843300 and d.cufe is None
    assert d.lineas[0].precio_unitario == 4070000   # sin PriceAmount: valor / cantidad


def test_rechaza_lo_que_no_es_factura():
    with pytest.raises(fe_dian.XMLNoSoportado):
        fe_dian.leer(b"<Order xmlns='urn:x'><ID>1</ID></Order>")
    with pytest.raises(fe_dian.XMLNoSoportado):
        fe_dian.leer(b"esto no es xml")


def test_no_expande_entidades_externas():
    malicioso = b"""<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]>
    <Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"><ID>&e;</ID></Invoice>"""
    with pytest.raises(Exception):
        fe_dian.leer(malicioso)


def test_cargar_xml_clasifica_y_deduplica(motor):
    fijar_empresa(motor, "901555123", "La Ceiba")
    docs = [("TRA-1007.xml", (DEMO / "facturas_recibidas" / "TRA-1007.xml").read_bytes()),
            ("LCE-5001.xml", (DEMO / "facturas_emitidas" / "LCE-5001.xml").read_bytes()),
            ("adj.xml", (DATOS / "attached_factura_provisional.xml").read_bytes()),   # el mismo TRA-1007
            ("nc.xml", (DATOS / "attached_nota_credito_provisional.xml").read_bytes()),
            ("malo.xml", b"<nada/>")]
    r = conectores.cargar_xml(motor, docs)
    assert (r["nuevos"], r["duplicados"], r["notas_credito"]) == (3, 1, 1)
    assert [e["archivo"] for e in r["errores"]] == ["malo.xml"]
    assert _contar(motor, facturas_fe, facturas_fe.c.direccion == "emitida") == 1
    with motor.connect() as cx:
        t = {n: (c, p) for n, c, p in cx.execute(select(terceros.c.nit, terceros.c.es_cliente, terceros.c.es_proveedor))}
    assert t == {"900111222": (False, True), "860222333": (True, False)}


def test_cargar_xml_exige_empresa(motor):
    with pytest.raises(ValueError, match="empresa"):
        conectores.cargar_xml(motor, [])


def test_documentos_ajenos_no_entran(motor):
    fijar_empresa(motor, "999999999", "Otra empresa")
    r = conectores.cargar_xml(motor, [("x.xml", (DEMO / "facturas_recibidas" / "TRA-1007.xml").read_bytes())])
    assert r["ajenos"] == 1 and r["nuevos"] == 0


# --- Archivos ---------------------------------------------------------------------------------------
def test_archivo_se_guarda_una_vez(motor):
    a, nuevo = archivos.guardar(motor, b"hola", "a.txt", "contrato")
    b, otra = archivos.guardar(motor, b"hola", "copia.txt", "contrato")
    assert a == b and nuevo and not otra
    assert archivos.leer(motor, a) == b"hola"
    with pytest.raises(ValueError):
        archivos.guardar(motor, b"x", "x", "desconocido")


# --- Contratos ---------------------------------------------------------------------------------------
def test_texto_de_txt_y_docx():
    import docx
    assert "TERCERA. TARIFA" in documentos.extraer_texto(
        (DEMO / "contratos" / "contrato_transportes_del_valle.txt").read_bytes(), "c.txt")[0].texto
    d = docx.Document()
    d.add_paragraph("CLAUSULA 2. Precio. $8.400 por kilogramo.")
    t = d.add_table(rows=1, cols=2)
    t.rows[0].cells[0].text, t.rows[0].cells[1].text = "Item", "Pulpa"
    buf = io.BytesIO()
    d.save(buf)
    texto = documentos.extraer_texto(buf.getvalue(), "c.docx")[0].texto
    assert "CLAUSULA 2" in texto and "Item | Pulpa" in texto


def _pdf_con_texto(texto: str) -> bytes:
    """PDF mínimo de una página con texto (sin dependencias para escribir PDF)."""
    stream = f"BT /F1 12 Tf 72 720 Td ({texto}) Tj ET".encode()
    objetos = [b"<< /Type /Catalog /Pages 2 0 R >>",
               b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
               b"/Resources << /Font << /F1 5 0 R >> >> >>",
               b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    salida, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(objetos, start=1):
        offsets.append(len(salida))
        salida += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(salida)
    salida += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objetos) + 1)
    salida += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    salida += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objetos) + 1, xref)
    return salida


def test_pdf_con_texto_y_pdf_escaneado():
    from pypdf import PdfWriter
    paginas = documentos.extraer_texto(_pdf_con_texto("TERCERA. TARIFA de 1.850.000 antes de IVA"), "c.pdf")
    assert "TERCERA" in paginas[0].texto and not paginas[0].es_imagen
    w = PdfWriter()
    w.add_blank_page(612, 792)
    buf = io.BytesIO()
    w.write(buf)
    escaneado = documentos.extraer_texto(buf.getvalue(), "scan.pdf")
    assert documentos.paginas_para_vision(escaneado) == [1]
    with pytest.raises(ValueError):
        documentos.extraer_texto(b"x", "c.xls")


# --- Demo completa -----------------------------------------------------------------------------------
def test_carga_completa_de_la_demo(motor):
    r = demo.cargar(motor)
    assert r["xml"]["nuevos"] == 521 and r["xml"]["errores"] == []
    # MAN1031 y MAN1032 son copias de otras facturas con el mismo CUFE: se guardan y se marcan
    assert r["xml"]["cufe_repetido"] == 2
    with motor.connect() as cx:
        marcadas = set(cx.execute(select(facturas_fe.c.numero).where(facturas_fe.c.cufe_repetido)).scalars())
    assert {"MAN1031", "MAN1032"} <= marcadas
    assert _contar(motor, facturas_fe, facturas_fe.c.direccion == "recibida") == 461
    assert _contar(motor, facturas_fe, facturas_fe.c.direccion == "emitida") == 60
    assert _contar(motor, lineas_fe) >= 521
    assert r["pagos"]["filas"] == 464 and _contar(motor, pagos_proveedor) == 464
    assert r["remisiones"]["filas"] == 63 and _contar(motor, remisiones) == 63
    assert r["recaudos"]["cargado"] and r["recaudos"]["nit_completados"] == r["recaudos"]["filas"]
    assert _contar(motor, recaudos) == r["recaudos"]["filas"]
    assert r["contratos"] == 3 and _contar(motor, items_contractuales) == 3
    # procedencia: cada pago apunta a su archivo y fila
    with motor.connect() as cx:
        p = cx.execute(select(pagos_proveedor).order_by(pagos_proveedor.c.id)).mappings().first()
    assert p["ubicacion"] == "fila 2" and p["archivo_id"]
    # volver a cargar no duplica nada
    assert demo.cargar(motor)["xml"]["duplicados"] == 521
    assert _contar(motor, contratos) == 3 and _contar(motor, items_contractuales) == 3


def test_terminos_guardan_la_clausula(motor):
    demo.cargar(motor)
    with motor.connect() as cx:
        vol = cx.execute(select(terminos_contractuales).where(
            terminos_contractuales.c.tipo == "descuento_volumen")).mappings().one()
        flete = cx.execute(select(items_contractuales).where(
            items_contractuales.c.item_id == "FLETE_PAL_BUN")).mappings().one()
        tipos = set(cx.execute(select(terminos_contractuales.c.tipo)).scalars())
    assert vol["valor"]["umbral"] == 40 and vol["clausula"] == "CUARTA"
    assert vol["texto_clausula"].startswith("CUARTA. DESCUENTO POR VOLUMEN")
    assert flete["precio_unitario"] == 1850000 and not flete["incluye_iva"]
    assert {"pronto_pago", "plazo_pago", "facturar_remision", "precio", "vigencia"} <= tipos


def test_pagos_sin_columnas_requeridas_no_se_cargan(motor):
    r = conectores.cargar_pagos(motor, b"factura,valor\nX-1,100\n", "p.csv")
    assert not r["cargado"] and set(r["informe"]["faltan_campos"]) == {"nit", "fecha_pago"}
    assert _contar(motor, t_archivos) == 0


def test_pagos_excluyen_filas_malas_y_aceptan_mapeo_del_cliente(motor):
    csv = ("Doc cruce;Tercero;Fecha egreso;Valor girado\n"
           "F-1;900.111.222-1;15/02/2026;$ 2.201.500\n"
           "F-2;900111222;;100\n"
           "F-3;900111222;16/02/2026;0\n").encode()
    mapeo = {"factura": "Doc cruce", "nit": "Tercero", "fecha_pago": "Fecha egreso", "valor": "Valor girado"}
    r = conectores.cargar_pagos(motor, csv, "egresos.csv", mapeo=mapeo)
    assert r["cargado"] and r["filas"] == 1
    with motor.connect() as cx:
        p = cx.execute(select(pagos_proveedor)).mappings().one()
    assert (p["nit"], p["valor"], p["fecha_pago"]) == ("900111222", 2201500.0, date(2026, 2, 15))
