"""Genera 500 facturas electronicas de PRUEBA en formato DIAN (Colombia).

Todo es FICTICIO: empresas, NIT, resoluciones, claves tecnicas y firmas. Los
CUFE se calculan con la formula del anexo tecnico, pero con una clave tecnica
inventada, asi que no existen ni validan ante la DIAN. Ambiente = 2 (pruebas).

Estructura de cada archivo (como las entrega un proveedor real):
  AttachedDocument (contenedor)
    └─ cac:Attachment/.../cbc:Description  ->  CDATA con la factura UBL 2.1 (Invoice)

Escenario: 500 facturas que Agroindustrial La Ceiba S.A.S. (ficticia) recibe
de 10 proveedores entre enero y junio de 2026. Se siembran anomalias conocidas
para probar el detector de Ontara Recupera (ver anomalias_sembradas.json).
"""
import csv, hashlib, json, os, random
from datetime import date, datetime, timedelta

random.seed(2026)
BASE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(BASE, "xml")
os.makedirs(OUT, exist_ok=True)

AMBIENTE = "2"            # 1 produccion, 2 pruebas
CLAVE_TECNICA = "fc8eac422eba16e22ffd8c6f94b3f40a6e38162c"  # FICTICIA
IVA = 0.19

ADQ = {"nit": "901555123", "dv": "4", "nombre": "AGROINDUSTRIAL LA CEIBA S.A.S.",
       "dir": "KM 3 VIA PALMIRA - CANDELARIA", "mun": "76520", "ciudad": "PALMIRA",
       "dpto": "VALLE DEL CAUCA", "cod_dpto": "76", "correo": "facturacion@laceiba.example"}

# nit, dv, nombre, prefijo, municipio, ciudad, item, descripcion, unidad, precio, iva, cantidad(min,max), n_facturas
PROV = [
    ("900111222", "1", "TRANSPORTES DEL VALLE S.A.S.", "TDV", "76001", "CALI", "FLT-PB", "Flete tractomula Palmira - Buenaventura", "VJE", 1850000, True, (1, 1), 120),
    ("900333444", "7", "AGROINSUMOS DEL PACIFICO S.A.S.", "AGP", "76001", "CALI", "UREA46-50", "Urea granulada 46% bulto 50 kg", "BLT", 165000, True, (40, 120), 40),
    ("800555666", "3", "EMPAQUES CALI LTDA.", "EMC", "76001", "CALI", "BOL-PE-20", "Bolsa polietileno 20 kg calibre 3", "UND", 1250, True, (2000, 9000), 45),
    ("901777888", "2", "ENERGIA Y GAS DE OCCIDENTE S.A. E.S.P.", "EGO", "76520", "PALMIRA", "KWH-IND", "Energia electrica industrial", "KWH", 780, True, (25000, 60000), 12),
    ("830999000", "5", "MANTENIMIENTOS INDUSTRIALES MIV S.A.S.", "MIV", "76520", "PALMIRA", "MTO-PREV", "Mantenimiento preventivo linea de pulpa", "UND", 2400000, True, (1, 3), 48),
    ("900121314", "9", "PAPELERIA EL ESCRITORIO S.A.S.", "PES", "76520", "PALMIRA", "PAP-VAR", "Papeleria y utiles de oficina", "UND", 85000, True, (1, 8), 40),
    ("901151617", "6", "SEGURIDAD PRIVADA CENTINELA LTDA.", "SPC", "76001", "CALI", "VIG-24H", "Servicio de vigilancia 24 horas", "MES", 9800000, True, (1, 1), 6),
    ("800181920", "4", "REPUESTOS AGRICOLAS DEL SUR S.A.S.", "RAS", "76520", "PALMIRA", "REP-BOM", "Repuestos para bomba centrifuga", "UND", 320000, True, (1, 6), 60),
    ("900232425", "8", "FRUTAS FRESCAS DEL TOLIMA S.A.S.", "FFT", "73001", "IBAGUE", "MARAC-KG", "Maracuya fresco de primera", "KGM", 2900, False, (3000, 9000), 90),
    ("901262728", "0", "LABORATORIO CALIDAD AGRO S.A.S.", "LCA", "76001", "CALI", "ANL-MIC", "Analisis microbiologico de pulpa", "UND", 180000, True, (2, 10), 39),
]
assert sum(p[-1] for p in PROV) == 500

anomalias = []
indice = []

def dv_txt(n):
    return n

