# Ontara Recupera: plan de integración (paso 1)

Estado: **aprobado el 4 de diciembre de 2026** con las opciones por defecto de la sección 10. Avance por paso en la sección 11. Fecha: 4 de diciembre de 2026.

Este documento responde al punto 2 del encargo: cómo está hecho hoy Ontara, qué archivos se crean o tocan, cómo
encaja Recupera en las tres capas, qué entidades se reutilizan, qué dependencias entran, los riesgos y las preguntas
que no se pueden resolver leyendo el código.

**Versión 2 (4 dic 2026):** revisada con `demo_ontara_recupera.zip`, que ya está en `fixtures/recupera_demo/`. La
sección 0 resume lo que la demo fija; las preguntas que respondió quedan marcadas en la sección 10.

---

## 0. Lo que fija la demo (Agroindustrial La Ceiba S.A.S., ficticia)

Contenido: 461 facturas recibidas y 60 emitidas en XML UBL 2.1, 3 contratos en TXT, `pagos.csv` (464 filas),
`remisiones.csv` (63), `recaudos.csv`, `terminos_extraidos_por_claude.json`, `_fugas_sembradas.json`, el detector de
referencia (`detector.py`) y su salida (`resultado.json`, `hallazgos.csv`, `etapas.csv`, `escenarios.csv`). Período:
enero a junio de 2026; fecha de corte de la auditoría: **15 de julio de 2026**.

**Meta verificada en `resultado.json`:** 28 hallazgos, COP 200.809.772 = 96.859.772 recuperable + 103.950.000 de
cartera en riesgo (4 facturas: LCE-5009, LCE-5039, LCE-5042, LCE-5043).

| Tipo sembrado | N.º | Regla del plan | Cómo lo calcula la demo (y así lo hará el módulo) |
| --- | --- | --- | --- |
| Precio distinto al pactado | 6 | 1 | Fletes TRA a $1.950.000 vs. $1.850.000 pactado antes de IVA: (precio − pactado) × cantidad × 1,19 = $119.000 c/u |
| Descuento no aplicado (volumen) | 1 | 2 | Marzo con 44 viajes > 40 y sin nota crédito: 5 % × **total facturado con IVA** del mes = $4.843.300 |
| Descuento no aplicado (pronto pago) | 3 | 3 | Urea pagada ≤ 10 días por el valor completo: 2 % × total de la factura |
| Pago duplicado | 3 | 4 | Misma factura en `pagos.csv` más de una vez: total × (pagos − 1) |
| Casi duplicado | 2 | 5 | MAN1031 y MAN1032 (consecutivo sin guion) iguales a facturas de MAN de ≤ 15 días antes; monto = total de la factura repetida. Se excluyen los proveedores con contrato (fletes y urea), que es lo que evita las 218 falsas alarmas |
| Venta por debajo del contrato | 6 | 6 | Pulpa a Distribuidora Andina bajo $8.400/kg: (pactado − facturado) × kg, sin IVA (excluido) |
| Despacho sin facturar | 3 | 7 | Remisión que ninguna factura emitida cita en `cbc:Note` ("Remision REM-xxxx"): kg × $8.400 |
| Cartera vencida sin gestión | 4 | 8 | Factura emitida sin recaudo con más de 60 días desde el vencimiento al corte; monto = total |

Lo que la demo **no** trae: ningún `AttachedDocument`, ninguna nota crédito ni débito, ningún PDF ni DOCX, ningún
reporte de cartera del módulo Cartera, y ninguna llamada real a Claude (el detector estima los tokens con 2,8
caracteres por token; los precios coinciden con los del encargo y usa COP 3.500 por dólar).

Consecuencias para el diseño:
- **Regla 8 sin reporte de cartera.** La demo calcula la cartera abierta con las facturas emitidas menos los
  recaudos. La regla 8 hará eso, y si el cliente además carga el reporte de cartera de Ontara, usa esas facturas con
  saldo vía `reglas.resumen_por_cliente`. Cartera sigue sin cambios.
- **Recaudos sin NIT.** `recaudos.csv` trae factura, fecha y valor, pero la plantilla `Recaudo` de Ontara exige NIT.
  Recupera completa el NIT cruzando con la factura emitida antes del semáforo, sin cambiar la plantilla.
- **Remisiones** traen remisión, fecha, NIT y kg (sin producto): el producto y el precio salen del contrato de venta.
- **Fechas de vencimiento:** se usa `cbc:DueDate` del XML (en la demo coincide con emisión + 30 días).
- **Base del descuento por volumen con IVA**, como la demo; queda como parámetro `volumen_base_incluye_iva: true`.
- **Coincidencia con lo sembrado:** la prueba compara por tipo, referencia y monto; el descuento por volumen se
  compara por mes ("Fletes marzo 2026"), porque no tiene número de factura.

---

## 1. Lo que hay hoy en el repositorio

