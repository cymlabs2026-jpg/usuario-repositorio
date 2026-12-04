"""Genera los datos de una empresa FICTICIA para la demo de Ontara Recupera.

Empresa: Agroindustrial La Ceiba S.A.S. (ficticia), Palmira, Valle.
Periodo: enero a junio de 2026.
Produce facturas electronicas en XML (estilo UBL simplificado de la DIAN),
contratos en texto, pagos, remisiones y cartera. Siembra fugas conocidas
para comprobar que el detector las encuentra.
"""
import csv, json, random, hashlib, os
from datetime import date, timedelta

random.seed(42)
OUT = os.path.join(os.path.dirname(__file__), "datos")
os.makedirs(os.path.join(OUT, "facturas_recibidas"), exist_ok=True)
os.makedirs(os.path.join(OUT, "facturas_emitidas"), exist_ok=True)
os.makedirs(os.path.join(OUT, "contratos"), exist_ok=True)

EMPRESA = {"nit": "901555123", "nombre": "Agroindustrial La Ceiba S.A.S."}
INICIO, FIN = date(2026, 1, 1), date(2026, 6, 30)

PROVEEDORES = [
    ("900111222", "Transportes del Valle S.A.S.", "flete"),
    ("900333444", "Agroinsumos del Pacifico S.A.S.", "urea"),
    ("800555666", "Empaques Cali Ltda.", "empaque"),
    ("901777888", "Energia y Gas de Occidente S.A. E.S.P.", "servicio"),
    ("830999000", "Mantenimientos Industriales MIV S.A.S.", "servicio"),
    ("900121314", "Papeleria El Escritorio S.A.S.", "servicio"),
    ("901151617", "Seguridad Privada Centinela Ltda.", "servicio"),
    ("800181920", "Repuestos Agricolas del Sur S.A.S.", "servicio"),
]
CLIENTES = [
    ("860222333", "Distribuidora Andina S.A."),
    ("900444555", "Supermercados La Familia S.A.S."),
    ("901666777", "Exportadora Frutos del Valle S.A.S."),
]

TARIFA_FLETE = 1_850_000      # contrato con Transportes del Valle
PRECIO_UREA = 165_000         # por bulto, contrato con Agroinsumos
PRECIO_PULPA = 8_400          # por kg, contrato de venta con Distribuidora Andina
IVA = 0.19

def fecha_al_azar(d0=INICIO, d1=FIN):
    return d0 + timedelta(days=random.randint(0, (d1 - d0).days))

def cufe(*partes):
    return hashlib.sha384("|".join(map(str, partes)).encode()).hexdigest()

