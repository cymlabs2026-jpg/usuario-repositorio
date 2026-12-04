"""Recupera con Claude (paso 5).

Claude lee lo que el código no puede leer (contratos, descripciones libres) y opina sobre los casos dudosos, pero
nunca crea un hallazgo ni fija su monto: eso lo hacen las reglas, y el analista confirma.

- `config`: modelos, precios y tasa de cambio desde reglas/recupera_claude.yaml.
- `seudonimos`: nombres y NIT se cambian por alias antes de enviar nada (Ley 1581).
- `cliente`: conteo de tokens, caché, Batch API, reintento, tope de costo y registro en `uso_claude`.
- `etapas`: leer contratos, clasificar líneas, decidir dudosos, explicar hallazgos y resumen ejecutivo.
"""