| Tema | Cómo está hecho | Consecuencia para Recupera |
| --- | --- | --- |
| Lenguaje y frameworks | Python 3.12, pandas, SQLAlchemy 2 (Core, sin ORM), Streamlit 1.42 con `st.login`, PyYAML, Plotly, SDK `anthropic` 2.x (2.17 instalado), pytest | Recupera se escribe igual: Python, SQLAlchemy Core, Streamlit, pytest |
| Base de datos | **PostgreSQL por cliente en Cloud SQL** (`DATABASE_URL`), SQLite local y en pruebas. **No hay BigQuery** | Los datos normalizados van a la misma base del cliente, no a BigQuery (ver §8) |
| Aislamiento por cliente | "Un cliente = un servicio de Cloud Run + una base". No hay columna `empresa_id` en ninguna tabla | El aislamiento ya está dado por el despliegue; `Empresa` no necesita ser una tabla multi-cliente (ver §4) |
| Migraciones | `metadata.create_all` + `db._migrar` (agrega columnas nuevas con valor por defecto o vacías). No hay Alembic | Las tablas nuevas se crean solas; se sigue esa convención (ver riesgo R6) |
| Capa 1, integración | `ontara/ingesta.py` (lee CSV/Excel, pesos `$ 1.234.567,50`, NIT con DV, fechas día/mes/año), `ontara/calidad.py` (semáforo de 8 validaciones con número de fila) | Se reutilizan tal cual para pagos, remisiones y recaudos |
| Capa 2, ontología | `plantillas/comercial.yaml` define objetos (Factura, Venta, LineaVenta, Recaudo, CuentaPorPagar, Existencia, Pedido) con sinónimos de columnas; `ontologia.sugerir_mapeo` propone el mapeo sin IA; el mapeo elegido se guarda en `cargas.mapeo` | El "mapeo de columnas configurable por cliente" ya existe; se agregan los objetos `PagoProveedor` y `Remision` |
| Capa 2, reglas | `reglas/<paquete>.yaml` con `parametros` y `descripciones`; versiones por cliente en la tabla `reglas_version`; la página Reglas se arma sola | Los parámetros de las 8 reglas, tarifas y modelos de Claude van en `reglas/recupera.yaml` y se versionan igual |
| Capa 3, aplicación | `ontara/decisiones.py` (memoria de decisiones con estados `pendiente → aprobada/ajustada → ejecutada`, `acciones` con usuario y fecha), `paquetes.py` (registro de paquetes), `app/streamlit_app.py` (bandeja, cargar, impacto, asistente, reglas, aprendizaje, accesos) | Recupera tiene su propio ciclo de vida (ver §4.3), pero reutiliza el patrón de bitácora y la app |
| Cartera | `decisiones.detectar_cartera` + `reglas.evaluar_cartera` + `reglas.resumen_por_cliente` sobre la tabla `facturas` (foto de facturas con saldo por corte). Recaudos: tabla `recaudos` y `aprendizaje.recaudos_por_factura` | La regla 8 lee estas mismas tablas y funciones, sin cambiarlas |
| Claude | `ontara/asistente.py`: chat con 4 herramientas de solo lectura, modelo en `ONTARA_MODELO`, **seudonimización** de nombres y NIT antes de salir a la API (Ley 1581), registro en `consultas_ia` | Recupera usa el mismo cliente del SDK y el mismo seudonimizador; agrega su registro de uso con tokens y costo |
| Google Cloud | `Dockerfile` para Cloud Run; `ANTHROPIC_API_KEY`, `DATABASE_URL` y usuarios se montan desde **Secret Manager** con `--set-secrets` (README) | La clave de Claude ya está fuera del código; no se usa Cloud Storage todavía |
| Acceso | `ontara/acceso.py`: login Google/Microsoft o clave PBKDF2, roles `lider` y `gerente`, bitácora `accesos` | Se agrega un rol para el analista que valida hallazgos (pregunta P7) |
| Pruebas | `pytest` en `tests/`, base SQLite en memoria (`conftest.motor`). Hoy: **120 pruebas pasan** | Cada regla y cada conector de Recupera tendrán sus pruebas en `tests/recupera/` |
| PR abiertos | #8 (demo web en Streamlit Cloud) y #9 (seguridad de acceso, grupo de control, **seudonimización sin fugas**) siguen sin fusionar. #9 toca `asistente.py`, `config.py`, `db.py`, `acceso.py` y la app | Conviene fusionarlos antes del paso 2 para no construir sobre un seudonimizador que va a cambiar (pregunta P1) |

---

## 2. Dónde choca el encargo con el repositorio (se sigue la convención del repositorio)

1. **BigQuery → PostgreSQL por cliente.** El encargo dice "la base que ya use Ontara (BigQuery si no hay otra)". Ya hay
   otra: Cloud SQL PostgreSQL, una por cliente. Recupera escribe ahí. Los volúmenes de una empresa mediana (decenas de
   miles de facturas al año) caben sin problema.
