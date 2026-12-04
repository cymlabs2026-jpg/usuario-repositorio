"""Paso 2 de Recupera: tablas, empresa, terceros, auditorías y ciclo de vida de los hallazgos."""
from datetime import date

import pytest
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError

from ontara import db
from ontara.recupera import hallazgos as H
from ontara.recupera import ontologia as O
from ontara.recupera.tablas import facturas_fe, hallazgo_eventos, hallazgos as tabla_hallazgos

TABLAS = {"empresa", "terceros", "archivos", "contratos", "items_contractuales", "terminos_contractuales",
          "facturas_fe", "lineas_fe", "pagos_proveedor", "remisiones", "auditorias", "uso_claude", "hallazgos",
          "evidencias", "reclamos", "recuperaciones", "hallazgo_eventos"}

EVIDENCIA = [{"tipo": "calculo", "descripcion": "(1.950.000 - 1.850.000) x 1 x 1,19",
              "calculo": {"formula": "(precio - pactado) * cantidad * (1 + iva)", "resultado": 119000}}]


@pytest.fixture
def base(motor):
    O.fijar_empresa(motor, "901555123", "Agroindustrial La Ceiba S.A.S.")
    O.guardar_tercero(motor, "900111222", "Transportes del Valle S.A.S.", es_proveedor=True)
    aud = O.crear_auditoria(motor, date(2026, 1, 1), date(2026, 6, 30), date(2026, 7, 15), tope_costo_usd=5)
    return motor, aud


def _nuevo(motor, aud, referencia="TRA-1007", tipo="precio_compra", monto=119000):
    hid, _ = H.registrar(motor, aud, tipo, referencia, monto, EVIDENCIA, nit_tercero="900111222")
    return hid


def test_crea_las_tablas_sin_tocar_las_existentes(motor):
    nombres = set(inspect(motor).get_table_names())
    assert TABLAS <= nombres
    assert {"facturas", "recaudos", "clientes", "decisiones"} <= nombres   # Cartera sigue igual


def test_crear_motor_dos_veces_no_falla(tmp_path):
    url = f"sqlite:///{tmp_path / 'c.db'}"
    db.crear_motor(url)
    db.crear_motor(url)


def test_empresa_es_una_sola_fila(motor):
    O.fijar_empresa(motor, "901555123", "La Ceiba")
    O.fijar_empresa(motor, "901555123", "Agroindustrial La Ceiba S.A.S.", tarifas={"recuperable_pct": 25})
    e = O.obtener_empresa(motor)
    assert e["nombre"] == "Agroindustrial La Ceiba S.A.S." and e["tarifas"] == {"recuperable_pct": 25}


def test_terceros_acumulan_roles(motor):
    O.guardar_tercero(motor, "860222333", "Distribuidora Andina S.A.", es_cliente=True)
    O.guardar_tercero(motor, "860222333", "", es_proveedor=True)
    with motor.connect() as cx:
        t = cx.execute(select(O.terceros)).mappings().one()
    assert t["es_cliente"] and t["es_proveedor"] and t["nombre"] == "Distribuidora Andina S.A."


def test_numero_normalizado():
    assert O.normalizar_numero(" man-1031 ") == "MAN1031"
    assert O.normalizar_numero("TRA 1007") == O.normalizar_numero("tra-1007")


def test_cufe_no_se_repite(motor):
    fila = dict(cufe="abc", direccion="recibida", numero="TRA-1", numero_normalizado="TRA1", nit_emisor="1",
                nit_receptor="2", fecha_emision=date(2026, 1, 1), total=10.0)
    with motor.begin() as cx:
        cx.execute(facturas_fe.insert().values(**fila))
    with pytest.raises(IntegrityError):
        with motor.begin() as cx:
            cx.execute(facturas_fe.insert().values(**fila))


def test_auditoria_valida_fechas(motor):
    with pytest.raises(ValueError):
        O.crear_auditoria(motor, date(2026, 6, 30), date(2026, 1, 1), date(2026, 7, 15))
    with pytest.raises(ValueError):
        O.crear_auditoria(motor, date(2026, 1, 1), date(2026, 6, 30), date(2026, 6, 1))


def test_registrar_no_duplica_la_misma_fuga(base):
    motor, aud = base
    a, nuevo_a = H.registrar(motor, aud, "precio_compra", "TRA-1007", 119000, EVIDENCIA, "900111222")
    b, nuevo_b = H.registrar(motor, aud, "precio_compra", "TRA-1007", 119000, EVIDENCIA, "900111222")
    assert a == b and nuevo_a and not nuevo_b
    d = H.detalle(motor, a)
    assert d["estado"] == "detectado" and d["categoria"] == "recuperable" and len(d["evidencias"]) == 1


def test_registrar_exige_evidencia_y_monto(base):
    motor, aud = base
    with pytest.raises(ValueError):
        H.registrar(motor, aud, "precio_compra", "X", 100, [])
    with pytest.raises(ValueError):
        H.registrar(motor, aud, "precio_compra", "X", -1, EVIDENCIA)
    with pytest.raises(ValueError):
        H.registrar(motor, aud, "inventado", "X", 1, EVIDENCIA)