def xml_factura(numero, fecha, emisor, receptor, lineas, nota=""):
    subtotal = sum(l["cantidad"] * l["precio"] for l in lineas)
    iva = round(subtotal * IVA) if lineas[0].get("iva", True) else 0
    total = subtotal + iva
    filas = "\n".join(
        f"""    <cac:InvoiceLine>
      <cbc:ID>{i+1}</cbc:ID>
      <cbc:InvoicedQuantity unitCode="{l['unidad']}">{l['cantidad']}</cbc:InvoicedQuantity>
      <cbc:LineExtensionAmount currencyID="COP">{l['cantidad']*l['precio']}</cbc:LineExtensionAmount>
      <cac:Item><cbc:Description>{l['descripcion']}</cbc:Description></cac:Item>
      <cac:Price><cbc:PriceAmount currencyID="COP">{l['precio']}</cbc:PriceAmount></cac:Price>
    </cac:InvoiceLine>""" for i, l in enumerate(lineas))
    x = f"""<?xml version="1.0" encoding="UTF-8"?>
<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2" xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2" xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">
  <cbc:UBLVersionID>UBL 2.1</cbc:UBLVersionID>
  <cbc:ProfileID>DIAN 2.1: Factura Electronica de Venta</cbc:ProfileID>
  <cbc:ID>{numero}</cbc:ID>
  <cbc:UUID schemeName="CUFE-SHA384">{cufe(numero, fecha, emisor[0], total)}</cbc:UUID>
  <cbc:IssueDate>{fecha.isoformat()}</cbc:IssueDate>
  <cbc:DueDate>{(fecha + timedelta(days=30)).isoformat()}</cbc:DueDate>
  <cbc:Note>{nota}</cbc:Note>
  <cbc:DocumentCurrencyCode>COP</cbc:DocumentCurrencyCode>
  <cac:AccountingSupplierParty><cac:Party><cac:PartyTaxScheme><cbc:RegistrationName>{emisor[1]}</cbc:RegistrationName><cbc:CompanyID schemeName="31">{emisor[0]}</cbc:CompanyID></cac:PartyTaxScheme></cac:Party></cac:AccountingSupplierParty>
  <cac:AccountingCustomerParty><cac:Party><cac:PartyTaxScheme><cbc:RegistrationName>{receptor[1]}</cbc:RegistrationName><cbc:CompanyID schemeName="31">{receptor[0]}</cbc:CompanyID></cac:PartyTaxScheme></cac:Party></cac:AccountingCustomerParty>
  <cac:TaxTotal><cbc:TaxAmount currencyID="COP">{iva}</cbc:TaxAmount></cac:TaxTotal>
  <cac:LegalMonetaryTotal>
    <cbc:LineExtensionAmount currencyID="COP">{subtotal}</cbc:LineExtensionAmount>
    <cbc:PayableAmount currencyID="COP">{total}</cbc:PayableAmount>
  </cac:LegalMonetaryTotal>
{filas}
</Invoice>
"""
    return x, total

recibidas, emitidas, pagos, remisiones = [], [], [], []
fugas_sembradas = []  # la "verdad" para comprobar el detector
emp = (EMPRESA["nit"], EMPRESA["nombre"])

def guardar(carpeta, numero, xml):
    with open(os.path.join(OUT, carpeta, f"{numero}.xml"), "w", encoding="utf-8") as f:
        f.write(xml)

# ---------- Facturas recibidas ----------
consec = {p[0]: 1000 for p in PROVEEDORES}

def nueva_recibida(prov, fecha, lineas, nota=""):
    consec[prov[0]] += 1
    numero = f"{prov[1][:3].upper()}-{consec[prov[0]]}"
    xml, total = xml_factura(numero, fecha, prov, emp, lineas, nota)
    guardar("facturas_recibidas", numero, xml)
    recibidas.append({"numero": numero, "nit": prov[0], "proveedor": prov[1], "fecha": fecha, "total": total})
    return numero, total

transp, urea = PROVEEDORES[0], PROVEEDORES[1]
viajes_por_mes = {1: 34, 2: 37, 3: 44, 4: 36, 5: 39, 6: 35}   # marzo supera 40: aplica 5 %
sobreprecio = set(random.sample(range(1, 200), 6))
k = 0
for mes, n in viajes_por_mes.items():
    for _ in range(n):
        k += 1
        d = date(2026, mes, random.randint(1, 28))
        precio = 1_950_000 if k in sobreprecio else TARIFA_FLETE
        num, tot = nueva_recibida(transp, d, [{"descripcion": random.choice([
            "Flete tractomula Palmira - Buenaventura", "Servicio transporte carga Palmira-Bventura",
            "FLETE PALMIRA BUENAVENTURA TM"]), "cantidad": 1, "precio": precio, "unidad": "VJE"}])
        if precio != TARIFA_FLETE:
            fugas_sembradas.append({"tipo": "Precio distinto al pactado", "factura": num,
                                    "monto": round((precio - TARIFA_FLETE) * (1 + IVA))})

for mes in range(1, 7):
    for _ in range(4):
        d = date(2026, mes, random.randint(1, 28))
        nueva_recibida(urea, d, [{"descripcion": "Urea granulada 46% bulto 50 kg",
                                  "cantidad": random.randint(40, 120), "precio": PRECIO_UREA, "unidad": "BLT"}])