2. **`Empresa` como tabla.** Ontara no es multi-cliente dentro de una base: cada cliente tiene su despliegue. Propongo
   una tabla `empresa` de **una sola fila** con NIT, razón social y tarifas pactadas con C&M LABS, para que los reportes
   y honorarios la referencien. No se agrega `empresa_id` a las tablas.
3. **`Factura` y `Recaudo` de cartera tienen otro grano.** La tabla `facturas` de cartera es una foto por corte de las
   facturas **con saldo** (sin CUFE ni líneas). Recupera necesita la factura electrónica completa, emitida o recibida,
   con líneas e impuestos. Se crea `facturas_fe` (deduplicada por CUFE) y se cruza con la de cartera por NIT + número.
   `recaudos` sí se reutiliza tal cual, con su conector.
4. **`Hallazgo` no es una `Decision`.** Los estados son distintos (`validado`, `presentado`, `reclamado`, `cobrado`,
   `honorario_facturado`…) y el monto se mide en dinero recuperado, no en saldo vencido. Forzarlo en `decisiones`
   rompería la bandeja y las métricas de los paquetes. Propongo tablas propias con el mismo patrón de bitácora
   (`hallazgo_eventos` ≈ `acciones`). Recupera **no** se registra como paquete en `paquetes.REGISTRO`; se activa
   agregando `recupera` a `ONTARA_PAQUETES` y la app muestra sus páginas (pregunta P4).
5. **Parámetros "en configuración".** En Ontara eso significa `reglas/recupera.yaml` + `reglas_version` (versionado,
   editable por el gerente desde la app). Ahí van umbrales, tarifas, modelos, precios por millón de tokens, tasa de
   cambio y tope de costo. Nada de eso queda en el código.
6. **Seudonimización hacia Claude.** El asistente actual nunca envía nombres ni NIT reales. Para extraer términos de un
   contrato, Claude tiene que leer el texto, que trae razones sociales, NIT y a veces nombres de personas. Propongo
   aplicar el mismo seudonimizador al texto del contrato y a las descripciones de línea antes de enviarlos (los montos
   y precios sí salen, porque son lo que hay que entender) (pregunta P6).

---

## 3. Archivos que se crean o tocan

### Nuevos

```
ontara/recupera/
  __init__.py
  tablas.py            # Capa 2: tablas de la ontología de Recupera, sobre db.metadata
  fe_dian.py           # Capa 1: parser XML UBL 2.1 (Invoice, CreditNote, DebitNote, AttachedDocument con CDATA)
  documentos.py        # Capa 1: texto de contratos (PDF con texto, DOCX, TXT; PDF imagen -> visión de Claude)
  archivos.py          # Capa 1: guardar originales en Cloud Storage (local en desarrollo) y registrar procedencia
  conectores.py        # Capa 1: cargas de pagos, remisiones y recaudos (reusa ingesta + calidad + plantilla)
  ontologia.py         # Capa 2: normalizar a entidades, cruzar líneas con ItemContractual, deduplicar por CUFE
  reglas/
    __init__.py        # registro de las 8 reglas: detectar(contexto, parametros) -> list[HallazgoPropuesto]
    precio_compra.py, descuento_volumen.py, pronto_pago.py, pago_duplicado.py,
    casi_duplicada.py, venta_bajo_contrato.py, despacho_sin_facturar.py, cartera_riesgo.py
  claude/
    __init__.py
    cliente.py         # SDK anthropic: conteo de tokens, caché de prompts, Batch API, reintento, tope de costo
    esquemas.py        # esquemas JSON de salida de las 5 etapas y su validación
    etapas.py          # extraer_terminos, clasificar_lineas, decidir_dudosos, explicar_hallazgo, resumen_ejecutivo
    prompts/*.md       # instrucciones fijas de cada etapa (cacheables)
  auditoria.py         # orquesta una corrida: ingesta -> ontología -> reglas -> Claude -> hallazgos
  hallazgos.py         # estados, transiciones, validación del analista, bitácora de quién vio o cambió
  honorarios.py        # cálculo de honorarios desde hallazgos cobrados
  reportes.py          # diagnóstico, informe de recuperación (con cartas modelo), reporte mensual de prevención
  borrado.py           # borrado verificable de los datos del cliente con constancia
  __main__.py          # CLI: python -m ontara.recupera auditar|borrar|honorarios ...
reglas/recupera.yaml   # parámetros de las 8 reglas, tarifas, modelos, precios, tasa de cambio, tope de costo
fixtures/recupera_demo/  # la demo de Agroindustrial La Ceiba (ya agregada, sin cambios)
tests/recupera/        # pruebas por regla, parser XML, conectores, Claude simulado, estados, reportes, punta a punta
docs/recupera/         # este plan, guía de operación, borrado y costos
```

### Se tocan (cambios aditivos)

