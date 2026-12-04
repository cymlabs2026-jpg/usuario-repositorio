"""Capa 1 de Recupera: lector de facturas electrónicas de la DIAN (UBL 2.1).

Lee con código, nunca con Claude: a la IA solo le llega el texto que necesita entender (descripciones de línea), no
el XML. Soporta:
- `Invoice`, `CreditNote` y `DebitNote` directos.
- El contenedor `AttachedDocument` que exige la DIAN para enviar la factura al adquirente: el documento viene como
  texto (normalmente en un CDATA) dentro de `cac:Attachment/cac:ExternalReference/cbc:Description`. El mismo
  contenedor trae el `ApplicationResponse` de validación de la DIAN, que se ignora.

Usa `defusedxml` para no expandir entidades externas ni bombas de entidades (los XML vienen de terceros).
Los nombres de espacio se ignoran (`{*}`) porque los emisores usan prefijos distintos.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from xml.etree.ElementTree import Element

from defusedxml import ElementTree as DET

from ..ingesta import a_nit

TIPOS_RAIZ = {"Invoice": "factura", "CreditNote": "nota_credito", "DebitNote": "nota_debito"}
LINEAS = {"factura": ("InvoiceLine", "InvoicedQuantity"),
          "nota_credito": ("CreditNoteLine", "CreditedQuantity"),
          "nota_debito": ("DebitNoteLine", "DebitedQuantity")}
PATRON_REMISION = r"\bREM[-\s]?\d+\b"            # se puede cambiar por cliente en reglas/recupera.yaml


class XMLNoSoportado(ValueError):
    """El archivo no es una factura, nota crédito, nota débito ni AttachedDocument con una de ellas."""


@dataclass
class LineaFE:
    linea: int
    descripcion: str
    cantidad: float
    unidad: str | None
    precio_unitario: float
    valor: float
    ubicacion: str


@dataclass
class DocumentoFE:
    tipo: str                       # factura | nota_credito | nota_debito
    numero: str
    cufe: str | None
    nit_emisor: str
    nombre_emisor: str | None
    nit_receptor: str
    nombre_receptor: str | None
    fecha_emision: date
    fecha_vencimiento: date | None
    moneda: str
    subtotal: float | None
    impuestos: float | None
    total: float
    nota: str | None
    remision: str | None
    factura_referencia: str | None
    en_contenedor: bool             # venía dentro de un AttachedDocument
    lineas: list[LineaFE] = field(default_factory=list)
    # Detalle de impuestos del encabezado, uno por cac:TaxSubtotal: esquema DIAN (01 = IVA), base, tarifa y valor.
    impuestos_detalle: list[dict] = field(default_factory=list)
    iva_lineas: float | None = None  # suma del IVA liquidado en las líneas, si las líneas lo traen


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _ruta(*partes: str) -> str:
    return "/".join("{*}" + p for p in partes)


def _texto(nodo: Element, *partes: str) -> str | None:
    n = nodo.find(_ruta(*partes))
    if n is None or n.text is None:
        return None
    return n.text.strip() or None


def _numero(nodo: Element, *partes: str) -> float | None:
    t = _texto(nodo, *partes)
    if t is None:
        return None
    try:
        return float(t)
    except ValueError:
        return None


def _fecha(t: str | None) -> date | None:
    if not t:
        return None
    try:
        return date.fromisoformat(t[:10])
    except ValueError:
        return None


def _parte(raiz: Element, rol: str) -> tuple[str | None, str | None]:
    """NIT y razón social del emisor (AccountingSupplierParty) o del adquirente (AccountingCustomerParty)."""
    party = raiz.find(_ruta(rol, "Party"))
    if party is None:
        return None, None
    nit = (_texto(party, "PartyTaxScheme", "CompanyID") or _texto(party, "PartyLegalEntity", "CompanyID")
           or _texto(party, "PartyIdentification", "ID"))
    nombre = (_texto(party, "PartyTaxScheme", "RegistrationName")
              or _texto(party, "PartyLegalEntity", "RegistrationName") or _texto(party, "PartyName", "Name"))
    return a_nit(nit) if nit else None, nombre


def _documento(raiz: Element, en_contenedor: bool, patron_remision: str) -> DocumentoFE:
    tipo = TIPOS_RAIZ[_local(raiz.tag)]
    numero = _texto(raiz, "ID")
    fecha = _fecha(_texto(raiz, "IssueDate"))
    nit_e, nom_e = _parte(raiz, "AccountingSupplierParty")
    nit_r, nom_r = _parte(raiz, "AccountingCustomerParty")
    total = _numero(raiz, "LegalMonetaryTotal", "PayableAmount")
    faltan = [n for n, v in (("número", numero), ("fecha", fecha), ("NIT del emisor", nit_e),
                             ("NIT del adquirente", nit_r), ("total", total)) if v is None]
    if faltan:
        raise XMLNoSoportado("Al documento le falta: " + ", ".join(faltan))
    # Impuestos: solo los TaxTotal del encabezado (IVA, INC...). Las retenciones van en WithholdingTaxTotal.
    impuestos = [float(n.text) for t in raiz.findall("{*}TaxTotal")
                 for n in t.findall("{*}TaxAmount") if n.text and n.text.strip()]
    detalle = []
    for t in raiz.findall("{*}TaxTotal"):
        for st in t.findall("{*}TaxSubtotal"):
            detalle.append({"esquema": _texto(st, "TaxCategory", "TaxScheme", "ID"),
                            "nombre": _texto(st, "TaxCategory", "TaxScheme", "Name"),
                            "base": _numero(st, "TaxableAmount"), "tarifa": _numero(st, "TaxCategory", "Percent"),
                            "valor": _numero(st, "TaxAmount")})
    notas = [n.text.strip() for n in raiz.findall("{*}Note") if n.text and n.text.strip()]
    nota = "\n".join(notas) or None
    m = re.search(patron_remision, nota or "", re.IGNORECASE)
    tag_linea, tag_cant = LINEAS[tipo]
    lineas, iva_lineas = [], []
    for i, ln in enumerate(raiz.findall("{*}" + tag_linea), start=1):
        cant_nodo = ln.find("{*}" + tag_cant)
        cantidad = float(cant_nodo.text) if cant_nodo is not None and cant_nodo.text else 0.0
        valor = _numero(ln, "LineExtensionAmount") or 0.0
        iva_lineas += [_numero(st, "TaxAmount") or 0.0 for t in ln.findall("{*}TaxTotal")
                       for st in t.findall("{*}TaxSubtotal") if _texto(st, "TaxCategory", "TaxScheme", "ID") == "01"]
        precio = _numero(ln, "Price", "PriceAmount")
        if precio is None:
            precio = valor / cantidad if cantidad else 0.0
        lineas.append(LineaFE(
            linea=int(_texto(ln, "ID") or i) if (_texto(ln, "ID") or "").isdigit() else i,
            descripcion=_texto(ln, "Item", "Description") or _texto(ln, "Item", "Name") or "",
            cantidad=cantidad, unidad=cant_nodo.get("unitCode") if cant_nodo is not None else None,
            precio_unitario=precio, valor=valor, ubicacion=f"cac:{tag_linea}[{i}]"))
    vence = _fecha(_texto(raiz, "DueDate")) or _fecha(_texto(raiz, "PaymentMeans", "PaymentDueDate"))
    return DocumentoFE(
        tipo=tipo, numero=numero, cufe=_texto(raiz, "UUID"), nit_emisor=nit_e, nombre_emisor=nom_e,
        nit_receptor=nit_r, nombre_receptor=nom_r, fecha_emision=fecha, fecha_vencimiento=vence,
        moneda=_texto(raiz, "DocumentCurrencyCode") or "COP",
        subtotal=_numero(raiz, "LegalMonetaryTotal", "LineExtensionAmount"),
        impuestos=sum(impuestos) if impuestos else None, total=total, nota=nota,
        remision=m.group(0).upper().replace(" ", "-") if m else None,
        factura_referencia=(_texto(raiz, "BillingReference", "InvoiceDocumentReference", "ID")
                            or _texto(raiz, "DiscrepancyResponse", "ReferenceID")),
        en_contenedor=en_contenedor, lineas=lineas, impuestos_detalle=detalle,
        iva_lineas=round(sum(iva_lineas), 2) if iva_lineas else None)


def _parsear(contenido: bytes | str) -> Element:
    try:
        return DET.fromstring(contenido)
    except DET.ParseError as e:
        raise XMLNoSoportado(f"El archivo no es un XML válido: {e}") from None


def leer(contenido: bytes | str, patron_remision: str = PATRON_REMISION) -> DocumentoFE:
    """Lee un XML de la DIAN (directo o en AttachedDocument) y devuelve el documento normalizado."""
    raiz = _parsear(contenido)
    nombre = _local(raiz.tag)
    if nombre in TIPOS_RAIZ:
        return _documento(raiz, False, patron_remision)
    if nombre != "AttachedDocument":
        raise XMLNoSoportado(f"Tipo de documento no soportado: {nombre}")
    # El documento va en cac:Attachment; en cac:ParentDocumentLineReference viene la respuesta de la DIAN.
    for desc in raiz.findall(_ruta("Attachment", "ExternalReference", "Description")):
        texto = (desc.text or "").strip()
        if not texto.startswith("<"):
            continue
        interno = _parsear(texto.encode("utf-8"))
        if _local(interno.tag) in TIPOS_RAIZ:
            doc = _documento(interno, True, patron_remision)
            if not doc.cufe:   # algunos emisores solo ponen el CUFE en el contenedor
                doc.cufe = _texto(raiz, "ParentDocumentLineReference", "DocumentReference", "UUID")
            return doc
    raise XMLNoSoportado("El AttachedDocument no trae una factura, nota crédito ni nota débito.")
