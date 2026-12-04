# 500 facturas electrónicas DIAN de prueba (ficticias)

Datos de prueba para el módulo Ontara Recupera. **Todo es ficticio y sin validez fiscal**: empresas, NIT, resoluciones de numeración, clave técnica y firmas. Ambiente = 2 (pruebas). Cada factura lo dice en su `cbc:Note`.

## Contenido

| Archivo | Qué es |
| --- | --- |
| `xml/` | 500 archivos, uno por factura, en el formato en que llegan de un proveedor: `AttachedDocument` con la factura UBL 2.1 (`Invoice`) dentro de un CDATA |
| `indice_facturas.csv` | Una fila por factura: archivo, número, CUFE, fecha, proveedor, subtotal, IVA, total |
| `anomalias_sembradas.json` | Las 22 anomalías sembradas a propósito, con su monto, para comprobar el detector |
| `generar_dian_500.py` | El generador (semilla fija: siempre produce lo mismo) |

## Escenario

Agroindustrial La Ceiba S.A.S. (NIT 901555123, Palmira) recibe 500 facturas de 10 proveedores entre enero y junio de 2026: fletes, urea, empaques, energía, mantenimiento, papelería, vigilancia, repuestos, fruta y laboratorio. Mismo escenario y contratos de `fixtures/recupera_demo/`.

## Qué trae cada factura

- Extensiones DIAN: control de numeración (resolución, prefijo, rango), proveedor de software, código de seguridad, proveedor de autorización (800197268) y código QR.
- CUFE SHA-384 calculado con la fórmula del anexo técnico: número + fecha + hora + subtotal + IVA (01) + INC (04) + ICA (03) + total + NIT emisor + NIT adquiriente + clave técnica + ambiente. La clave técnica es inventada, así que el CUFE no existe en la DIAN.
- Emisor y adquiriente con dirección, código de municipio, responsabilidad fiscal y correo; medio de pago crédito a 30 días; impuestos por línea y totales.
- La firma digital XAdES está omitida (marcada con un comentario).

## Anomalías sembradas (22, unos COP 29,2 millones)

| Tipo | Casos | Cómo detectarla |
| --- | --- | --- |
| Precio distinto al pactado | 12 | 8 fletes a 1.950.000 (contrato: 1.850.000) y 4 facturas de urea a 172.000 por bulto (acuerdo: 165.000) |
| IVA mal liquidado | 5 | El IVA facturado no es el 19 % de la base gravable |
| Casi duplicado | 5 | Mismo proveedor, servicio y valor, con otro número y 3 a 9 días después |

Para leerlas: tomar `cac:Attachment/cac:ExternalReference/cbc:Description` del `AttachedDocument`, parsear su texto como XML y leer la `Invoice`.