| Archivo | Cambio | ¿Cambia el comportamiento actual? |
| --- | --- | --- |
| `ontara/db.py` | `crear_motor` importa `ontara.recupera.tablas` para que `create_all` cree las tablas nuevas | No |
| `plantillas/comercial.yaml` | Objetos nuevos `PagoProveedor` y `Remision` con sus sinónimos | No (objetos nuevos) |
| `ontara/paquetes.py` | `REPORTES` gana `pagos_proveedores` y `remisiones` | No |
| `ontara/acceso.py` | Rol nuevo `analista` (pregunta P7) | No para `lider` y `gerente` |
| `ontara/config.py` | `recupera_activo()`, bucket de Cloud Storage (`ONTARA_BUCKET`) | No |
| `app/streamlit_app.py` | Páginas nuevas, visibles solo con `recupera` activo: "Recupera: cargar", "Recupera: hallazgos" (evidencia lado a lado), "Recupera: reportes y honorarios" | No para las páginas actuales |
| `requirements.txt`, `README.md` | Dependencias y sección de Recupera | No |

**Cartera no cambia.** La regla 8 llama a `reglas.resumen_por_cliente` y lee `facturas` y `recaudos` en modo lectura.
No se modifican `reglas/cartera.yaml`, `decisiones.py` ni `reglas.py`.

---

## 4. Las tres capas

### 4.1 Capa de integración (solo lectura)

| Fuente | Cómo entra | Reutiliza |
| --- | --- | --- |
| XML DIAN UBL 2.1 | `fe_dian.py` con `defusedxml` (evita XXE). Si la raíz es `AttachedDocument`, saca el `Invoice`/`CreditNote`/`DebitNote` del `cac:Attachment/cac:ExternalReference/cbc:Description` (CDATA) y lo vuelve a parsear. Lee NIT emisor y receptor (`cac:AccountingSupplierParty` / `cac:AccountingCustomerParty`), número, CUFE (`cbc:UUID`), fechas, líneas, impuestos (`cac:TaxTotal`), total (`cac:LegalMonetaryTotal`), notas (`cbc:Note`, de donde se extrae la remisión con una expresión configurable) y la referencia de notas crédito/débito (`cac:BillingReference`). Emitida o recibida se decide comparando el NIT del emisor con el de `empresa` | `ingesta.a_nit`, `a_pesos` |
| Contratos | `documentos.py`: `pypdf` para PDF con texto, `python-docx` para DOCX, TXT directo. Si una página de PDF no trae texto, se marca como imagen y solo esa página va a Claude como imagen | — |
| Pagos a proveedores | Carga CSV/Excel con el objeto `PagoProveedor` (factura, NIT, fecha de pago, valor, referencia) | `ingesta`, `calidad`, `sugerir_mapeo`, `cargas.mapeo` |
| Remisiones | Objeto `Remision` (remisión, fecha, NIT cliente, cantidad; producto opcional, si no viene sale del contrato de venta) | Ídem |
| Recaudos | El objeto `Recaudo` y la tabla `recaudos` existentes | Conector de recaudos de aprendizaje |

Reglas de la capa:
- **Nunca sale un XML a Claude.** A Claude solo le llegan descripciones de línea (para clasificar) y texto de contratos.
- Deduplicación por CUFE con restricción única en `facturas_fe.cufe`; las facturas sin CUFE (anteriores a la FE o
  de exportes del ERP) se deduplican por NIT + número normalizado.
- Originales en Cloud Storage bajo `gs://<bucket del cliente>/originales/<sha256>`; en local, una carpeta. La tabla
  `archivos` guarda nombre, hash, tipo y ruta.
- **Procedencia**: cada fila normalizada guarda `archivo_id` y su ubicación (`fila` para CSV/Excel, `xpath`/línea para
  XML, `pagina` para PDF). La evidencia de un hallazgo apunta a esas ubicaciones.

### 4.2 Capa de ontología

| Entidad del encargo | Tabla | Nueva o reutilizada |
| --- | --- | --- |
| `Empresa` | `empresa` (una fila) | Nueva (ver §2.2) |
| `Tercero` | `terceros` (nit, nombre, es_cliente, es_proveedor) | Nueva; se alimenta también desde `clientes` sin cambiarla (pregunta P5) |
| `Contrato` | `contratos` (tercero, lado compra/venta, vigencia, archivo) | Nueva |
| `TerminoContractual` | `terminos_contractuales` (tipo, valor JSON, cláusula textual, página, confianza, origen claude/manual) | Nueva |
| `ItemContractual` | `items_contractuales` (id, descripción, unidad, precio, incluye_iva, vigencia) | Nueva |
| `Factura` emitida o recibida | `facturas_fe` (cufe, tipo, dirección, nit emisor/receptor, número, fechas, subtotal, impuestos, total, nota, remisión) | Nueva; se cruza con `facturas` de cartera por NIT + número |
| `LineaFactura` | `lineas_fe` (factura, n.º línea, descripción, cantidad, unidad, precio, item_contractual_id, confianza) | Nueva |
| `NotaCredito` | `facturas_fe` con tipo `nota_credito`/`nota_debito` y referencia a la factura | Nueva (misma tabla) |
| `Pago` | `pagos_proveedor` | Nueva |
| `Remision` | `remisiones` | Nueva |
| `Recaudo` | `recaudos` | **Reutilizada** |
| `Hallazgo` | `hallazgos` (tipo 1-8, lado, tercero, monto, categoría recuperable/en_riesgo, estado, regla_version_id, auditoria_id, propuesto_por regla/claude) | Nueva |
| `Evidencia` | `evidencias` (hallazgo, documento y ubicación, cláusula, cálculo en JSON) | Nueva |
| `Reclamo`, `Recuperacion` | `reclamos` (carta, fecha, canal, respuesta), `recuperaciones` (tipo dinero/nota_credito/descuento, valor, fecha, soporte) | Nuevas |
| Bitácora de hallazgos | `hallazgo_eventos` (quién vio o cambió, cuándo, de qué estado a cuál, motivo) | Nueva, mismo patrón que `acciones` |
| `Auditoria` | `auditorias` (período, modo histórico/mensual, estado, tope de costo, totales) | Nueva |
| `UsoClaude` | `uso_claude` (auditoría, etapa, modelo, lote o batch id, tokens de entrada, de salida, de caché leída y escrita, costo USD y COP) | Nueva. `consultas_ia` sigue siendo solo del asistente |

