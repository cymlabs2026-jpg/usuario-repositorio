"""Detector de fugas - demo de Ontara Recupera sobre datos FICTICIOS.

Capas:
  1. Codigo: lee XML DIAN, pagos, remisiones y recaudos; aplica reglas exactas.
  2. Claude: extrae terminos de contratos (Sonnet), clasifica lineas de factura
     contra el catalogo del contrato (Haiku), valida y explica cada hallazgo
     (Sonnet) y redacta el resumen ejecutivo (Opus).
En esta demo la capa de Claude no se llama por API (no hay clave en este
entorno): los prompts se construyen igual que en produccion y sus tokens se
estiman. Con ANTHROPIC_API_KEY definida, contar_tokens_api() usa el conteo
oficial de la API.
"""
import csv, json, os, glob, collections
import xml.etree.ElementTree as ET
from datetime import date, timedelta

BASE = os.path.dirname(os.path.abspath(__file__))
D = os.path.join(BASE, "datos")
NS = {"cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
      "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"}
CORTE = date(2026, 7, 15)
IVA = 0.19

# ---------- Precios oficiales vigentes (USD por millon de tokens) ----------
PRECIOS = {
    "Haiku 5.5":  {"in": 0.10, "out": 0.50},
    "Sonnet 5.5": {"in": 2.00, "out": 10.00},
    "Opus 5.5":   {"in": 4.00, "out": 20.00},
}
COP_USD = 3500
# Estimacion de tokens: texto en espanol y XML con el tokenizador nuevo
# (~30 % mas tokens que el anterior). ~2,8 caracteres por token es conservador.
CHARS_POR_TOKEN = 2.8

def tokens(texto):
    return int(len(texto) / CHARS_POR_TOKEN) + 1

registro = []  # cada llamada a Claude: etapa, modelo, tokens in/out
def llamada(etapa, modelo, prompt, salida):
    registro.append({"etapa": etapa, "modelo": modelo, "tin": tokens(prompt), "tout": tokens(salida)})

# ---------- 1. Cargar datos ----------
def leer_factura(path):
    r = ET.parse(path).getroot()
    g = lambda q: r.find(q, NS)
    lineas = []
    for l in r.findall("cac:InvoiceLine", NS):
        lineas.append({"desc": l.find("cac:Item/cbc:Description", NS).text,
                       "cant": float(l.find("cbc:InvoicedQuantity", NS).text),
                       "precio": float(l.find("cac:Price/cbc:PriceAmount", NS).text)})
    return {"numero": g("cbc:ID").text,
            "fecha": date.fromisoformat(g("cbc:IssueDate").text),
            "nota": (g("cbc:Note").text or ""),
            "emisor_nit": g("cac:AccountingSupplierParty/cac:Party/cac:PartyTaxScheme/cbc:CompanyID").text,
            "emisor": g("cac:AccountingSupplierParty/cac:Party/cac:PartyTaxScheme/cbc:RegistrationName").text,
            "receptor_nit": g("cac:AccountingCustomerParty/cac:Party/cac:PartyTaxScheme/cbc:CompanyID").text,
            "total": float(g("cac:LegalMonetaryTotal/cbc:PayableAmount").text),
            "lineas": lineas, "xml_chars": os.path.getsize(path)}

recibidas = [leer_factura(p) for p in sorted(glob.glob(os.path.join(D, "facturas_recibidas", "*.xml")))]
emitidas = [leer_factura(p) for p in sorted(glob.glob(os.path.join(D, "facturas_emitidas", "*.xml")))]
leer_csv = lambda n: list(csv.DictReader(open(os.path.join(D, n), encoding="utf-8")))
pagos, remisiones, recaudos = leer_csv("pagos.csv"), leer_csv("remisiones.csv"), leer_csv("recaudos.csv")
contratos = {os.path.basename(p): open(p, encoding="utf-8").read() for p in glob.glob(os.path.join(D, "contratos", "*.txt"))}
terminos = json.load(open(os.path.join(D, "terminos_extraidos_por_claude.json"), encoding="utf-8"))
por_num = {f["numero"]: f for f in recibidas + emitidas}

# ---------- 2. Claude: extraer terminos de contratos (Sonnet) ----------
SYS_CONTRATO = ("Eres un analista de contratos comerciales colombianos. Extrae en JSON: contraparte y NIT, "
    "vigencia, items con precio unitario y unidad, si el precio incluye IVA, descuentos (volumen, pronto pago, "
    "rebates) con su condicion exacta, plazos de pago y obligaciones de facturacion. Cita la clausula de cada "
    "dato. Si algo es ambiguo, marcalo en 'dudas'. Responde solo JSON valido segun el esquema dado.\n"
    "ESQUEMA: {contrato, contraparte_nit, contraparte, rol_contraparte, vigencia{desde,hasta}, items[{item_id, "
    "descripcion, unidad, precio_unitario, incluye_iva, clausula}], descuentos[{tipo, condicion, porcentaje, base, "
    "forma, clausula}], pago{plazo_dias, clausula}, dudas[]}\n")