def cufe(num, fec, hor, val_sub, iva, val_tot, nit_ofe, num_adq):
    # NumFac + FecFac + HorFac + ValFac + CodImp1 + ValImp1 + CodImp2 + ValImp2 + CodImp3 + ValImp3 + ValTot + NitOFE + NumAdq + ClTec + TipoAmbiente
    s = (f"{num}{fec}{hor}{val_sub:.2f}01{iva:.2f}04{0:.2f}03{0:.2f}{val_tot:.2f}"
         f"{nit_ofe}{num_adq}{CLAVE_TECNICA}{AMBIENTE}")
    return hashlib.sha384(s.encode()).hexdigest()

def parte(p, rol):
    nit, dv, nombre, mun, ciudad, dpto, cod_dpto, direc, correo = p
    return f"""  <cac:{rol}>
    <cbc:AdditionalAccountID>1</cbc:AdditionalAccountID>
    <cac:Party>
      <cac:PartyName><cbc:Name>{nombre}</cbc:Name></cac:PartyName>
      <cac:PhysicalLocation><cac:Address>
        <cbc:ID>{mun}</cbc:ID><cbc:CityName>{ciudad}</cbc:CityName>
        <cbc:CountrySubentity>{dpto}</cbc:CountrySubentity><cbc:CountrySubentityCode>{cod_dpto}</cbc:CountrySubentityCode>
        <cac:AddressLine><cbc:Line>{direc}</cbc:Line></cac:AddressLine>
        <cac:Country><cbc:IdentificationCode>CO</cbc:IdentificationCode><cbc:Name languageID="es">Colombia</cbc:Name></cac:Country>
      </cac:Address></cac:PhysicalLocation>
      <cac:PartyTaxScheme>
        <cbc:RegistrationName>{nombre}</cbc:RegistrationName>
        <cbc:CompanyID schemeAgencyID="195" schemeAgencyName="CO, DIAN (Dirección de Impuestos y Aduanas Nacionales)" schemeID="{dv}" schemeName="31">{nit}</cbc:CompanyID>
        <cbc:TaxLevelCode listName="48">O-13</cbc:TaxLevelCode>
        <cac:TaxScheme><cbc:ID>01</cbc:ID><cbc:Name>IVA</cbc:Name></cac:TaxScheme>
      </cac:PartyTaxScheme>
      <cac:PartyLegalEntity>
        <cbc:RegistrationName>{nombre}</cbc:RegistrationName>
        <cbc:CompanyID schemeAgencyID="195" schemeID="{dv}" schemeName="31">{nit}</cbc:CompanyID>
      </cac:PartyLegalEntity>
      <cac:Contact><cbc:ElectronicMail>{correo}</cbc:ElectronicMail></cac:Contact>
    </cac:Party>
  </cac:{rol}>"""