### 4.3 Estados de un hallazgo

```
detectado → validado → presentado → reclamado → aceptado → cobrado → honorario_facturado
     └──────────┴───────────┴───────────┴───────────┴──→ descartado (con motivo)
```

- Solo un analista (o el gerente) pasa de `detectado` a `validado`, y solo después de abrir la evidencia lado a lado
  (factura, cláusula, cálculo); la app registra el evento "vio la evidencia" antes de habilitar el botón.
- `presentado` exige `validado`. `cobrado` exige al menos una `Recuperacion` registrada.
- La cartera en riesgo (tipo 8) usa el mismo ciclo, pero vive en su propia categoría y nunca se suma al recuperable.

### 4.4 Capa de aplicación: el detector

Cada regla es una función pura sobre un contexto (facturas, líneas, contratos, pagos, remisiones, recaudos ya
normalizados) y los parámetros de `reglas/recupera.yaml`, y devuelve hallazgos con monto, evidencia y cláusula.
Se prueban sin base de datos y sin Claude.

| # | Regla | Datos que usa | Parámetros |
| --- | --- | --- | --- |
| 1 | Precio distinto al pactado | `lineas_fe` recibidas con `item_contractual_id`, `items_contractuales` vigentes | tolerancia en pesos o %, IVA |
| 2 | Descuento por volumen no aplicado | facturas del período por proveedor, términos de volumen, notas crédito | plazo para la nota crédito |
| 3 | Pronto pago no tomado | `pagos_proveedor` vs. fecha de factura y término de pronto pago | — |
| 4 | Pago duplicado | `pagos_proveedor` agrupados por CUFE o número normalizado | normalización del número |
| 5 | Casi duplicada | mismo proveedor y total, descripción equivalente, ≤ 15 días, distinto número; **excluye ítems recurrentes con contrato**. Candidatos a Claude Opus | días, ítems recurrentes |
| 6 | Venta bajo contrato | `lineas_fe` emitidas vs. contrato de venta del cliente | tolerancia |
| 7 | Despacho sin facturar | `remisiones` sin factura que las referencie en la nota, pasado el plazo | plazo de facturación |
| 8 | Cartera vencida sin gestión | `facturas` de cartera + `recaudos`, vía `reglas.resumen_por_cliente` | días después del vencimiento (60) |

---

## 5. Cómo se usa Claude

- Mismo SDK (`anthropic`) y misma clave (`ANTHROPIC_API_KEY` desde Secret Manager, ya documentado en el despliegue).
- Modelos por etapa en `reglas/recupera.yaml`: extraer términos `claude-sonnet-5-5`, clasificar líneas
  `claude-haiku-5-5` (lotes de 25 facturas), decidir dudosos `claude-opus-5-5`, explicar hallazgos `claude-sonnet-5-5`,
  resumen ejecutivo `claude-opus-5-5`.
- **Salidas estructuradas** con esquema JSON (salidas estructuradas de la API) y validación propia con `jsonschema`;
  si no valida, un reintento; si vuelve a fallar, el ítem queda marcado "revisión humana".
- **Caché de prompts** (`cache_control`) sobre las instrucciones fijas y el catálogo contractual de cada proveedor.
- **Batch API** (Message Batches) para auditorías históricas; tiempo real para la prevención mensual.
- **Conteo de tokens** (`messages.count_tokens`) antes de cada lote para estimar el costo y respetar el **tope por
  auditoría**: si el siguiente lote lo pasa, la auditoría queda `pausada` y se avisa en la app.
- Cada llamada guarda en `uso_claude` los tokens reales que devuelve la API (`usage`, incluidos los de caché) y el
  costo con los precios y la tasa de cambio de la configuración.
- Claude **propone**; el código calcula el monto y el analista valida. Claude nunca crea un hallazgo en estado distinto
  de `detectado`, y nunca calcula un monto: el monto sale de la regla.