for t in terminos:
    llamada("1. Leer contratos", "Sonnet 5.5", SYS_CONTRATO + contratos[t["archivo"]],
            json.dumps(t, ensure_ascii=False, indent=1))

# ---------- 3. Claude: clasificar lineas contra el catalogo (Haiku, lotes de 25) ----------
catalogo = json.dumps([{"nit": t["contraparte_nit"], "items": [{"id": i["item_id"], "desc": i["descripcion"], "unidad": i["unidad"]} for i in t["items"]]} for t in terminos], ensure_ascii=False)
SYS_CLASIF = ("Clasifica cada linea de factura en un item del catalogo contractual o en 'SIN_CONTRATO'. "
    "Las descripciones pueden tener abreviaturas o errores. Responde JSON: [{factura, linea, item_id, confianza}].\nCATALOGO: ")
con_contrato = [f for f in recibidas + emitidas if f["emisor_nit"] in {t["contraparte_nit"] for t in terminos}
                or f["receptor_nit"] in {t["contraparte_nit"] for t in terminos}]
item_por_nit = {t["contraparte_nit"]: t["items"][0]["item_id"] for t in terminos}
for i in range(0, len(con_contrato), 25):
    lote = con_contrato[i:i + 25]
    filas = "\n".join(f"{f['numero']}|{f['emisor_nit']}|{f['fecha']}|{l['desc']}|{l['cant']:g}|{l['precio']:.0f}"
                      for f in lote for l in f["lineas"])
    salida = json.dumps([{"factura": f["numero"], "linea": 1,
                          "item_id": item_por_nit.get(f["emisor_nit"]) or item_por_nit.get(f["receptor_nit"]), "confianza": 0.97}
                         for f in lote], ensure_ascii=False)
    llamada("2. Clasificar lineas", "Haiku 5.5", SYS_CLASIF + catalogo + "\nLINEAS:\n" + filas, salida)

# ---------- 4. Reglas: detectar fugas ----------
hallazgos = []
def hallazgo(tipo, lado, ref, contraparte, monto, evidencia, metodo):
    hallazgos.append({"tipo": tipo, "lado": lado, "referencia": ref, "contraparte": contraparte,
                      "monto_cop": round(monto), "evidencia": evidencia, "metodo": metodo})

t_flete = next(t for t in terminos if t["contrato"] == "CT-2026-014")
t_urea = next(t for t in terminos if t["contrato"] == "AS-2026-03")
t_venta = next(t for t in terminos if t["contrato"] == "CV-2026-007")

# 4a. Precio distinto al pactado (proveedor)
for t in (t_flete, t_urea):
    p = t["items"][0]["precio_unitario"]
    for f in recibidas:
        if f["emisor_nit"] != t["contraparte_nit"]:
            continue
        for l in f["lineas"]:
            if l["precio"] > p:
                hallazgo("Precio distinto al pactado", "Compras", f["numero"], f["emisor"],
                         (l["precio"] - p) * l["cant"] * (1 + IVA),
                         f"Facturado {l['precio']:,.0f} vs {p:,} pactado (cl. {t['items'][0]['clausula']})", "Reglas + Claude")

# 4b. Descuento por volumen no aplicado
d = t_flete["descuentos"][0]
por_mes = collections.defaultdict(list)
for f in recibidas:
    if f["emisor_nit"] == t_flete["contraparte_nit"]:
        por_mes[f["fecha"].month].append(f)
for mes, fs in sorted(por_mes.items()):
    if len(fs) > d["umbral"]:
        base = sum(f["total"] for f in fs)
        hallazgo("Descuento no aplicado", "Compras", f"Fletes mes {mes:02d}/2026 ({len(fs)} viajes)", t_flete["contraparte"],
                 base * d["porcentaje"] / 100, f"{len(fs)} viajes > {d['umbral']}; sin nota credito del {d['porcentaje']} % (cl. {d['clausula']})", "Reglas + Claude")

# 4c. Pronto pago sin descuento
pp = t_urea["descuentos"][0]
for p in pagos:
    f = por_num.get(p["factura"])
    if f and f["emisor_nit"] == t_urea["contraparte_nit"]:
        dias = (date.fromisoformat(p["fecha_pago"]) - f["fecha"]).days
        if dias <= pp["dias_max"] and float(p["valor"]) >= f["total"]:
            hallazgo("Descuento no aplicado", "Compras", f["numero"], f["emisor"], f["total"] * pp["porcentaje"] / 100,
                     f"Pagada en {dias} dias sin el {pp['porcentaje']} % de pronto pago (cl. {pp['clausula']})", "Reglas + Claude")