def test_no_se_valida_sin_ver_la_evidencia(base):
    motor, aud = base
    hid = _nuevo(motor, aud)
    with pytest.raises(ValueError, match="evidencia"):
        H.cambiar_estado(motor, hid, "validar", "ana@cmlabs", "analista")
    H.registrar_vista(motor, hid, "otro@cmlabs", "analista")       # otra persona la vio: no basta
    with pytest.raises(ValueError, match="evidencia"):
        H.cambiar_estado(motor, hid, "validar", "ana@cmlabs", "analista")
    H.registrar_vista(motor, hid, "ana@cmlabs", "analista")
    assert H.cambiar_estado(motor, hid, "validar", "ana@cmlabs", "analista") == "validado"


def test_el_gerente_del_cliente_no_valida(base):
    motor, aud = base
    hid = _nuevo(motor, aud)
    H.registrar_vista(motor, hid, "gerente@ceiba", "gerente")
    with pytest.raises(ValueError, match="rol"):
        H.cambiar_estado(motor, hid, "validar", "gerente@ceiba", "gerente")


def test_ciclo_completo_hasta_honorario(base):
    motor, aud = base
    hid = _nuevo(motor, aud)
    H.registrar_vista(motor, hid, "ana", "analista")
    H.cambiar_estado(motor, hid, "validar", "ana", "analista")
    assert H.cambiar_estado(motor, hid, "presentar", "ana", "analista") == "presentado"
    with pytest.raises(ValueError, match="reclamo"):
        H.cambiar_estado(motor, hid, "reclamar", "ana", "analista")
    H.registrar_reclamo(motor, hid, date(2026, 8, 1), "ana", canal="correo", carta="Señores...")
    H.cambiar_estado(motor, hid, "reclamar", "ana", "analista")
    H.cambiar_estado(motor, hid, "aceptar", "gerente@ceiba", "gerente")
    with pytest.raises(ValueError, match="recuperado"):
        H.cambiar_estado(motor, hid, "cobrar", "ana", "analista")
    H.registrar_recuperacion(motor, hid, "nota_credito", 119000, date(2026, 8, 20), "ana", soporte="NC-88")
    H.cambiar_estado(motor, hid, "cobrar", "ana", "analista")
    assert H.cambiar_estado(motor, hid, "facturar_honorario", "ana", "analista") == "honorario_facturado"
    eventos = [e["evento"] for e in H.detalle(motor, hid)["eventos"]]
    assert eventos[0] == "detectar" and eventos[-1] == "facturar_honorario" and "ver" in eventos


def test_no_se_salta_estados(base):
    motor, aud = base
    hid = _nuevo(motor, aud)
    with pytest.raises(ValueError, match="estado"):
        H.cambiar_estado(motor, hid, "presentar", "ana", "analista")


def test_descartar_con_motivo_antes_de_cobrar(base):
    motor, aud = base
    hid = _nuevo(motor, aud)
    with pytest.raises(ValueError, match="motivo"):
        H.cambiar_estado(motor, hid, "descartar", "ana", "analista")
    with pytest.raises(ValueError, match="comentario"):
        H.cambiar_estado(motor, hid, "descartar", "ana", "analista", motivo="otro")
    assert H.cambiar_estado(motor, hid, "descartar", "ana", "analista", motivo="pactado_aparte") == "descartado"
    assert H.detalle(motor, hid)["motivo_descarte"] == "pactado_aparte"
    with pytest.raises(ValueError):
        H.cambiar_estado(motor, hid, "validar", "ana", "analista")


def test_no_se_descarta_lo_cobrado(base):
    motor, aud = base
    hid = _nuevo(motor, aud)
    with motor.begin() as cx:
        cx.execute(tabla_hallazgos.update().values(estado="cobrado"))
    with pytest.raises(ValueError, match="estado"):
        H.cambiar_estado(motor, hid, "descartar", "ana", "analista", motivo="no_es_fuga")


def test_totales_separan_cartera_en_riesgo(base):
    motor, aud = base
    _nuevo(motor, aud, "TRA-1007")
    _nuevo(motor, aud, "LCE-5009", tipo="cartera_riesgo", monto=36450000)
    descartado = _nuevo(motor, aud, "TRA-1029")
    H.cambiar_estado(motor, descartado, "descartar", "ana", "analista", motivo="no_es_fuga")
    t = H.totales(motor, aud)
    assert t == {"recuperable": 119000.0, "en_riesgo": 36450000.0, "impuestos": 0.0}


def test_bitacora_sin_montos(base):
    motor, aud = base
    hid = _nuevo(motor, aud)
    H.registrar_recuperacion(motor, hid, "dinero", 119000, date(2026, 8, 1), "ana")
    with motor.connect() as cx:
        detalles = [d for (d,) in cx.execute(select(hallazgo_eventos.c.detalle)) if d]
    assert detalles and not any("119" in d for d in detalles)
