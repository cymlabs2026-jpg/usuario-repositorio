"""Parser DIAN contra las 500 facturas de prueba en AttachedDocument (fixtures/recupera_dian_500/).

Son ficticias pero siguen el anexo técnico: extensiones DIAN, CUFE SHA-384, PartyTaxScheme con DV, impuestos por
línea y la respuesta de validación dentro del contenedor. Cada una debe coincidir con indice_facturas.csv.
"""
import csv
from pathlib import Path

import pytest

from ontara.recupera import conectores, fe_dian
from ontara.recupera.ontologia import fijar_empresa

D = Path(__file__).resolve().parent.parent / "fixtures" / "recupera_dian_500"
INDICE = {r["archivo"]: r for r in csv.DictReader(open(D / "indice_facturas.csv", encoding="utf-8"))}


def test_las_500_coinciden_con_el_indice():
    assert len(INDICE) == 500
    distintas = []
    for archivo, r in INDICE.items():
        d = fe_dian.leer((D / "xml" / archivo).read_bytes())
        obtenido = (d.numero, d.cufe, d.fecha_emision.isoformat(), d.nit_emisor, d.nit_receptor,
                    round(d.subtotal, 2), round(d.impuestos or 0, 2), round(d.total, 2), d.en_contenedor)
        esperado = (r["numero"], r["cufe"], r["fecha"], r["nit_proveedor"], "901555123",
                    float(r["subtotal"]), float(r["iva"]), float(r["total"]), True)
        if obtenido != esperado:
            distintas.append(archivo)
    assert distintas == []


def test_lineas_y_vencimiento_de_un_flete_con_sobreprecio():
    d = fe_dian.leer((D / "xml" / "ad9001112222600001586.xml").read_bytes())
    (ln,) = d.lineas
    assert (ln.descripcion, ln.cantidad, ln.unidad, ln.precio_unitario) == (
        "Flete tractomula Palmira - Buenaventura", 1.0, "VJE", 1950000.0)
    assert d.fecha_vencimiento is not None and d.nombre_emisor == "TRANSPORTES DEL VALLE S.A.S."


@pytest.fixture(autouse=True)
def carpeta_archivos(tmp_path, monkeypatch):
    monkeypatch.setenv("ONTARA_ARCHIVOS_DIR", str(tmp_path / "archivos"))
    monkeypatch.delenv("ONTARA_BUCKET", raising=False)


def test_carga_de_las_500(motor):
    fijar_empresa(motor, "901555123", "Agroindustrial La Ceiba S.A.S.")
    docs = [(p.name, p.read_bytes()) for p in sorted((D / "xml").glob("*.xml"))]
    r = conectores.cargar_xml(motor, docs)
    assert (r["nuevos"], r["duplicados"], r["errores"]) == (500, 0, [])
    assert conectores.cargar_xml(motor, docs[:10])["duplicados"] == 10