for prov in PROVEEDORES[2:]:
    for _ in range(random.randint(28, 40)):
        d = fecha_al_azar()
        nueva_recibida(prov, d, [{"descripcion": f"Servicio/insumo {prov[2]} periodo {d.month:02d}",
                                  "cantidad": 1, "precio": random.randint(300, 9000) * 1000, "unidad": "UND"}])

# ---------- Pagos ----------
for r in recibidas:
    dias = random.randint(5, 40)
    pagos.append({"factura": r["numero"], "nit": r["nit"], "fecha_pago": r["fecha"] + timedelta(days=dias),
                  "valor": r["total"], "referencia": r["numero"]})

# Fuga: pagos duplicados exactos (misma factura pagada dos veces)
for r in random.sample([x for x in recibidas if x["nit"] not in (transp[0],)], 3):
    pagos.append({"factura": r["numero"], "nit": r["nit"], "fecha_pago": r["fecha"] + timedelta(days=45),
                  "valor": r["total"], "referencia": r["numero"]})
    fugas_sembradas.append({"tipo": "Pago duplicado", "factura": r["numero"], "monto": r["total"]})

# Fuga: casi duplicados (proveedor factura dos veces el mismo servicio con otro numero)
for r in random.sample([x for x in recibidas if x["nit"] == "830999000"], 2):
    consec[r["nit"]] += 1
    nuevo = f"{r['proveedor'][:3].upper()}{consec[r['nit']]}"   # sin guion: parece otra factura
    xml_txt = open(os.path.join(OUT, "facturas_recibidas", f"{r['numero']}.xml"), encoding="utf-8").read()
    xml_txt = xml_txt.replace(f"<cbc:ID>{r['numero']}</cbc:ID>", f"<cbc:ID>{nuevo}</cbc:ID>", 1)
    f2 = r["fecha"] + timedelta(days=6)
    xml_txt = xml_txt.replace(f"<cbc:IssueDate>{r['fecha'].isoformat()}", f"<cbc:IssueDate>{f2.isoformat()}")
    guardar("facturas_recibidas", nuevo, xml_txt)
    recibidas.append({"numero": nuevo, "nit": r["nit"], "proveedor": r["proveedor"], "fecha": f2, "total": r["total"]})
    pagos.append({"factura": nuevo, "nit": r["nit"], "fecha_pago": f2 + timedelta(days=20), "valor": r["total"], "referencia": nuevo})
    fugas_sembradas.append({"tipo": "Casi duplicado", "factura": nuevo, "monto": r["total"]})

# Fuga: descuento por volumen de fletes no aplicado en marzo (5 % sobre fletes del mes)
fletes_marzo = sum(r["total"] for r in recibidas if r["nit"] == transp[0] and r["fecha"].month == 3)
fugas_sembradas.append({"tipo": "Descuento no aplicado", "factura": "Fletes marzo 2026 (44 viajes)",
                        "monto": round(fletes_marzo * 0.05)})

# Fuga: pronto pago de urea sin descuento del 2 % (pagos en 10 dias o menos)
for p in pagos:
    if p["nit"] == urea[0]:
        r = next(x for x in recibidas if x["numero"] == p["factura"])
        if (p["fecha_pago"] - r["fecha"]).days <= 10:
            fugas_sembradas.append({"tipo": "Descuento no aplicado", "factura": r["numero"],
                                    "monto": round(r["total"] * 0.02)})