- En las pruebas, Claude se simula con respuestas grabadas; las pruebas no gastan tokens ni necesitan clave.

---

## 6. Reportes y honorarios

1. **Diagnóstico** (antes de firmar): totales por tipo de fuga, recuperable y en riesgo por separado. Se genera desde
   una consulta que **solo agrega** (no lee números, NIT ni nombres) y una prueba verifica que el archivo no contenga
   ningún número de factura, NIT o nombre de tercero de la base.
2. **Informe de recuperación**: hallazgos validados agrupados por contraparte, con factura, cláusula, cálculo y
   soporte; carta modelo de reclamo por proveedor (borrador de Claude, editable); facturas por emitir (tipo 7); tabla
   de seguimiento.
3. **Reporte mensual de prevención**: alertas antes de pagar o facturar, dinero evitado y acumulado del año.

Formato propuesto: Excel (ya está `openpyxl`) para tablas y seguimiento, y DOCX para las cartas (pregunta P9).

Honorarios: desde los hallazgos en `cobrado`, con las tarifas de `empresa`/`reglas/recupera.yaml` (25 % recuperable,
10 % cartera, 15 % impuestos, 20 % sobre el excedente de COP 300 millones; ver P8). Al facturar, los hallazgos pasan a
`honorario_facturado`.

---

## 7. Seguridad y cumplimiento

- Solo lectura sobre los sistemas del cliente: Recupera solo recibe archivos exportados.
- Aislamiento: base y bucket por cliente; Cloud SQL y Cloud Storage cifran en reposo; TLS en tránsito.
- Logs: un filtro de `logging` que no deja pasar NIT, nombres ni montos; los mensajes usan ids internos.
- Bitácora `hallazgo_eventos` de quién vio o cambió cada hallazgo (además de `accesos`).
- Borrado verificable: `python -m ontara.recupera borrar --confirmar <NIT de la empresa>` borra las tablas de
  Recupera, los objetos del bucket y deja una constancia (conteos antes y después, hashes de los archivos borrados,
  fecha y usuario). Si se termina todo el contrato de Ontara, se borra la base completa con el proceso documentado en
  `docs/recupera/BORRADO.md`.

---

## 8. Dependencias nuevas

| Paquete | Para qué |
| --- | --- |
| `defusedxml` | Parsear XML de la DIAN sin riesgo de XXE ni "billion laughs" |
| `pypdf` | Texto de contratos en PDF |
| `python-docx` | Leer contratos DOCX y escribir las cartas de reclamo |
| `jsonschema` | Validar las salidas de Claude contra su esquema |
| `google-cloud-storage` | Guardar los originales en Cloud Storage (en local se usa una carpeta) |
| `pypdfium2` (opcional) | Convertir a imagen una página de PDF escaneado para la visión de Claude |

No se agregan BigQuery, Alembic ni un ORM.

---

## 9. Riesgos

| # | Riesgo | Mitigación |
| --- | --- | --- |
| R1 | La demo no trae `AttachedDocument`, notas crédito, PDF ni DOCX, así que pasar 28/28 no prueba esos caminos | Pruebas propias con XML real (P3) y con contratos en PDF/DOCX hechos a partir de los TXT de la demo, avisando antes de agregarlos |
| R2 | Falsos positivos en casi duplicadas (en la demo, 218 sin excluir recurrentes) | Exclusión por ítem recurrente con contrato, decisión de Opus y prueba específica de fletes |
| R3 | La extracción de términos se equivoca y genera hallazgos falsos | Cada término guarda cláusula y confianza; los de baja confianza van a "dudas" y no generan hallazgos hasta revisarlos |
| R4 | Enviar texto de contratos a la API con datos personales (Ley 1581) | Seudonimizar antes de enviar, cuenta comercial sin entrenamiento, revisión con abogado ya pendiente en el README |
| R5 | Costos de Claude por encima de lo previsto | Conteo previo, tope por auditoría, caché y Batch |
| R6 | Muchas tablas nuevas sin Alembic | Son tablas nuevas, `create_all` las crea; si se piden cambios de columnas obligatorias más adelante, migrar a Alembic |
| R7 | Conflictos con los PR #8 y #9 abiertos (tocan la app, `config.py`, `asistente.py`, `acceso.py`) | Fusionarlos antes del paso 2 o rebasar Recupera sobre ellos |
| R8 | XML reales con variaciones (prefijos de espacio de nombres, extensiones DIAN, contenedores con varios adjuntos) | Pruebas con XML reales anonimizados (P3) |
| R9 | Precios de tokens y modelos cambian | Van en configuración; verificar contra la página de precios de Anthropic antes del primer cliente |

---

## 10. Preguntas

### Resueltas con la demo

- **P2. La demo:** recibida y agregada a `fixtures/recupera_demo/`.
- **P10. Remisiones:** el cliente exporta un reporte de remisiones (remisión, fecha, NIT, cantidad); la regla 7 lo usa.
  El reporte de pedidos de Despacho queda como alternativa futura.
