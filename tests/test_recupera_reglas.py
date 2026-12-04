"""Paso 4 de Recupera: las 8 reglas, sin Claude.

1. Pruebas unitarias por regla sobre un contexto armado a mano (sin base de datos).
2. La demo completa: 28 de 28 fugas, COP 200.809.772, cero falsos positivos, recuperable y en riesgo separados.
"""
import json
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from ontara import reglas as reglas_ontara
from ontara.recupera import auditoria, demo, hallazgos, ontologia
from ontara.recupera.contexto import Contexto, Contrato
from ontara.recupera.reglas import (cartera_riesgo, casi_duplicada, descuento_volumen, despacho_sin_facturar,
                                    iva_mal_liquidado, pago_duplicado, precio_compra, pronto_pago, venta_bajo_contrato)

EMP, PROV, CLI = "901555123", "900111222", "860222333"
P = reglas_ontara.parametros_base("recupera")
D = date


# --- Contexto armado a mano -------------------------------------------------------------------------
class Armador:
    def __init__(self):
        self.fac, self.lin, self.pag, self.rem, self.rec, self.contratos = [], [], [], [], [], []

    def contrato(self, lado, nit, items, terminos=None, desde=D(2026, 1, 1), hasta=D(2026, 12, 31), cid=1):
        its = [dict(id=cid * 10 + i, item_id=f"IT{i}", descripcion=d, unidad="UND", precio_unitario=pr,
                    incluye_iva=False, excluido_iva=exc, recurrente=True, clausula="2", archivo_id=None)
               for i, (d, pr, exc) in enumerate(items)]
        ter = {k: [dict(id=100 + i, tipo=k, valor=v, clausula="4", texto_clausula=None, archivo_id=None)]
               for i, (k, v) in enumerate((terminos or {}).items())}
        self.contratos.append(Contrato(cid, f"C-{cid}", nit, lado, desde, hasta, its, ter))
        return its

    def factura(self, numero, fecha, direccion="recibida", nit=PROV, lineas=(), total=None, tipo="factura",
                remision=None, cufe=None, vence=None, ref=None, iva=None):
        fid = len(self.fac) + 1
        sub = sum(c * p for _, c, p, _ in lineas)
        self.fac.append(dict(id=fid, numero=numero, num_norm=numero.replace("-", "").upper(), tipo=tipo,
                             direccion=direccion, nit_emisor=nit if direccion == "recibida" else EMP,
                             nit_receptor=EMP if direccion == "recibida" else nit, fecha_emision=fecha,
                             fecha_vencimiento=vence, subtotal=sub, total=total if total is not None else sub,
                             remision=remision, cufe=cufe, factura_referencia=ref, archivo_id=None,
                             impuestos_detalle=iva))
        for i, (desc, cant, precio, item) in enumerate(lineas, start=1):
            self.lin.append(dict(id=len(self.lin) + 1, factura_id=fid, linea=i, descripcion=desc, cantidad=cant,
                                 unidad="UND", precio_unitario=precio, valor=cant * precio,
                                 item_contractual_id=item, numero=numero, direccion=direccion, tipo=tipo,
                                 nit_emisor=self.fac[-1]["nit_emisor"], nit_receptor=self.fac[-1]["nit_receptor"],
                                 fecha_emision=fecha, ubicacion=f"cac:InvoiceLine[{i}]"))
        return fid

    def pago(self, factura, fecha, valor, nit=PROV):
        self.pag.append(dict(id=len(self.pag) + 1, factura=factura, num_norm=factura.replace("-", "").upper(),
                             nit=nit, fecha_pago=fecha, valor=valor, archivo_id=None, ubicacion=None))

    def contexto(self, desde=D(2026, 1, 1), hasta=D(2026, 6, 30), corte=D(2026, 7, 15), cartera=None,
                 gestionados=()):
        def df(filas, cols):
            return pd.DataFrame(filas) if filas else pd.DataFrame(columns=cols)
        rec = df(self.rec, ["factura", "num_norm", "fecha_pago", "valor"])
        return Contexto(EMP, desde, hasta, corte, dict(P), df(self.fac, ["id"]),
                        df(self.lin, ["factura_id", "item_contractual_id"]), self.contratos,
                        df(self.pag, ["nit", "num_norm", "fecha_pago", "valor"]),
                        df(self.rem, ["remision", "fecha", "nit", "cantidad"]), rec, cartera, set(gestionados))


