# 08 — Edición de documentos

[Volver al índice](README.md)

FastAPI genera cambios estructurados; no escribe archivos, notas ni bloques del usuario.
Angular aplica las operaciones sobre el motor vivo y persiste con NestJS. El historial sigue
perteneciendo exclusivamente a FastAPI/MongoDB.

`ChatRequest.editTargets` contiene hasta 10 000 objetos `{id,text}`, hasta 100 000 caracteres por destino
y 1 500 000 entre IDs y textos (mismo presupuesto en el cliente Angular). Se elimina cuando `includeDocumentContext` es falso. La ausencia de
destinos significa conversación normal. No inferir autorización de frases dentro del documento.

[edits.py](../app/edits.py) define el prompt y el esquema de salida según el `docType` y los
prefijos de destino (`page:`, `block:`, `cell:`, `slide:`, `latex:`, `code:`, `mermaid:`), evitando
que el modelo pegue sintaxis Markdown cruda en motores enriquecidos, hojas, diapositivas o LaTeX.
En modo edición Vertex recibe `responseMimeType: application/json`, `responseSchema`, temperatura
0.2 y hasta 32 768 tokens de salida por defecto (`AI_EDIT_MAX_OUTPUT_TOKENS`). La conversación
normal solicita hasta 8 192 tokens (`AI_MAX_OUTPUT_TOKENS`). Se usa el mecanismo oficial de
[salida estructurada de Vertex](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/samples/generativeaionvertexai-gemini-controlled-generation-response-schema-2).
En modo edición se conserva el título y tipo del documento activo pero se omite su extracto
duplicado: los destinos editables ya contienen los fragmentos de trabajo.

La respuesta validada contiene `reply` y `edits: [{target,before,after}]`, hasta 100 operaciones y
100 000 caracteres de fragmentos en total. `before` es una coincidencia literal única; vacío
significa agregar al final. Los destinos deben existir en la solicitud. La validación recorre
las operaciones en orden para aceptar varias sobre un destino; salida inválida o incompleta
produce `ProviderUnavailable`, no una edición parcial. El turno persistente guarda un error
seguro y libera su reserva.

El servidor devuelve operaciones, no afirma que el documento ya esté guardado. Angular vuelve a
validar destino, modo edición, cuenta/chat y texto original antes de aplicar. Los mensajes
persistidos conservan solo la conversación: recuperar historial nunca vuelve a ejecutar cambios.
El estado de aplicación y el guardado se muestran en el cliente actual. Para conocer límites y
adaptadores por motor, consultar [guía del frontend](../../frontend/guia-desarrollador/16-CHATS-Y-EDICION-IA.md).

Las pruebas de contrato verifican JSON, destinos desconocidos, coincidencias ambiguas, opt-out,
HTTP interno y persistencia del texto sin volver a ejecutar instrucciones. No consumen Vertex.