def invoice_xml(prov, numero, consec, prefijo, fecha, hora, lineas, nota):
    sub = sum(l["cant"] * l["precio"] for l in lineas)
    iva = round(sum(l["cant"] * l["precio"] * (IVA if l["iva"] else 0) for l in lineas), 2)
    if nota.get("iva_mal"):
        iva = round(iva * 1.10, 2)          # anomalia: IVA mal liquidado
    tot = round(sub + iva, 2)
    cu = cufe(numero, fecha.isoformat(), hora, sub, iva, tot, prov[0], ADQ["nit"])
    vence = fecha + timedelta(days=30)
    ofe = (prov[0], prov[1], prov[2], prov[4], prov[5], "VALLE DEL CAUCA" if prov[4].startswith("76") else "TOLIMA",
           prov[4][:2], f"CALLE {random.randint(5, 80)} # {random.randint(1, 60)}-{random.randint(1, 99)}", f"facturacion@{prov[3].lower()}.example")
    adq = (ADQ["nit"], ADQ["dv"], ADQ["nombre"], ADQ["mun"], ADQ["ciudad"], ADQ["dpto"], ADQ["cod_dpto"], ADQ["dir"], ADQ["correo"])
    qr = (f"NumFac: {numero} FecFac: {fecha.isoformat()} HorFac: {hora} NitFac: {prov[0]} DocAdq: {ADQ['nit']} "
          f"ValFac: {sub:.2f} ValIva: {iva:.2f} ValOtroIm: 0.00 ValTolFac: {tot:.2f} CUFE: {cu} "
          f"https://catalogo-vpfe-hab.dian.gov.co/document/searchqr?documentkey={cu}")
    filas = []
    for i, l in enumerate(lineas, 1):
        base = l["cant"] * l["precio"]
        iva_l = round(base * (IVA if l["iva"] else 0), 2)
        pct = "19.00" if l["iva"] else "0.00"
        filas.append(f"""  <cac:InvoiceLine>
    <cbc:ID>{i}</cbc:ID>
    <cbc:InvoicedQuantity unitCode="{l['unidad']}">{l['cant']}</cbc:InvoicedQuantity>
    <cbc:LineExtensionAmount currencyID="COP">{base:.2f}</cbc:LineExtensionAmount>
    <cac:TaxTotal>
      <cbc:TaxAmount currencyID="COP">{iva_l:.2f}</cbc:TaxAmount>
      <cac:TaxSubtotal>
        <cbc:TaxableAmount currencyID="COP">{base:.2f}</cbc:TaxableAmount>
        <cbc:TaxAmount currencyID="COP">{iva_l:.2f}</cbc:TaxAmount>
        <cac:TaxCategory><cbc:Percent>{pct}</cbc:Percent><cac:TaxScheme><cbc:ID>01</cbc:ID><cbc:Name>IVA</cbc:Name></cac:TaxScheme></cac:TaxCategory>
      </cac:TaxSubtotal>
    </cac:TaxTotal>
    <cac:Item>
      <cbc:Description>{l['desc']}</cbc:Description>
      <cac:StandardItemIdentification><cbc:ID schemeID="999" schemeName="Estándar de adopción del contribuyente">{l['codigo']}</cbc:ID></cac:StandardItemIdentification>
    </cac:Item>
    <cac:Price><cbc:PriceAmount currencyID="COP">{l['precio']:.2f}</cbc:PriceAmount><cbc:BaseQuantity unitCode="{l['unidad']}">1</cbc:BaseQuantity></cac:Price>
  </cac:InvoiceLine>""")
    base_iva = sum(l["cant"] * l["precio"] for l in lineas if l["iva"])
    xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2" xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2" xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2" xmlns:ext="urn:oasis:names:specification:ubl:schema:xsd:CommonExtensionComponents-2" xmlns:sts="dian:gov:co:facturaelectronica:Structures-2-1" xmlns:ds="http://www.w3.org/2000/09/xmldsig#">
  <ext:UBLExtensions>
    <ext:UBLExtension><ext:ExtensionContent>
      <sts:DianExtensions>
        <sts:InvoiceControl>
          <sts:InvoiceAuthorization>18764{random.randint(10**9, 10**10 - 1)}</sts:InvoiceAuthorization>
          <sts:AuthorizationPeriod><cbc:StartDate>2025-07-01</cbc:StartDate><cbc:EndDate>2027-07-01</cbc:EndDate></sts:AuthorizationPeriod>
          <sts:AuthorizedInvoices><sts:Prefix>{prefijo}</sts:Prefix><sts:From>1</sts:From><sts:To>50000</sts:To></sts:AuthorizedInvoices>
        </sts:InvoiceControl>
        <sts:InvoiceSource><cbc:IdentificationCode listAgencyID="6" listAgencyName="United Nations Economic Commission for Europe" listSchemeURI="urn:oasis:names:specification:ubl:codelist:gc:CountryIdentificationCode-2.1">CO</cbc:IdentificationCode></sts:InvoiceSource>
        <sts:SoftwareProvider>
          <sts:ProviderID schemeAgencyID="195" schemeID="{prov[1]}" schemeName="31">{prov[0]}</sts:ProviderID>
          <sts:SoftwareID schemeAgencyID="195">00000000-0000-0000-0000-{prov[0]}000</sts:SoftwareID>
        </sts:SoftwareProvider>
        <sts:SoftwareSecurityCode schemeAgencyID="195">{hashlib.sha384(numero.encode()).hexdigest()}</sts:SoftwareSecurityCode>
        <sts:AuthorizationProvider><sts:AuthorizationProviderID schemeAgencyID="195" schemeID="4" schemeName="31">800197268</sts:AuthorizationProviderID></sts:AuthorizationProvider>
        <sts:QRCode>{qr}</sts:QRCode>
      </sts:DianExtensions>
    </ext:ExtensionContent></ext:UBLExtension>
    <ext:UBLExtension><ext:ExtensionContent><!-- Firma digital XAdES omitida: documento de prueba ficticio --></ext:ExtensionContent></ext:UBLExtension>
  </ext:UBLExtensions>
  <cbc:UBLVersionID>UBL 2.1</cbc:UBLVersionID>
  <cbc:CustomizationID>10</cbc:CustomizationID>
  <cbc:ProfileID>DIAN 2.1: Factura Electrónica de Venta</cbc:ProfileID>
  <cbc:ProfileExecutionID>{AMBIENTE}</cbc:ProfileExecutionID>
  <cbc:ID>{numero}</cbc:ID>
  <cbc:UUID schemeID="{AMBIENTE}" schemeName="CUFE-SHA384">{cu}</cbc:UUID>
  <cbc:IssueDate>{fecha.isoformat()}</cbc:IssueDate>
  <cbc:IssueTime>{hora}</cbc:IssueTime>
  <cbc:DueDate>{vence.isoformat()}</cbc:DueDate>
  <cbc:InvoiceTypeCode>01</cbc:InvoiceTypeCode>
  <cbc:Note>DOCUMENTO DE PRUEBA FICTICIO - SIN VALIDEZ FISCAL. {nota.get('texto', '')}</cbc:Note>
  <cbc:DocumentCurrencyCode listAgencyID="6" listAgencyName="United Nations Economic Commission for Europe" listID="ISO 4217 Alpha">COP</cbc:DocumentCurrencyCode>
  <cbc:LineCountNumeric>{len(lineas)}</cbc:LineCountNumeric>
  <cac:OrderReference><cbc:ID>OC-{random.randint(10000, 99999)}</cbc:ID></cac:OrderReference>
{parte(ofe, 'AccountingSupplierParty')}
{parte(adq, 'AccountingCustomerParty')}
  <cac:PaymentMeans>
    <cbc:ID>2</cbc:ID>
    <cbc:PaymentMeansCode>42</cbc:PaymentMeansCode>
    <cbc:PaymentDueDate>{vence.isoformat()}</cbc:PaymentDueDate>
  </cac:PaymentMeans>
  <cac:TaxTotal>
    <cbc:TaxAmount currencyID="COP">{iva:.2f}</cbc:TaxAmount>
    <cac:TaxSubtotal>
      <cbc:TaxableAmount currencyID="COP">{base_iva:.2f}</cbc:TaxableAmount>
      <cbc:TaxAmount currencyID="COP">{iva:.2f}</cbc:TaxAmount>
      <cac:TaxCategory><cbc:Percent>19.00</cbc:Percent><cac:TaxScheme><cbc:ID>01</cbc:ID><cbc:Name>IVA</cbc:Name></cac:TaxScheme></cac:TaxCategory>
    </cac:TaxSubtotal>
  </cac:TaxTotal>
  <cac:LegalMonetaryTotal>
    <cbc:LineExtensionAmount currencyID="COP">{sub:.2f}</cbc:LineExtensionAmount>
    <cbc:TaxExclusiveAmount currencyID="COP">{base_iva:.2f}</cbc:TaxExclusiveAmount>
    <cbc:TaxInclusiveAmount currencyID="COP">{tot:.2f}</cbc:TaxInclusiveAmount>
    <cbc:PayableAmount currencyID="COP">{tot:.2f}</cbc:PayableAmount>
  </cac:LegalMonetaryTotal>
{chr(10).join(filas)}
</Invoice>"""
    return xml, cu, sub, iva, tot

def attached(prov, numero, fecha, hora, inv_xml, cu):
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<AttachedDocument xmlns="urn:oasis:names:specification:ubl:schema:xsd:AttachedDocument-2" xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2" xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2" xmlns:ext="urn:oasis:names:specification:ubl:schema:xsd:CommonExtensionComponents-2" xmlns:ds="http://www.w3.org/2000/09/xmldsig#">
  <ext:UBLExtensions><ext:UBLExtension><ext:ExtensionContent><!-- Firma digital omitida: documento de prueba ficticio --></ext:ExtensionContent></ext:UBLExtension></ext:UBLExtensions>
  <cbc:UBLVersionID>UBL 2.1</cbc:UBLVersionID>
  <cbc:CustomizationID>Documentos adjuntos</cbc:CustomizationID>
  <cbc:ProfileID>Factura Electrónica de Venta</cbc:ProfileID>
  <cbc:ProfileExecutionID>{AMBIENTE}</cbc:ProfileExecutionID>
  <cbc:ID>{numero}</cbc:ID>
  <cbc:IssueDate>{fecha.isoformat()}</cbc:IssueDate>
  <cbc:IssueTime>{hora}</cbc:IssueTime>
  <cbc:DocumentType>Contenedor de Factura Electrónica</cbc:DocumentType>
  <cbc:ParentDocumentID>{numero}</cbc:ParentDocumentID>
  <cac:SenderParty><cac:PartyTaxScheme><cbc:RegistrationName>{prov[2]}</cbc:RegistrationName><cbc:CompanyID schemeAgencyID="195" schemeID="{prov[1]}" schemeName="31">{prov[0]}</cbc:CompanyID><cbc:TaxLevelCode listName="48">O-13</cbc:TaxLevelCode><cac:TaxScheme><cbc:ID>01</cbc:ID><cbc:Name>IVA</cbc:Name></cac:TaxScheme></cac:PartyTaxScheme></cac:SenderParty>
  <cac:ReceiverParty><cac:PartyTaxScheme><cbc:RegistrationName>{ADQ['nombre']}</cbc:RegistrationName><cbc:CompanyID schemeAgencyID="195" schemeID="{ADQ['dv']}" schemeName="31">{ADQ['nit']}</cbc:CompanyID><cbc:TaxLevelCode listName="48">O-13</cbc:TaxLevelCode><cac:TaxScheme><cbc:ID>01</cbc:ID><cbc:Name>IVA</cbc:Name></cac:TaxScheme></cac:PartyTaxScheme></cac:ReceiverParty>
  <cac:Attachment><cac:ExternalReference>
    <cbc:MimeCode>text/xml</cbc:MimeCode>
    <cbc:EncodingCode>UTF-8</cbc:EncodingCode>
    <cbc:Description><![CDATA[{inv_xml}]]></cbc:Description>
  </cac:ExternalReference></cac:Attachment>
  <cac:ParentDocumentLineReference><cbc:LineID>1</cbc:LineID><cac:DocumentReference>
    <cbc:ID>{numero}</cbc:ID>
    <cbc:UUID schemeName="CUFE-SHA384">{cu}</cbc:UUID>
    <cbc:IssueDate>{fecha.isoformat()}</cbc:IssueDate>
    <cbc:DocumentType>ApplicationResponse</cbc:DocumentType>
    <cac:ResultOfVerification>
      <cbc:ValidatorID>Unidad Especial Dirección de Impuestos y Aduanas Nacionales</cbc:ValidatorID>
      <cbc:ValidationResultCode>02</cbc:ValidationResultCode>
      <cbc:ValidationDate>{fecha.isoformat()}</cbc:ValidationDate>
      <cbc:ValidationTime>{hora}</cbc:ValidationTime>
    </cac:ResultOfVerification>
  </cac:DocumentReference></cac:ParentDocumentLineReference>
</AttachedDocument>
"""

