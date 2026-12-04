"""Paso 5: integración con Claude, sin gastar tokens.

`APIFalsa` imita el SDK de Anthropic (messages.create, count_tokens, beta.messages.create y la Batch API) y
responde con salidas grabadas. Se revisa: costo y registro en uso_claude, reintento y revisión humana, tope de
costo, Batch API, seudónimos (ningún NIT ni nombre real sale hacia Claude) y la demo completa (28 de 28).
"""
import json
import re
from datetime import date as D
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import insert, select

from ontara.recupera import archivos, auditoria, demo, ontologia
from ontara.recupera.claude import etapas
from ontara.recupera.claude.cliente import ClienteClaude, TopeAlcanzado
from ontara.recupera.claude.seudonimos import Seudonimos
from ontara.recupera.tablas import auditorias, contratos, facturas_fe, hallazgos, lineas_fe, uso_claude

DEMO = Path(__file__).resolve().parent.parent / "fixtures" / "recupera_demo" / "datos"
SEMBRADAS = json.loads((DEMO / "_fugas_sembradas.json").read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def carpeta_archivos(tmp_path, monkeypatch):
    monkeypatch.setenv("ONTARA_ARCHIVOS_DIR", str(tmp_path / "archivos"))
    monkeypatch.delenv("ONTARA_BUCKET", raising=False)
    monkeypatch.setattr("ontara.recupera.claude.cliente.time.sleep", lambda s: None)   # sin esperar los batch


# --- API falsa ------------------------------------------------------------------------------------------
def _msg(datos, modelo, entrada=1000, salida=200, cw=0, cr=0, stop="end_turn"):
    texto = datos if isinstance(datos, str) else json.dumps(datos, ensure_ascii=False)
    return SimpleNamespace(content=[SimpleNamespace(type="text", text=texto)], stop_reason=stop, model=modelo,
                           usage=SimpleNamespace(input_tokens=entrada, output_tokens=salida,
                                                 cache_creation_input_tokens=cw, cache_read_input_tokens=cr))


def etapa_de(params) -> str:
    sistema = params["system"][0]["text"]
    return next(n for n in ("extraer_terminos", "clasificar_lineas", "decidir_dudosos", "explicar_hallazgo",
                            "resumen_ejecutivo") if sistema == etapas.prompt(n))


def json_de(params):
    """El JSON del mensaje (el primer bloque; en un reintento, después va la nota de corrección)."""
    c = params["messages"][0]["content"]
    return json.loads(c if isinstance(c, str) else c[0]["text"])


def contenido_de(params) -> str:
    c = params["messages"][0]["content"]
    return c if isinstance(c, str) else "\n".join(b.get("text", "") for b in c)


class APIFalsa:
    def __init__(self, responder):
        self.responder = responder
        self.enviadas, self.contadas, self.lotes = [], 0, {}
        self.messages = SimpleNamespace(create=self._crear, count_tokens=self._contar, batches=SimpleNamespace(
            create=self._lote, retrieve=self._ver_lote, results=self._resultados, cancel=lambda i: None))
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._crear_beta))
        self.sistemas_vistos = set()

    def _contar(self, **params):
        self.contadas += 1
        return SimpleNamespace(input_tokens=len(json.dumps(params, ensure_ascii=False, default=str)) // 4)

    def _responder(self, params):
        self.enviadas.append(params)
        sistema = params["system"][-1]["text"]
        cw, cr = (0, 900) if sistema in self.sistemas_vistos else (900, 0)
        self.sistemas_vistos.add(sistema)
        r = self.responder(params)
        return r if isinstance(r, SimpleNamespace) else _msg(r, params["model"], cw=cw, cr=cr)

    def _crear(self, **params):
        assert "fallbacks" not in params
        return self._responder(params)

    def _crear_beta(self, betas, fallbacks, **params):
        assert fallbacks == "default" and betas
        return self._responder(params)

    def _lote(self, requests):
        i = f"msgbatch_{len(self.lotes) + 1}"
        self.lotes[i] = [(r["custom_id"], self._responder(r["params"])) for r in requests]
        return SimpleNamespace(id=i, processing_status="in_progress")

    def _ver_lote(self, i):
        return SimpleNamespace(id=i, processing_status="ended")

    def _resultados(self, i):
        for cid, m in self.lotes[i]:
            yield SimpleNamespace(custom_id=cid, result=SimpleNamespace(type="succeeded", message=m))

    def todo_lo_enviado(self) -> str:
        return json.dumps(self.enviadas, ensure_ascii=False, default=str)


def respuestas_grabadas(params):
    """Lo que respondería Claude en la demo (grabado a mano a partir de la demo del usuario)."""
    e = etapa_de(params)
    if e == "clasificar_lineas":
        lineas = [ln for f in json_de(params) for ln in f["lineas"]]
        return {"lineas": [{"linea_id": ln["linea_id"], "item": None, "confianza": 0.9} for ln in lineas]}
    if e == "decidir_dudosos":
        casos = json_de(params)
        return {"casos": [{"id": c["id"], "es_fuga": True, "confianza": 0.85,
                           "razon": "Mismo concepto, cantidades y valor que la factura anterior."} for c in casos]}
    if e == "explicar_hallazgo":
        return {"recuperable": "Se pueden recuperar los valores indicados.",
                "explicacion": "El proveedor cobró por encima de lo pactado.",
                "soporte": "Factura y cláusula del contrato.", "accion": "Pedir nota crédito al proveedor."}
    if e == "resumen_ejecutivo":
        return {"resumen": "La auditoría encontró dinero recuperable y cartera en riesgo.",
                "recuperable": "Hay dinero por recuperar con proveedores y clientes.",
                "en_riesgo": "Hay cartera vencida sin gestión.", "impuestos": "",
                "prioridades": ["Pedir notas crédito"], "advertencias": []}
    raise AssertionError(e)


def _auditoria(motor, tope=None, modo="historico"):
    ontologia.fijar_empresa(motor, *demo.EMPRESA)
    return ontologia.crear_auditoria(motor, *demo.PERIODO, demo.CORTE, modo, tope, "prueba")


def _usos(motor):
    with motor.connect() as cx:
        return [dict(r) for r in cx.execute(select(uso_claude).order_by(uso_claude.c.id)).mappings()]


# --- Cliente --------------------------------------------------------------------------------------------
def test_costo_registro_y_cache(motor):
    aid = _auditoria(motor)
    api = APIFalsa(respuestas_grabadas)
    cli = ClienteClaude(motor, aid, api)
    r = cli.pedir("resumen_ejecutivo", etapas.prompt("resumen_ejecutivo"), "{}", {"type": "object"})
    assert r["prioridades"] == ["Pedir notas crédito"]
    cli.pedir("resumen_ejecutivo", etapas.prompt("resumen_ejecutivo"), "{}", {"type": "object"})
    (u1, u2) = _usos(motor)
    assert (u1["etapa"], u1["modelo"], u1["en_batch"], u1["resultado"]) == (
        "resumen_ejecutivo", "claude-opus-5-5", False, "ok")
    # Opus 5.5: 4 / 20 / 5 (escritura de caché) USD por millón de tokens
    assert u1["costo_usd"] == pytest.approx((1000 * 4 + 200 * 20 + 900 * 5) / 1e6)
    assert u2["tokens_cache_lectura"] == 900 and u2["costo_usd"] < u1["costo_usd"]
    assert u1["costo_cop"] == pytest.approx(u1["costo_usd"] * 3500)
    assert u1["tokens_estimados"] > 0 and api.contadas == 2
    # Instrucciones en caché y salida estructurada en cada solicitud
    p = api.enviadas[0]
    assert p["system"][-1]["cache_control"] == {"type": "ephemeral"}
    assert p["output_config"]["format"]["type"] == "json_schema"
    with motor.connect() as cx:
        costo = cx.execute(select(auditorias.c.costo_usd).where(auditorias.c.id == aid)).scalar()
    assert costo == pytest.approx(u1["costo_usd"] + u2["costo_usd"])


def test_reintenta_una_vez_y_luego_revision_humana(motor):
    aid = _auditoria(motor)
    largo = {"recuperable": "x " * 100, "explicacion": "y " * 30, "soporte": "z", "accion": "w"}
    corto = respuestas_grabadas({"system": [{"text": etapas.prompt("explicar_hallazgo")}]})
    respuestas = iter([largo, corto])
    api = APIFalsa(lambda p: next(respuestas))
    cli = ClienteClaude(motor, aid, api)
    val = lambda d: ["muy largo"] if etapas._palabras(*d.values()) > 120 else []  # noqa: E731
    assert cli.pedir("explicar_hallazgo", etapas.prompt("explicar_hallazgo"), "{}", {}, val) == corto
    assert "no pasó la validación: muy largo" in contenido_de(api.enviadas[1])
    api2 = APIFalsa(lambda p: largo)
    assert ClienteClaude(motor, aid, api2).pedir("explicar_hallazgo", etapas.prompt("explicar_hallazgo"), "{}", {},
                                                 val) is None
    assert [u["resultado"] for u in _usos(motor)] == ["reintento", "ok", "reintento", "revision_humana"]


def test_respuesta_rechazada_o_cortada_no_se_usa(motor):
    aid = _auditoria(motor)
    api = APIFalsa(lambda p: _msg("", p["model"], stop="refusal"))
    assert ClienteClaude(motor, aid, api).pedir("resumen_ejecutivo", etapas.prompt("resumen_ejecutivo"), "{}",
                                                {}) is None
    assert len(api.enviadas) == 2


def test_tope_de_costo_pausa_la_auditoria_antes_de_enviar(motor):
    aid = _auditoria(motor, tope=0.000001)
    api = APIFalsa(respuestas_grabadas)
    with pytest.raises(TopeAlcanzado, match="pausada"):
        ClienteClaude(motor, aid, api).pedir("resumen_ejecutivo", etapas.prompt("resumen_ejecutivo"), "{}", {})
    assert api.enviadas == [] and api.contadas == 1
    with motor.connect() as cx:
        assert cx.execute(select(auditorias.c.estado).where(auditorias.c.id == aid)).scalar() == "pausada"


def test_haiku_sin_respaldo_y_opus_con_respaldo(motor):
    aid = _auditoria(motor)
    api = APIFalsa(respuestas_grabadas)
    cli = ClienteClaude(motor, aid, api)
    assert cli.parametros("clasificar_lineas", "s", "c", {})["model"] == "claude-haiku-5-5"
    assert cli.parametros("extraer_terminos", "s", "c", {})["model"] == "claude-sonnet-5-5"
    assert cli.parametros("decidir_dudosos", "s", "c", {})["model"] == "claude-opus-5-5"


# --- Seudónimos -----------------------------------------------------------------------------------------
def test_seudonimos_ocultan_nit_nombres_y_cedulas_pero_no_precios():
    s = Seudonimos({"900111222": "Transportes del Valle S.A.S."}, "901555123", "Agroindustrial La Ceiba S.A.S.")
    t = ("Entre AGROINDUSTRIAL LA CEIBA S.A.S., NIT 901.555.123-4, y Transportes del Valle S.A.S. (NIT 900111222-1), "
         "representada con C.C. 16.789.123, y otra con NIT 800.333.444-5, por $1.850.000 o 1.850.000 pesos el viaje.")
    o = s.ocultar(t)
    for real in ("901", "900111222", "Transportes", "Ceiba", "16.789", "800.333"):
        assert real not in o
    assert "$1.850.000" in o and "1.850.000 pesos" in o and "LA EMPRESA" in o
    alias = re.search(r"Tercero-[0-9a-f]{6}", o).group(0)
    assert s.nit_real(alias) == "900111222" and "Transportes del Valle S.A.S." in s.mostrar(o)
    nueva = re.findall(r"Tercero-[0-9a-f]{6}", o)[-1]
    assert s.nit_real(nueva) == "800333444"


# --- Etapas ---------------------------------------------------------------------------------------------
def test_extraer_terminos_seudonimiza_y_guarda_el_contrato(motor):
    aid = _auditoria(motor)
    p = DEMO / "contratos" / "contrato_transportes_del_valle.txt"
    arch, _ = archivos.guardar(motor, p.read_bytes(), p.name, "contrato")
    grabado = json.loads((DEMO / "terminos_extraidos_por_claude.json").read_text(encoding="utf-8"))[0]

    def responder(params):
        alias = re.findall(r"Tercero-[0-9a-f]{6}", contenido_de(params))
        c = {**grabado, "contraparte_nit": alias[0], "contraparte": alias[0], "vigencia": grabado["vigencia"],
             "items": [{**it, "excluido_iva": False, "recurrente": True, "pagina": 1, "confianza": 0.95}
                       for it in grabado["items"]],
             "descuentos": [{**d, "dias_max": None, "pagina": 1, "confianza": 0.9} for d in grabado["descuentos"]],
             "pago": {**grabado["pago"], "confianza": 0.9}, "obligaciones_facturacion": None, "dudas": []}
        return {"contratos": [c]}
    api = APIFalsa(responder)
    r = etapas.extraer_terminos(motor, ClienteClaude(motor, aid, api), [arch])
    assert r["para_revision"] == [] and len(r["contratos"]) == 1
    enviado = api.todo_lo_enviado()
    for real in ("900111222", "900.111.222", "Transportes del Valle", "La Ceiba", "901555123"):
        assert real.lower() not in enviado.lower()
    with motor.connect() as cx:
        c = cx.execute(select(contratos)).mappings().one()
    assert (c["codigo"], c["nit_contraparte"], c["lado"]) == ("CT-2026-014", "900111222", "compra")


def _factura_con_linea(motor, numero, descripcion, precio, nit="900111222"):
    with motor.begin() as cx:
        fid = cx.execute(insert(facturas_fe).values(
            cufe=f"cufe-{numero}", tipo="factura", direccion="recibida", numero=numero, numero_normalizado=numero,
            nit_emisor=nit, nit_receptor=demo.EMPRESA[0], fecha_emision=D(2026, 2, 1), total=precio)
        ).inserted_primary_key[0]
        lid = cx.execute(insert(lineas_fe).values(factura_id=fid, linea=1, descripcion=descripcion, cantidad=1,
                                                  precio_unitario=precio, valor=precio)).inserted_primary_key[0]
    return lid


def test_clasificar_lineas_por_batch_solo_acepta_items_del_catalogo(motor):
    from ontara.recupera import conectores
    aid = _auditoria(motor)
    conectores.cargar_terminos(motor, [{
        "contrato": "C-1", "contraparte_nit": "900111222", "rol_contraparte": "proveedor",
        "vigencia": {"desde": "2026-01-01", "hasta": "2026-12-31"},
        "items": [{"item_id": "A", "descripcion": "Flete Palmira Buenaventura", "precio_unitario": 100},
                  {"item_id": "B", "descripcion": "Flete Cali Buga", "precio_unitario": 50}]}])
    l1 = _factura_con_linea(motor, "F1", "Servicio de transporte de carga", 110)
    l2 = _factura_con_linea(motor, "F2", "Transporte urgente", 60)
    l3 = _factura_con_linea(motor, "F3", "Otro concepto", 10)
    from ontara.recupera.tablas import items_contractuales
    with motor.connect() as cx:
        items = {r.item_id: r.id for r in cx.execute(select(items_contractuales.c.item_id, items_contractuales.c.id))}
    intentos = []

    def responder(params):
        lineas = {ln["linea_id"] for f in json_de(params) for ln in f["lineas"]}
        intentos.append(lineas)
        malo = len(intentos) == 1        # la primera vez propone un ítem que no existe
        return {"lineas": [
            {"linea_id": l1, "item": "I999" if malo else f"I{items['A']}", "confianza": 0.95},
            {"linea_id": l2, "item": f"I{items['B']}", "confianza": 0.5},
            {"linea_id": l3, "item": None, "confianza": 0.9}]}
    api = APIFalsa(responder)
    r = etapas.clasificar_lineas(motor, ClienteClaude(motor, aid, api), usar_batch=True)
    assert (r["enviadas"], r["asignadas"], r["sin_item"], r["para_analista"]) == (3, 1, 1, 1)
    with motor.connect() as cx:
        filas = {x.id: x for x in cx.execute(select(lineas_fe))}
    assert filas[l1].item_contractual_id == items["A"] and filas[l1].clasificada_por == "claude"
    assert filas[l2].item_contractual_id is None and filas[l3].sin_contrato
    usos = _usos(motor)
    assert usos[0]["en_batch"] and usos[0]["lote_id"] == "msgbatch_1" and usos[0]["resultado"] == "reintento"
    assert not usos[1]["en_batch"] and usos[1]["resultado"] == "ok"        # reintento en línea
    # Batch: la mitad del precio de Haiku
    assert usos[0]["costo_usd"] == pytest.approx((1000 * 0.10 + 200 * 0.50 + 900 * 0.125) / 1e6 * 0.5)
    # Lo que ya vio Claude no se vuelve a enviar
    assert etapas.clasificar_lineas(motor, ClienteClaude(motor, aid, api), usar_batch=True)["enviadas"] == 0
    assert "900111222" not in api.todo_lo_enviado()


def test_decisor_quita_dudosos_que_no_son_fuga_pero_nunca_los_de_monto_alto(motor):
    from ontara.recupera.reglas.base import HallazgoPropuesto
    aid = _auditoria(motor)

    def responder(params):
        return {"casos": [{"id": c["id"], "es_fuga": False, "confianza": 0.8, "razon": "Servicio mensual."}
                          for c in json_de(params)]}
    dec = etapas.Decisor(motor, ClienteClaude(motor, aid, APIFalsa(responder)))
    dudoso = HallazgoPropuesto("casi_duplicada", "X1", 100, "900111222", "casi igual", [], requiere_decision=True)
    alto = HallazgoPropuesto("precio_compra", "X2", 50_000_000, "900111222", "sobreprecio", [])
    (queda,) = dec([dudoso, alto])
    assert queda is alto and queda.confianza == 0.8 and queda.evidencia[-1]["tipo"] == "opinion_claude"
    assert dec.descartados[0]["referencia"] == "X1" and dec.descartados[0]["razon"] == "Servicio mensual."


# --- Demo completa --------------------------------------------------------------------------------------
def test_demo_completa_con_claude_28_de_28_y_sin_datos_reales(motor):
    demo.cargar(motor)
    aid = ontologia.crear_auditoria(motor, *demo.PERIODO, demo.CORTE, "historico", 5, "prueba")
    api = APIFalsa(respuestas_grabadas)
    r = auditoria.auditar(motor, aid, ClienteClaude(motor, aid, api))
    assert r["estado"] == "terminada" and r["hallazgos"] == len(SEMBRADAS) == 28
    t = r["totales"]
    assert (round(t["recuperable"]), round(t["en_riesgo"])) == (96_859_772, 103_950_000)
    etapas_usadas = {u["etapa"] for u in r["uso"]}
    assert {"decidir_dudosos", "explicar_hallazgo", "resumen_ejecutivo"} <= etapas_usadas
    assert all(u["costo_usd"] > 0 for u in r["uso"])
    with motor.connect() as cx:
        exp = cx.execute(select(hallazgos.c.explicacion).where(hallazgos.c.auditoria_id == aid)).scalars().all()
        resumen = cx.execute(select(auditorias.c.resumen).where(auditorias.c.id == aid)).scalar()
        batch = cx.execute(select(uso_claude.c.en_batch).where(uso_claude.c.etapa == "explicar_hallazgo")).scalars()
    assert all(exp) and json.loads(resumen)["en_riesgo"] and all(batch)
    enviado = api.todo_lo_enviado().lower()
    from ontara.recupera.tablas import terceros
    with motor.connect() as cx:
        reales = [(x.nit, x.nombre) for x in cx.execute(select(terceros))]
    for nit, nombre in reales + [demo.EMPRESA]:
        assert nit not in enviado
        if nombre and len(nombre) > 3 and nombre != nit:
            assert nombre.lower() not in enviado, nombre
    assert "<?xml" not in enviado and "attacheddocument" not in enviado
    # Correr otra vez no duplica hallazgos ni explicaciones
    antes = len(api.enviadas)
    r2 = auditoria.auditar(motor, aid, ClienteClaude(motor, aid, api))
    assert r2["nuevos"] == 0 and r2["etapas"]["explicar_hallazgo"]["explicados"] == 0
    assert all(etapa_de(p) in ("decidir_dudosos", "resumen_ejecutivo") for p in api.enviadas[antes:])


def test_demo_se_pausa_con_tope_bajo(motor):
    demo.cargar(motor)
    aid = ontologia.crear_auditoria(motor, *demo.PERIODO, demo.CORTE, "mensual", 0.0001, "prueba")
    r = auditoria.auditar(motor, aid, ClienteClaude(motor, aid, APIFalsa(respuestas_grabadas)))
    assert r["estado"] == "pausada" and "tope" in r["pausada"]
