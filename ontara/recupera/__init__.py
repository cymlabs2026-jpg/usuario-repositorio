"""Ontara Recupera: detección y recuperación de fugas.

Revisa facturas electrónicas, contratos, pagos, remisiones y recaudos; detecta dinero que la empresa ya ganó y
está perdiendo; un analista lo valida y se gestiona su recuperación. Plan completo en docs/recupera/PLAN.md.

Capas:
    1. Integración -> (paso 3) fe_dian, documentos, conectores, archivos
    2. Ontología   -> tablas, hallazgos (estados y bitácora)
    3. Aplicación  -> (pasos 4 a 7) reglas, claude, auditoria, reportes, honorarios

Regla de oro, igual que en el resto de Ontara: Claude propone; el código calcula el monto y el analista valida.
"""