def fecha_hora():
    d = date(2026, 1, 1) + timedelta(days=random.randint(0, 180))
    h = f"{random.randint(7, 18):02d}:{random.randint(0, 59):02d}:{random.randint(0, 59):02d}-05:00"
    return d, h

consec = {p[3]: random.randint(1000, 4000) for p in PROV}
guardadas = []

def emitir(prov, lineas, nota=None, fecha=None, hora=None):
    nota = nota or {}
    if fecha is None:
        fecha, hora = fecha_hora()
    consec[prov[3]] += 1
    numero = f"{prov[3]}{consec[prov[3]]}"
    inv, cu, sub, iva, tot = invoice_xml(prov, numero, consec[prov[3]], prov[3], fecha, hora, lineas, nota)
    nombre = f"ad{prov[0]}{fecha.strftime('%y')}{consec[prov[3]]:08d}.xml"
    with open(os.path.join(OUT, nombre), "w", encoding="utf-8") as f:
        f.write(attached(prov, numero, fecha, hora, inv, cu))
    fila = {"archivo": nombre, "numero": numero, "cufe": cu, "fecha": fecha.isoformat(), "nit_proveedor": prov[0],
            "proveedor": prov[2], "descripcion": lineas[0]["desc"], "cantidad": sum(l["cant"] for l in lineas),
            "subtotal": f"{sub:.2f}", "iva": f"{iva:.2f}", "total": f"{tot:.2f}"}
    indice.append(fila)
    guardadas.append((prov, lineas, fecha, hora, fila))
    return fila