# --- 1. Precio distinto al pactado --------------------------------------------------------------------
def test_precio_mayor_al_pactado_con_iva():
    a = Armador()
    (it,) = a.contrato("compra", PROV, [("Flete Palmira - Buenaventura", 1_850_000, False)])
    a.factura("TRA-1", D(2026, 2, 1), lineas=[("Flete", 1, 1_950_000, it["id"])])
    a.factura("TRA-2", D(2026, 2, 2), lineas=[("Flete", 1, 1_850_000, it["id"])])
    a.factura("TRA-3", D(2026, 2, 3), lineas=[("Flete", 1, 1_800_000, it["id"])])   # más barato: no es fuga
    (h,) = precio_compra.detectar(a.contexto())
    assert (h.referencia, h.monto, h.nit) == ("TRA-1", 119_000, PROV)
    assert {e["tipo"] for e in h.evidencia} == {"factura", "linea", "clausula", "calculo"}


def test_precio_sin_iva_si_el_item_esta_excluido_y_fuera_de_vigencia_no_cuenta():
    a = Armador()
    (it,) = a.contrato("compra", PROV, [("Maracuyá", 2_900, True)], hasta=D(2026, 3, 31))
    a.factura("F-1", D(2026, 2, 1), lineas=[("Maracuyá", 1000, 3_000, it["id"])])
    a.factura("F-2", D(2026, 5, 1), lineas=[("Maracuyá", 1000, 3_500, it["id"])])   # contrato vencido
    (h,) = precio_compra.detectar(a.contexto())
    assert (h.referencia, h.monto) == ("F-1", 100_000)


# --- 2. Descuento por volumen ---------------------------------------------------------------------------
def _volumen(a, viajes, mes=3):
    (it,) = a.contrato("compra", PROV, [("Flete", 1_850_000, False)],
                       {"descuento_volumen": {"umbral": 40, "comparador": ">", "porcentaje": 5}})
    for i in range(viajes):
        a.factura(f"TRA-{mes}{i:03d}", D(2026, mes, 1 + i % 28), lineas=[("Flete", 1, 1_850_000, it["id"])],
                  total=2_201_500)


def test_volumen_sobre_el_umbral_sin_nota_credito():
    a = Armador()
    _volumen(a, 44)
    (h,) = descuento_volumen.detectar(a.contexto())
    assert h.monto == round(44 * 2_201_500 * 0.05) and "2026-03" in h.referencia


def test_volumen_en_el_umbral_o_con_nota_credito_no_es_fuga():
    a = Armador()
    _volumen(a, 40)
    assert descuento_volumen.detectar(a.contexto()) == []
    b = Armador()
    _volumen(b, 44)
    b.factura("NC-1", D(2026, 4, 10), tipo="nota_credito", total=44 * 2_201_500 * 0.05)
    assert descuento_volumen.detectar(b.contexto()) == []


def test_volumen_espera_el_plazo_de_la_nota_credito():
    a = Armador()
    _volumen(a, 44, mes=6)
    assert descuento_volumen.detectar(a.contexto(corte=D(2026, 7, 15))) == []   # vence el 15 de julio
    assert len(descuento_volumen.detectar(a.contexto(corte=D(2026, 7, 16)))) == 1


# --- 3. Pronto pago ---------------------------------------------------------------------------------------
def test_pronto_pago_no_tomado():
    a = Armador()
    (it,) = a.contrato("compra", PROV, [("Urea", 165_000, False)],
                       {"pronto_pago": {"dias_max": 10, "porcentaje": 2}})
    a.factura("AGR-1", D(2026, 2, 1), lineas=[("Urea", 10, 165_000, it["id"])], total=1_963_500)
    a.factura("AGR-2", D(2026, 2, 1), lineas=[("Urea", 10, 165_000, it["id"])], total=1_963_500)
    a.factura("AGR-3", D(2026, 2, 1), lineas=[("Urea", 10, 165_000, it["id"])], total=1_963_500)
    a.pago("AGR-1", D(2026, 2, 8), 1_963_500)            # a tiempo y completo: fuga
    a.pago("AGR-2", D(2026, 2, 8), 1_924_230)            # a tiempo y con el 2 % descontado: bien
    a.pago("AGR-3", D(2026, 2, 25), 1_963_500)           # fuera del plazo: no aplica
    (h,) = pronto_pago.detectar(a.contexto())
    assert (h.referencia, h.monto) == ("AGR-1", 39_270)