# ---------- Facturas emitidas, remisiones y cartera ----------
consec_v = 5000
sub_facturadas = set(random.sample(range(1, 60), 10))
for i in range(1, 61):
    d = fecha_al_azar()
    consec_v += 1
    cli = CLIENTES[0] if i <= 36 else random.choice(CLIENTES[1:])
    kg = random.randint(2, 9) * 500
    if cli == CLIENTES[0]:
        precio = 8_100 if i in sub_facturadas else PRECIO_PULPA
    else:
        precio = random.choice([8_900, 9_200])
    numero = f"LCE-{consec_v}"
    remision = f"REM-{2000 + i}"
    xml, total = xml_factura(numero, d, emp, cli, [{"descripcion": "Pulpa de maracuya congelada x kg",
                             "cantidad": kg, "precio": precio, "unidad": "KGM", "iva": False}], nota=f"Remision {remision}")
    guardar("facturas_emitidas", numero, xml)
    emitidas.append({"numero": numero, "nit": cli[0], "cliente": cli[1], "fecha": d, "total": total, "remision": remision})
    remisiones.append({"remision": remision, "fecha": d, "nit": cli[0], "kg": kg})
    if cli == CLIENTES[0] and precio != PRECIO_PULPA:
        fugas_sembradas.append({"tipo": "Venta por debajo del contrato", "factura": numero,
                                "monto": (PRECIO_PULPA - precio) * kg})

# Fuga: remisiones despachadas sin factura
for j in range(3):
    d = fecha_al_azar(date(2026, 3, 1))
    kg = random.randint(3, 8) * 500
    rem = f"REM-{2100 + j}"
    remisiones.append({"remision": rem, "fecha": d, "nit": CLIENTES[0][0], "kg": kg})
    fugas_sembradas.append({"tipo": "Despacho sin facturar", "factura": rem, "monto": kg * PRECIO_PULPA})

# Cartera: recaudo de emitidas; 4 quedan vencidas > 90 dias sin gestion
vencidas = set(random.sample([e["numero"] for e in emitidas if e["fecha"] < date(2026, 3, 15)], 4))
recaudos = []
for e in emitidas:
    if e["numero"] in vencidas:
        fugas_sembradas.append({"tipo": "Cartera vencida sin gestion", "factura": e["numero"], "monto": e["total"]})
        continue
    recaudos.append({"factura": e["numero"], "fecha_recaudo": e["fecha"] + timedelta(days=random.randint(20, 45)), "valor": e["total"]})