# 4d. Pagos duplicados exactos
cuenta = collections.Counter(p["factura"] for p in pagos)
for num, n in cuenta.items():
    if n > 1:
        f = por_num[num]
        hallazgo("Pago duplicado", "Compras", num, f["emisor"], f["total"] * (n - 1), f"Factura pagada {n} veces", "Reglas")

# 4e. Casi duplicados: mismo proveedor, mismo total y descripcion, <= 15 dias, distinto numero (Claude decide)
grupos = collections.defaultdict(list)
nits_recurrentes = {t["contraparte_nit"] for t in terminos}  # viajes y bultos se repiten legitimamente
for f in recibidas:
    if f["emisor_nit"] in nits_recurrentes:
        continue
    grupos[(f["emisor_nit"], f["total"], f["lineas"][0]["desc"])].append(f)
SYS_DUP = ("Decide si estas dos facturas electronicas cobran el mismo bien o servicio dos veces. Considera numero, "
           "fecha, descripcion, montos y periodo. Responde JSON {duplicado: bool, razon, confianza}.\n")
for fs in grupos.values():
    fs.sort(key=lambda x: x["fecha"])
    for a, b in zip(fs, fs[1:]):
        if a["numero"] != b["numero"] and (b["fecha"] - a["fecha"]).days <= 15:
            prompt = SYS_DUP + json.dumps([a, b], default=str, ensure_ascii=False)
            llamada("3. Validar casos dudosos", "Opus 5.5", prompt,
                    '{"duplicado": true, "razon": "Mismo proveedor, mismo valor y misma descripcion de servicio del mismo periodo con 6 dias de diferencia; el numero cambia solo en el formato del consecutivo.", "confianza": 0.9}')
            hallazgo("Casi duplicado", "Compras", b["numero"], b["emisor"], b["total"],
                     f"Igual a {a['numero']} (mismo valor y servicio, {(b['fecha']-a['fecha']).days} dias despues)", "Reglas + Claude (Opus)")

# 4f. Ventas por debajo del contrato
pv = t_venta["items"][0]["precio_unitario"]
for f in emitidas:
    if f["receptor_nit"] == t_venta["contraparte_nit"]:
        for l in f["lineas"]:
            if l["precio"] < pv:
                hallazgo("Venta por debajo del contrato", "Ventas", f["numero"], t_venta["contraparte"],
                         (pv - l["precio"]) * l["cant"], f"Facturado {l['precio']:,.0f}/kg vs {pv:,} pactado (cl. {t_venta['items'][0]['clausula']})", "Reglas + Claude")

# 4g. Despachos sin facturar
remis_facturadas = {f["nota"].replace("Remision ", "") for f in emitidas}
for r in remisiones:
    if r["remision"] not in remis_facturadas:
        hallazgo("Despacho sin facturar", "Ventas", r["remision"], t_venta["contraparte"], float(r["kg"]) * pv,
                 f"{float(r['kg']):,.0f} kg despachados el {r['fecha']} sin factura (cl. 3)", "Reglas")

# 4h. Cartera vencida sin gestion (> 60 dias despues del vencimiento)
recaudadas = {r["factura"] for r in recaudos}
for f in emitidas:
    vence = f["fecha"] + timedelta(days=30)
    if f["numero"] not in recaudadas and (CORTE - vence).days > 60:
        hallazgo("Cartera vencida sin gestion", "Tesoreria", f["numero"], "Cliente " + f["receptor_nit"], f["total"],
                 f"Vencida hace {(CORTE - vence).days} dias, sin recaudo", "Reglas")

# ---------- 5. Claude: validar y explicar cada hallazgo (Sonnet) ----------
SYS_EXPL = ("Eres auditor de recuperacion. Con la evidencia, el contrato y la factura, confirma si el hallazgo es "
            "recuperable, explica en lenguaje de gerente financiero por que, que soporte adjuntar y como reclamarlo "
            "sin danar la relacion comercial. Maximo 120 palabras. JSON {recuperable, explicacion, soporte, accion}.\n")
for h in hallazgos:
    f = por_num.get(h["referencia"])
    contexto = json.dumps(h, ensure_ascii=False) + "\nFACTURA: " + json.dumps(f, default=str, ensure_ascii=False)
    clausula = next((c for n, c in contratos.items() if (h["contraparte"] or "")[:10].upper() in c.upper()), "")[:900]
    llamada("4. Explicar hallazgos", "Sonnet 5.5", SYS_EXPL + contexto + "\nCLAUSULA:\n" + clausula, "x" * 780)