for prov in PROV:
    for _ in range(prov[-1]):
        cant = random.randint(*prov[11])
        precio = prov[9]
        if prov[3] in ("EGO", "PES", "RAS", "LCA", "EMC"):
            precio = round(prov[9] * random.uniform(0.95, 1.05))
        lineas = [{"desc": prov[7], "codigo": prov[6], "unidad": prov[8], "cant": cant, "precio": precio, "iva": prov[10]}]
        emitir(prov, lineas)

# ---- Anomalias sembradas (sobre facturas ya creadas: se reescriben) ----
def reescribir(idx, cambios, tipo, detalle, monto):
    prov, lineas, fecha, hora, fila = guardadas[idx]
    nuevas = [dict(l, **cambios.get("linea", {})) for l in lineas]
    numero = fila["numero"]
    inv, cu, sub, iva, tot = invoice_xml(prov, numero, 0, prov[3], fecha, hora, nuevas, cambios.get("nota", {}))
    with open(os.path.join(OUT, fila["archivo"]), "w", encoding="utf-8") as f:
        f.write(attached(prov, numero, fecha, hora, inv, cu))
    fila.update({"cufe": cu, "subtotal": f"{sub:.2f}", "iva": f"{iva:.2f}", "total": f"{tot:.2f}"})
    anomalias.append({"tipo": tipo, "numero": numero, "archivo": fila["archivo"], "proveedor": prov[2], "detalle": detalle, "monto_cop": round(monto)})