# ---------- Contratos (texto, como si vinieran de PDF) ----------
contratos = {
"contrato_transportes_del_valle.txt": f"""CONTRATO MARCO DE PRESTACION DE SERVICIOS DE TRANSPORTE DE CARGA No. CT-2026-014

Entre AGROINDUSTRIAL LA CEIBA S.A.S., NIT 901.555.123-4, en adelante EL CONTRATANTE, y TRANSPORTES DEL VALLE S.A.S., NIT 900.111.222-1, en adelante EL TRANSPORTADOR, se celebra el presente contrato, que se regira por las siguientes clausulas:

PRIMERA. OBJETO. EL TRANSPORTADOR prestara el servicio de transporte terrestre de carga en vehiculo tipo tractomula desde la planta de EL CONTRATANTE en Palmira (Valle) hasta el puerto de Buenaventura, y viceversa cuando se requiera.

SEGUNDA. VIGENCIA. Desde el 1 de enero de 2026 hasta el 31 de diciembre de 2026, prorrogable por acuerdo escrito.

TERCERA. TARIFA. La tarifa por viaje sencillo Palmira - Buenaventura sera de UN MILLON OCHOCIENTOS CINCUENTA MIL PESOS ($1.850.000) antes de IVA. Esta tarifa incluye peajes, combustible y seguro de la mercancia hasta por $200.000.000 por viaje. La tarifa solo podra modificarse mediante otrosi firmado por ambas partes.

CUARTA. DESCUENTO POR VOLUMEN. Cuando en un mismo mes calendario EL CONTRATANTE utilice mas de cuarenta (40) viajes, EL TRANSPORTADOR reconocera un descuento del cinco por ciento (5%) sobre el valor total facturado por fletes en dicho mes, mediante nota credito expedida dentro de los quince (15) dias siguientes al cierre del mes.

QUINTA. FACTURACION Y PAGO. EL TRANSPORTADOR expedira una factura electronica por cada viaje. EL CONTRATANTE pagara dentro de los treinta (30) dias siguientes a la recepcion de la factura.

SEXTA. RESPONSABILIDAD. EL TRANSPORTADOR respondera por perdidas o averias de la mercancia conforme al Codigo de Comercio.

SEPTIMA. CONFIDENCIALIDAD. Las partes mantendran reserva sobre la informacion comercial intercambiada.

Para constancia se firma en Palmira el 15 de diciembre de 2025.
""",
"contrato_agroinsumos_del_pacifico.txt": f"""ACUERDO COMERCIAL DE SUMINISTRO No. AS-2026-03

Partes: AGROINSUMOS DEL PACIFICO S.A.S. (EL PROVEEDOR) y AGROINDUSTRIAL LA CEIBA S.A.S. (EL CLIENTE).

1. Productos y precios. EL PROVEEDOR suministrara urea granulada 46% en presentacion de bulto de 50 kg al precio unitario de CIENTO SESENTA Y CINCO MIL PESOS ($165.000) mas IVA, fijo durante el primer semestre de 2026.

2. Pedidos minimos. Cada pedido sera de al menos cuarenta (40) bultos.

3. Condiciones de pago. Plazo de pago de treinta (30) dias. Si EL CLIENTE paga dentro de los diez (10) dias calendario siguientes a la fecha de la factura, tendra derecho a un descuento financiero por pronto pago del dos por ciento (2%) sobre el valor total de la factura, el cual se reconocera mediante nota credito o se descontara del pago.

4. Entregas. En la planta de Palmira, sin costo adicional de transporte.

5. Vigencia. Del 1 de enero al 30 de junio de 2026.
""",
"contrato_venta_distribuidora_andina.txt": f"""CONTRATO DE SUMINISTRO DE PULPA DE FRUTA No. CV-2026-007

VENDEDOR: AGROINDUSTRIAL LA CEIBA S.A.S.
COMPRADOR: DISTRIBUIDORA ANDINA S.A., NIT 860.222.333-5

CLAUSULA 1. Objeto. Suministro de pulpa de maracuya congelada, en presentacion a granel, segun pedidos del COMPRADOR.

CLAUSULA 2. Precio. El precio pactado es de OCHO MIL CUATROCIENTOS PESOS ($8.400) por kilogramo, excluido de IVA, vigente para todo el ano 2026. Cualquier precio distinto requiere aprobacion escrita de la gerencia comercial del VENDEDOR.

CLAUSULA 3. Despacho y facturacion. Cada despacho se soporta con remision firmada y debe facturarse dentro de los cinco (5) dias habiles siguientes.

CLAUSULA 4. Pago. Treinta (30) dias desde la fecha de la factura.

CLAUSULA 5. Vigencia. Del 1 de enero al 31 de diciembre de 2026.
""",
}
for nombre, texto in contratos.items():
    with open(os.path.join(OUT, "contratos", nombre), "w", encoding="utf-8") as f:
        f.write(texto)

def a_csv(nombre, filas):
    with open(os.path.join(OUT, nombre), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(filas[0].keys()))
        w.writeheader()
        for fila in filas:
            w.writerow({k: (v.isoformat() if isinstance(v, date) else v) for k, v in fila.items()})

a_csv("pagos.csv", pagos)
a_csv("remisiones.csv", remisiones)
a_csv("recaudos.csv", recaudos)
with open(os.path.join(OUT, "_fugas_sembradas.json"), "w", encoding="utf-8") as f:
    json.dump(fugas_sembradas, f, ensure_ascii=False, indent=1, default=str)

print(f"Facturas recibidas: {len(recibidas)} | emitidas: {len(emitidas)} | pagos: {len(pagos)} | remisiones: {len(remisiones)}")
print(f"Fugas sembradas: {len(fugas_sembradas)} por COP {sum(f['monto'] for f in fugas_sembradas):,}")