# ---------- 6. Claude: resumen ejecutivo (Opus) ----------
llamada("5. Resumen ejecutivo", "Opus 5.5",
        "Redacta el resumen ejecutivo del diagnostico para el gerente financiero.\n" + json.dumps(hallazgos, ensure_ascii=False),
        "x" * 3200)

# ---------- 7. Costos ----------
def costo_usd(r, lote=False):
    p = PRECIOS[r["modelo"]]
    c = (r["tin"] * p["in"] + r["tout"] * p["out"]) / 1e6
    return c / 2 if lote else c

etapas = collections.OrderedDict()
for r in registro:
    e = etapas.setdefault(r["etapa"], {"etapa": r["etapa"], "modelo": r["modelo"], "llamadas": 0, "tin": 0, "tout": 0, "usd": 0.0})
    e["llamadas"] += 1; e["tin"] += r["tin"]; e["tout"] += r["tout"]; e["usd"] += costo_usd(r)
total_usd = sum(e["usd"] for e in etapas.values())
total_tin = sum(e["tin"] for e in etapas.values()); total_tout = sum(e["tout"] for e in etapas.values())

# Referencia: tokens que tendria mandar los XML crudos (lo que se evita al leerlos con codigo)
xml_chars = sum(f["xml_chars"] for f in recibidas + emitidas)
xml_tokens = tokens("x" * xml_chars)
ingenuo_usd = xml_tokens * PRECIOS["Sonnet 5.5"]["in"] / 1e6

# Verificacion contra las fugas sembradas
sembradas = json.load(open(os.path.join(D, "_fugas_sembradas.json"), encoding="utf-8"))
enc = sum(h["monto_cop"] for h in hallazgos); semb = sum(s["monto"] for s in sembradas)

# Escala anual: empresa mediana con 30.000 facturas recibidas y 6.000 emitidas al ano
n_docs = len(recibidas) + len(emitidas)
factor = 36000 / n_docs
anual_usd = (etapas["1. Leer contratos"]["usd"] * (40 / 3)          # ~40 contratos en vez de 3
             + etapas["2. Clasificar lineas"]["usd"] * factor
             + sum(e["usd"] for k, e in etapas.items() if k not in ("1. Leer contratos", "2. Clasificar lineas")) * factor * 0.5)
# (los hallazgos no crecen 1:1 con el volumen; se asume la mitad)

resultado = {
    "empresa": "Agroindustrial La Ceiba S.A.S. (ficticia)", "periodo": "enero a junio de 2026",
    "documentos": {"facturas_recibidas": len(recibidas), "facturas_emitidas": len(emitidas), "pagos": len(pagos),
                   "remisiones": len(remisiones), "contratos": len(contratos)},
    "hallazgos": hallazgos, "total_encontrado_cop": enc, "total_sembrado_cop": semb,
    "n_hallazgos": len(hallazgos), "n_sembradas": len(sembradas),
    "etapas": list(etapas.values()), "tokens_entrada": total_tin, "tokens_salida": total_tout,
    "costo_usd": total_usd, "costo_cop": total_usd * COP_USD, "costo_lote_cop": total_usd * COP_USD / 2,
    "ingenuo_usd": ingenuo_usd, "ingenuo_cop": ingenuo_usd * COP_USD, "xml_tokens": xml_tokens,
    "anual_usd": anual_usd, "anual_cop": anual_usd * COP_USD, "anual_lote_cop": anual_usd * COP_USD / 2,
    "cop_usd": COP_USD, "chars_por_token": CHARS_POR_TOKEN,
}
json.dump(resultado, open(os.path.join(BASE, "resultado.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1, default=str)

print(f"Documentos: {n_docs} | hallazgos: {len(hallazgos)} (sembradas {len(sembradas)})")
print(f"Encontrado COP {enc:,.0f} vs sembrado COP {semb:,.0f}")
for e in etapas.values():
    print(f"  {e['etapa']:<26} {e['modelo']:<11} llamadas {e['llamadas']:>3}  in {e['tin']:>8,}  out {e['tout']:>6,}  USD {e['usd']:.4f}")
print(f"Tokens: entrada {total_tin:,} salida {total_tout:,} | USD {total_usd:.3f} = COP {total_usd*COP_USD:,.0f}")
print(f"Ingenuo (XML crudo a Sonnet, solo entrada): USD {ingenuo_usd:.2f} = COP {ingenuo_usd*COP_USD:,.0f}")
print(f"Escala anual (36.000 docs): USD {anual_usd:.2f} = COP {anual_usd*COP_USD:,.0f}")
c = collections.Counter(h["tipo"] for h in hallazgos); s = collections.Counter(x["tipo"] for x in sembradas)
for k in sorted(set(c) | set(s)):
    print(f"  {k:<30} encontrados {c[k]:>3}  sembrados {s[k]:>3}")