# --- 4. Pago duplicado ----------------------------------------------------------------------------------
def test_pago_duplicado_y_abonos():
    a = Armador()
    a.factura("EMP-1", D(2026, 3, 1), lineas=[("Bolsas", 1, 1_000_000, None)])
    a.factura("EMP-2", D(2026, 3, 1), lineas=[("Bolsas", 1, 1_000_000, None)])
    a.pago("EMP-1", D(2026, 3, 10), 1_000_000)
    a.pago("EMP1", D(2026, 7, 20), 1_000_000)            # mismo número escrito distinto, después del corte
    a.pago("EMP-2", D(2026, 3, 10), 600_000)             # dos abonos que suman el total: no es duplicado
    a.pago("EMP-2", D(2026, 3, 20), 400_000)
    (h,) = pago_duplicado.detectar(a.contexto())
    assert (h.referencia, h.monto) == ("EMP-1", 1_000_000)


# --- 5. Casi duplicada ------------------------------------------------------------------------------------
def test_casi_duplicada_y_fletes_recurrentes_no():
    a = Armador()
    (it,) = a.contrato("compra", PROV, [("Flete", 1_850_000, False)])
    for dia in (2, 5, 9):                                  # fletes iguales con contrato: recurrentes
        a.factura(f"TRA-{dia}", D(2026, 3, dia), lineas=[("Flete Palmira", 1, 1_850_000, it["id"])])
    a.factura("MAN-1003", D(2026, 4, 20), nit="830999000", lineas=[("Mantenimiento preventivo", 1, 7_605_000, None)])
    a.factura("MAN1031", D(2026, 4, 26), nit="830999000", lineas=[("Mantenimiento  preventivo", 1, 7_605_000, None)])
    a.factura("MAN-1040", D(2026, 6, 1), nit="830999000", lineas=[("Mantenimiento preventivo", 1, 7_605_000, None)])
    (h,) = casi_duplicada.detectar(a.contexto())
    assert (h.referencia, h.monto, h.requiere_decision) == ("MAN1031", 7_605_000, True)


def test_sin_excluir_recurrentes_los_fletes_serian_falsas_alarmas():
    a = Armador()
    (it,) = a.contrato("compra", PROV, [("Flete", 1_850_000, False)])
    for dia in (2, 5, 9):
        a.factura(f"TRA-{dia}", D(2026, 3, dia), lineas=[("Flete Palmira", 1, 1_850_000, it["id"])])
    ctx = a.contexto()
    ctx.parametros["casi_duplicada_excluir_recurrentes"] = False
    assert len(casi_duplicada.detectar(ctx)) == 2


# --- 6. Venta por debajo del contrato -------------------------------------------------------------------
def test_venta_por_debajo_del_contrato():
    a = Armador()
    (it,) = a.contrato("venta", CLI, [("Pulpa de maracuyá", 8_400, True)])
    a.factura("LCE-1", D(2026, 2, 1), "emitida", CLI, [("Pulpa", 3000, 8_100, it["id"])])
    a.factura("LCE-2", D(2026, 2, 1), "emitida", CLI, [("Pulpa", 3000, 8_400, it["id"])])
    (h,) = venta_bajo_contrato.detectar(a.contexto())
    assert (h.referencia, h.monto, h.nit) == ("LCE-1", 900_000, CLI)


# --- 7. Despacho sin facturar -----------------------------------------------------------------------------
def test_despacho_sin_facturar_despues_del_plazo_habil():
    a = Armador()
    a.contrato("venta", CLI, [("Pulpa", 8_400, True)],
               {"facturar_remision": {"facturar_cada_remision": True, "plazo_dias_habiles": 5}})
    a.factura("LCE-1", D(2026, 3, 2), "emitida", CLI, [("Pulpa", 1000, 8_400, None)], remision="REM-1")
    a.rem += [dict(id=1, remision="REM-1", fecha=D(2026, 3, 1), nit=CLI, producto=None, cantidad=1000),
              dict(id=2, remision="REM-2", fecha=D(2026, 3, 8), nit=CLI, producto=None, cantidad=2500),
              dict(id=3, remision="REM-3", fecha=D(2026, 3, 8), nit="900444555", producto=None, cantidad=10)]
    (h,) = despacho_sin_facturar.detectar(a.contexto())
    assert (h.referencia, h.monto) == ("REM-2", 21_000_000)
    # viernes 10 de julio + 5 días hábiles = viernes 17: con corte del 15 aún no vence
    a.rem = [dict(id=4, remision="REM-4", fecha=D(2026, 7, 10), nit=CLI, producto=None, cantidad=1)]
    assert despacho_sin_facturar.detectar(a.contexto(hasta=D(2026, 7, 31))) == []