- **Detalles de cálculo** (IVA en precio y en descuento por volumen, fecha de corte, cómo se excluyen los recurrentes,
  monto de cada tipo): fijados en la sección 0.

### Abiertas, con la opción que tomo si no me dices otra cosa

La demo no trae estas respuestas porque son decisiones de negocio o de infraestructura. Para no frenar, si apruebas el
plan sin comentarlas, sigo con la recomendación de cada una.

| # | Pregunta | Si no dices otra cosa |
| --- | --- | --- |
| P1 | ¿Fusiono primero los PR #8 (demo web) y #9 (seguridad y seudonimización)? | Construyo sobre `main` y rebaso cuando se fusionen; Recupera usa el seudonimizador por una sola función para que el cambio del #9 no lo rompa |
| P3 | XML DIAN real dentro de `AttachedDocument` (factura, nota crédito, varias líneas con IVA; con NIT y nombres cambiados) | **Este sí lo necesito de ti** para la prueba del parser. Mientras llega, pruebo con un `AttachedDocument` armado a mano según el anexo técnico de la DIAN y lo marco como provisional |
| P4 | ¿Hallazgos en páginas propias o en la bandeja de decisiones? | Páginas propias |
| P5 | Terceros: ¿tabla nueva o columna en `clientes`? | Tabla nueva `terceros`, sin tocar `clientes` |
| P6 | ¿Seudonimizar el texto de contratos y descripciones antes de enviarlos a Claude? | Sí: nombres y NIT se reemplazan por alias; precios, cantidades y cláusulas salen tal cual |
| P7 | ¿Quién valida? ¿El cliente ve el informe en la app? | Rol nuevo `analista` (C&M LABS) valida; el `gerente` del cliente ve todo pero no valida; el informe se entrega como archivo |
| P8 | Tarifas: (a) ¿lo recuperado por encima de COP 300 millones paga 20 % en vez de 25 %? (b) ¿umbral por contrato o por año? (c) ¿la tarifa de impuestos es para hallazgos manuales del contador? (d) ¿el descuento en un pago posterior lo registra el analista? | (a) Sí, y el umbral cuenta solo el recuperable; (b) por contrato; (c) sí, agrego "registrar hallazgo manual"; (d) sí, a mano. Todo queda en configuración |
| P9 | Formato de reportes | Excel para tablas y seguimiento, DOCX para cartas |
| P11 | Cloud Storage | Variable `ONTARA_BUCKET` por cliente; en local, una carpeta. Lo documento en el despliegue |
| P12 | Prevención mensual "antes de pagar" | Con las facturas recibidas aún sin pagar; si el cliente puede enviar el archivo de pagos programados, se agrega después |
| P14 | **Nueva.** La muestra de 500 facturas DIAN siembra "IVA mal liquidado" (IVA distinto al 19 % de la base). ¿Lo agrego como regla 9, con categoría impuestos? | Sí, como regla 9 solo de código (sin Claude), en el paso 5 o 7 |
| P13 | **Nueva.** La demo estima tokens; el encargo pide tokens reales en la corrida de punta a punta. ¿Hay una clave de la cuenta comercial de C&M LABS para correrla? | Las pruebas usan respuestas grabadas y no gastan tokens. La corrida con tokens reales se hace cuando haya clave en Secret Manager (o en `ANTHROPIC_API_KEY` local) |

---

## 11. Orden de trabajo propuesto (después de tu aprobación)

1. ~~Plan y preguntas~~ (este documento).
2. ~~Ontología~~ (hecho 4 dic 2026): `ontara/recupera/tablas.py` (17 tablas), `ontologia.py` (empresa, terceros, auditorías), `hallazgos.py` (estados, permisos por rol, bitácora), 17 pruebas en `tests/test_recupera_ontologia.py`. El rol `analista` en el login entra en el paso 6, con la interfaz.
3. ~~Conectores~~ (hecho 4 dic 2026): `fe_dian.py` (Invoice, CreditNote, DebitNote y AttachedDocument, con
   `defusedxml`), `archivos.py` (Cloud Storage o carpeta local, por SHA-256), `documentos.py` (TXT, DOCX, PDF y
   páginas escaneadas marcadas para visión), `conectores.py` (XML, pagos, remisiones, recaudos, términos de
   contratos) y `demo.py`; 16 pruebas en `tests/test_recupera_conectores.py`. Cambios frente al plan:
   - **Deduplicación por CUFE + número**, no solo por CUFE. En la demo, MAN1031 y MAN1032 son copias de MAN-1003 y
     MAN-1027 con el mismo CUFE; deduplicar solo por CUFE las habría descartado y se perdían 2 de las 28 fugas. Un
     CUFE repetido con otro número se guarda y se marca `cufe_repetido` (es en sí una señal de fuga).
   - Pagos y remisiones **todavía no** aparecen en "Cargar datos" de la app (`paquetes.REPORTES`): la carga de la
     app solo conoce los reportes de paquetes; entran en el paso 6 con las páginas de Recupera.
   - El `AttachedDocument` de las pruebas está armado a mano (`tests/datos_recupera/`) y queda provisional hasta
     recibir uno real.