idx_por = lambda pref: [i for i, g in enumerate(guardadas) if g[0][3] == pref]

# 1. Fletes facturados por encima de la tarifa pactada (1.850.000)
for i in random.sample(idx_por("TDV"), 8):
    reescribir(i, {"linea": {"precio": 1950000}}, "Precio distinto al pactado",
               "Flete facturado a 1.950.000 vs 1.850.000 del contrato CT-2026-014", 100000 * 1.19)
# 2. Urea por encima del precio pactado (165.000)
for i in random.sample(idx_por("AGP"), 4):
    cant = guardadas[i][1][0]["cant"]
    reescribir(i, {"linea": {"precio": 172000}}, "Precio distinto al pactado",
               f"Urea a 172.000 por bulto vs 165.000 del acuerdo AS-2026-03 ({cant} bultos)", 7000 * cant * 1.19)
# 3. IVA mal liquidado (10 % de mas sobre el IVA correcto)
for i in random.sample(idx_por("RAS") + idx_por("PES"), 5):
    prov, lineas, *_ = guardadas[i]
    base = sum(l["cant"] * l["precio"] for l in lineas)
    reescribir(i, {"nota": {"iva_mal": True}}, "IVA mal liquidado",
               "El IVA facturado no corresponde al 19 % de la base gravable", base * IVA * 0.10)

# 4. Casi duplicados: el mismo servicio facturado otra vez con otro numero, dias despues
for i in random.sample(idx_por("MIV"), 3) + random.sample(idx_por("LCA"), 2):
    prov, lineas, fecha, hora, fila = guardadas[i]
    f2 = fecha + timedelta(days=random.randint(3, 9))
    nueva = emitir(prov, lineas, {"texto": ""}, f2, hora)
    anomalias.append({"tipo": "Casi duplicado", "numero": nueva["numero"], "archivo": nueva["archivo"], "proveedor": prov[2],
                      "detalle": f"Mismo servicio y valor que {fila['numero']}, {(f2 - fecha).days} dias despues",
                      "monto_cop": round(float(nueva["total"]))})

# Para mantener 500 exactas, se retiran 5 facturas normales de papeleria (sin anomalias)
marcadas = {a["numero"] for a in anomalias}
retirables = [g for g in guardadas if g[0][3] == "PES" and g[4]["numero"] not in marcadas][:5]
for g in retirables:
    os.remove(os.path.join(OUT, g[4]["archivo"]))
    indice.remove(g[4])

with open(os.path.join(BASE, "indice_facturas.csv"), "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=list(indice[0].keys()))
    w.writeheader()
    w.writerows(sorted(indice, key=lambda r: (r["fecha"], r["numero"])))
with open(os.path.join(BASE, "anomalias_sembradas.json"), "w", encoding="utf-8") as f:
    json.dump(anomalias, f, ensure_ascii=False, indent=1)

print(f"Facturas: {len(indice)} | archivos: {len(os.listdir(OUT))} | anomalias: {len(anomalias)} por COP {sum(a['monto_cop'] for a in anomalias):,}")