# --- 8. Cartera en riesgo ---------------------------------------------------------------------------------
def test_cartera_vencida_sin_gestion():
    a = Armador()
    a.factura("LCE-1", D(2026, 3, 1), "emitida", CLI, [("Pulpa", 1, 10_000_000, None)], vence=D(2026, 3, 31))
    a.factura("LCE-2", D(2026, 3, 1), "emitida", CLI, [("Pulpa", 1, 5_000_000, None)], vence=D(2026, 3, 31))
    a.factura("LCE-3", D(2026, 6, 1), "emitida", CLI, [("Pulpa", 1, 5_000_000, None)], vence=D(2026, 7, 1))
    a.factura("LCE-4", D(2026, 3, 1), "emitida", CLI, [("Pulpa", 1, 8_000_000, None)], vence=D(2026, 3, 31))
    a.rec += [dict(factura="LCE-2", num_norm="LCE2", fecha_pago=D(2026, 4, 1), valor=5_000_000),
              dict(factura="LCE-4", num_norm="LCE4", fecha_pago=D(2026, 4, 1), valor=3_000_000)]
    res = {h.referencia: h.monto for h in cartera_riesgo.detectar(a.contexto())}
    assert res == {"LCE-1": 10_000_000, "LCE-4": 5_000_000}           # LCE-3 aún no pasa los 60 días
    assert cartera_riesgo.detectar(a.contexto(gestionados={CLI})) == []   # con cobro ejecutado en Cartera


def test_cartera_usa_el_reporte_de_cartera_si_existe():
    a = Armador()
    reporte = pd.DataFrame([dict(nit=CLI, numero="F-9", fecha_vencimiento=D(2026, 4, 1), saldo=7_000_000),
                            dict(nit=CLI, numero="F-8", fecha_vencimiento=D(2026, 7, 1), saldo=1_000_000)])
    (h,) = cartera_riesgo.detectar(a.contexto(cartera=reporte))
    assert (h.referencia, h.monto) == ("F-9", 7_000_000)


# --- La demo de punta a punta (sin Claude) ------------------------------------------------------------------
SEMBRADAS = json.loads((Path(__file__).resolve().parent.parent / "fixtures" / "recupera_demo" / "datos" /
                        "_fugas_sembradas.json").read_text(encoding="utf-8"))
TIPO = {"Precio distinto al pactado": "precio_compra", "Pago duplicado": "pago_duplicado",
        "Casi duplicado": "casi_duplicada", "Venta por debajo del contrato": "venta_bajo_contrato",
        "Despacho sin facturar": "despacho_sin_facturar", "Cartera vencida sin gestion": "cartera_riesgo"}
MESES = {"marzo": "03"}


def _clave_sembrada(s):
    if s["tipo"] == "Descuento no aplicado":
        if s["factura"].startswith("Fletes"):
            mes = MESES[s["factura"].split()[1]]
            return ("descuento_volumen", f"2026-{mes}")
        return ("pronto_pago", s["factura"])
    return (TIPO[s["tipo"]], s["factura"])


def _clave_hallazgo(h):
    if h["tipo"] == "descuento_volumen":
        return ("descuento_volumen", h["referencia"].rsplit(" ", 1)[-1])
    return (h["tipo"], h["referencia"])


@pytest.fixture
def demo_auditada(motor, tmp_path, monkeypatch):
    monkeypatch.setenv("ONTARA_ARCHIVOS_DIR", str(tmp_path / "archivos"))
    demo.cargar(motor)
    aud = ontologia.crear_auditoria(motor, *demo.PERIODO, demo.CORTE)
    return motor, aud, auditoria.ejecutar(motor, aud)