4. ~~Las 8 reglas~~ (hecho 4 dic 2026): `reglas/recupera.yaml` (parámetros versionados), `contexto.py`,
   `clasificacion.py` (líneas contra el catálogo sin Claude: contrato de un ítem o coincidencia de palabras),
   `reglas/` (una función pura por regla) y `auditoria.py` (orquesta y registra). Resultado con la demo:
   **28 de 28, COP 200.809.772, cero falsos positivos**, 96.859.772 recuperable y 103.950.000 en riesgo. 17 pruebas
   en `tests/test_recupera_reglas.py`. Decisiones tomadas:
   - Pago duplicado: los pagos se toman todos los cargados, aunque sean posteriores al corte (SEG-1015 se pagó por
     segunda vez el 16 de julio, un día después del corte). El monto es lo pagado de más, así los abonos no cuentan.
   - Despacho sin facturar: días hábiles de lunes a viernes sin festivos de Colombia (Ley 51 de 1983, con Pascua),
     en `festivos.py` (aprobado el 4 dic 2026).
   - Cartera en riesgo: si hay reporte de cartera de Ontara se usa ese; si no, emitidas menos recaudos. No marca a
     clientes con un cobro ya ejecutado en el módulo Cartera.
   - Casi duplicados: salen como "dudosos" y pasan por un decisor (Claude Opus en el paso 5). Con la muestra de 500
     facturas DIAN, sin decisor marca los 5 sembrados más 37 candidatos de mantenimiento y vigilancia (servicios
     recurrentes sin contrato y con el mismo valor). Ese ruido es justo lo que debe filtrar Opus.
   - La muestra DIAN trae 5 casos de "IVA mal liquidado" (P14). **Regla 9 aprobada y hecha** (4 dic 2026), solo con
     código: IVA cobrado (TaxSubtotal del encabezado, esquema 01) menos base gravable por tarifa; solo el exceso,
     categoría `impuestos`. Encuentra los 5 sembrados con el monto exacto y no cambia los 28 de la demo. El lector
     guarda ahora el detalle de impuestos (`facturas_fe.impuestos_detalle`).
5. ~~Claude~~ (hecho 4 dic 2026, con respuestas grabadas; falta una corrida real con clave): `claude/config.py` lee
   `reglas/recupera_claude.yaml` (modelos, precios, tasa de cambio y tope; nada de eso en el código),
   `claude/cliente.py`, `claude/esquemas.py`, `claude/seudonimos.py`, `claude/etapas.py`, `claude/prompts/` y
   `auditoria.auditar`. 11 pruebas en `tests/test_recupera_claude.py`. Cómo quedó:
   - Cada solicitud cuenta tokens con `count_tokens`, estima el costo y revisa el tope de la auditoría; si se pasaría,
     la auditoría queda `pausada` y se avisa. Correrla de nuevo con un tope mayor sigue sin duplicar ni volver a pagar
     lo hecho.
   - Salida estructurada con JSON Schema y validación propia de cada etapa; si falla, un reintento diciendo qué falló
     y luego revisión humana. Instrucciones fijas en `system` con caché. Opus y Sonnet con respaldo del servidor si
     se niegan; Haiku no lo tiene.
   - Auditoría histórica: clasificación y explicaciones por la Batch API (mitad de precio). Mensual: en línea.
   - Seudónimos: NIT (con o sin puntos y DV), razones sociales (S.A.S., S.A., LTDA.) y cédulas anunciadas se cambian
     por alias antes de enviar; los precios no. Límites: el nombre de una persona fuera del directorio y las páginas
     escaneadas (van como imagen, una página a la vez) no se pueden seudonimizar.
   - Casos para Opus: los dudosos de las reglas (los quita si no son fuga, con la razón en `descartados_por_claude`)
     y los de monto alto (`monto_revision_opus_cop`, 20 millones por defecto), que nunca quita: su opinión queda
     como evidencia.
   - Explicación por hallazgo con Sonnet en JSON (recuperable, explicación, soporte, acción; máximo 120 palabras) y
     resumen ejecutivo con Opus, con recuperable, en riesgo e impuestos en párrafos separados.
   - Precios usados (USD por millón, entrada/salida): Haiku 5.5 0,10/0,50, Sonnet 5.5 2/10, Opus 5.5 4/20; caché
     1,25x al escribir; tasa 3.500 COP por USD. Hay que confirmarlos antes de cada despliegue.
6. Validación del analista en la app y estados del hallazgo.
7. Reportes y honorarios.
8. Punta a punta con la demo (`python -m ontara.recupera auditar --demo fixtures/recupera_demo`, que imprime hallazgos,
   tokens y costo) y documentación en `docs/recupera/`.

Al terminar cada paso corro las pruebas, resumo qué cambió y qué falta, y espero tu visto bueno.