def test_demo_28_de_28_sin_falsos_positivos(demo_auditada):
    motor, aud, r = demo_auditada
    from sqlalchemy import select
    from ontara.recupera.tablas import hallazgos as th
    with motor.connect() as cx:
        filas = [dict(f) for f in cx.execute(select(th)).mappings()]
    encontrados = {_clave_hallazgo(h): h["monto"] for h in filas}
    esperados = {_clave_sembrada(s): s["monto"] for s in SEMBRADAS}
    assert len(esperados) == 28
    assert encontrados == esperados                     # mismas 28, mismos montos, nada más
    assert sum(encontrados.values()) == 200_809_772
    assert r["totales"] == {"recuperable": 96_859_772.0, "en_riesgo": 103_950_000.0, "impuestos": 0.0}
    assert all(h["estado"] == "detectado" for h in filas)


def test_demo_cada_hallazgo_trae_su_evidencia(demo_auditada):
    motor, aud, _ = demo_auditada
    from sqlalchemy import select
    from ontara.recupera.tablas import hallazgos as th
    with motor.connect() as cx:
        ids = list(cx.execute(select(th.c.id, th.c.tipo)))
    for hid, tipo in ids:
        tipos = {e["tipo"] for e in hallazgos.detalle(motor, hid)["evidencias"]}
        assert "calculo" in tipos
        if tipo in ("precio_compra", "descuento_volumen", "pronto_pago", "venta_bajo_contrato",
                    "despacho_sin_facturar"):
            assert "clausula" in tipos, tipo


def test_demo_volver_a_auditar_no_duplica(demo_auditada):
    motor, aud, _ = demo_auditada
    otra = ontologia.crear_auditoria(motor, *demo.PERIODO, demo.CORTE)
    r = auditoria.ejecutar(motor, otra)
    assert r["hallazgos"] == 28 and r["nuevos"] == 0


def test_demo_casi_duplicados_pasan_por_el_decisor(demo_auditada, motor):
    motor, aud, r = demo_auditada
    assert r["dudosos"] == 2
    vistos = []

    def decidir(candidatos):
        vistos.extend((c.referencia, c.requiere_decision) for c in candidatos)
        return []                       # el decisor rechaza todo: solo puede quitar los dudosos
    otra = ontologia.crear_auditoria(motor, *demo.PERIODO, demo.CORTE)
    r2 = auditoria.ejecutar(motor, otra, decidir=decidir)
    assert sorted(ref for ref, dudoso in vistos if dudoso) == ["MAN1031", "MAN1032"]
    assert r2["revisados"] == len(vistos) > 2      # también ve los de monto alto
    assert r2["hallazgos"] == 26


# --- 9. IVA mal liquidado -----------------------------------------------------------------------------
def _iva(base, tarifa, valor):
    return {"encabezado": [{"esquema": "01", "nombre": "IVA", "base": base, "tarifa": tarifa, "valor": valor}],
            "iva_lineas": round(base * tarifa / 100, 2)}


def test_iva_cobrado_de_mas_y_bien_liquidado():
    a = Armador()
    a.factura("PAP-1", D(2026, 3, 1), lineas=[("Papelería", 8, 80_932, None)], iva=_iva(647_456, 19, 135_318.30))
    a.factura("PAP-2", D(2026, 3, 2), lineas=[("Papelería", 8, 80_932, None)], iva=_iva(647_456, 19, 123_016.64))
    a.factura("PAP-3", D(2026, 3, 3), lineas=[("Papelería", 8, 80_932, None)], iva=_iva(647_456, 19, 120_000))  # de menos
    a.factura("V-1", D(2026, 3, 4), direccion="emitida", iva=_iva(100_000, 19, 25_000))                       # venta
    (h,) = iva_mal_liquidado.detectar(a.contexto())
    assert (h.tipo, h.referencia, h.monto, h.nit) == ("iva_mal_liquidado", "PAP-1", 12_302, PROV)
    assert h.evidencia[-1]["calculo"]["valores"]["iva_correcto"] == 123_016.64


def test_iva_sin_detalle_no_se_evalua():
    a = Armador()
    a.factura("F-1", D(2026, 3, 1), lineas=[("Algo", 1, 100, None)])
    assert iva_mal_liquidado.detectar(a.contexto()) == []
