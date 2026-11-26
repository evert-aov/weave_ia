# 01 — API interna y contratos

[Volver al índice](README.md)

## Frontera de confianza

Todas las rutas bajo `/internal/` requieren `x-ai-service-token`. La comparación se hace en
tiempo constante y usa `AI_SERVICE_TOKEN`. Solo NestJS conoce ese valor; Angular continúa
llamando a `POST /api/ai/chat` con el JWT del usuario. No habilitar CORS para ofrecer esta API
interna directamente al navegador.

| Método y ruta | Resultado |
| --- | --- |
| `GET /health` | Disponibilidad del proceso ASGI, sin autenticación. |
| `POST /internal/chat` | Generación autenticada para el backend principal. |
| `GET /internal/history` | Página de mensajes del usuario autenticado por NestJS. |
| `DELETE /internal/history` | Borrado del historial de ese usuario. |

## Entrada

El contrato ejecutable vive en [models.py](../app/models.py). `ChatRequest` mantiene
compatibilidad con el DTO ya usado por Angular:

```json
{
  "message": "Resume las decisiones",
  "history": [{ "role": "user", "content": "Estamos preparando el informe" }],
  "documentContext": { "title": "Informe", "docType": "block", "content": "..." },
  "includeDocumentContext": true
}
```

El chat persistente usa `persistHistory: true` y requiere `x-weave-user-id`, establecido por
NestJS a partir del JWT. En ese modo `history` se ignora y se recupera de MongoDB. Las rutas de
historial exigen la misma identidad y el token interno. `persistHistory: false` mantiene la
generación sin estado para clientes internos. Word usa ahora el asistente principal. Ver [historial persistente](07-HISTORIAL-PERSISTENTE.md).

El mensaje admite hasta 250 000 caracteres. El historial admite hasta 50 entradas en el contrato;
cada intervención anterior se recorta a 12 000 antes de validarla. El caso de uso conserva la
ventana configurada por `AI_MAX_HISTORY_MESSAGES` y un máximo total de `AI_MAX_HISTORY_CHARS`
(60 000 por defecto), priorizando las intervenciones más recientes. Una respuesta extensa previa
no impide el siguiente turno; ese recorte no modifica el texto visible de la conversación.

El contexto recibido se recorta a 1 500 000 caracteres antes de la validación; el prompt aplica
después `AI_MAX_DOCUMENT_CHARS` (1 500 000 por defecto). Angular limita el extracto antes de enviarlo
y NestJS también limita el JSON interno. Estos recortes en FastAPI sirven como segunda defensa:
no solucionan por sí solos un `PayloadTooLargeError` ocurrido antes en NestJS. Si
`includeDocumentContext` es falso, FastAPI descarta el contexto aunque el cliente lo haya enviado.

Los modelos rechazan campos inesperados. Esa decisión obliga a actualizar las tres capas
(Angular, NestJS y FastAPI) de forma explícita en lugar de degradar silenciosamente.
El puente NestJS convierte un historial ausente o nulo en `[]` y la opción de contexto
ausente o nula en `true`, pues `@IsOptional()` admite ambos en la API pública.
Cuando la opción es `false`, omite el documento al enviar la petición interna.

`conversationId` selecciona el chat (UUID o `default` para compatibilidad). GET/POST
`/internal/conversations` y PATCH/DELETE `/internal/conversations/{id}` administran chats propios.
Historial acepta `conversationId` como query. `model` es opcional y permite seleccionar el modelo de Vertex
por petición (`gemini-3.8-flash`, `gemini-2.5-flash`, `gemini-nano-banana-2.1` / `nano-banana` / `image`, `gemini-3.1-flash-image`, `gemini-2.5-flash-image`, `gemini-4-argon` / `argon`, `gemini-4-hydrogen` / `hydrogen`, `gemini-4-carbon` / `carbon`); si se omite, usa `GEMINI_MODEL`. Si el turno no incluye `editTargets` y el mensaje pide generar una imagen, `ChatService` enruta automáticamente esa petición a `gemini-nano-banana-2.1` y devuelve las imágenes en `images` (`[{ mimeType, data }]`), persistidas también en `StoredChatMessage`.
`editTargets` habilita operaciones estructuradas; ver [protocolo de edición](08-EDICION-DE-DOCUMENTOS.md).

## Salida y errores

La respuesta tiene la misma forma pública que consume hoy Angular:

```json
{
  "reply": "…",
  "model": "gemini-3.8-flash",
  "provider": "vertex",
  "timestamp": "2026-10-23T00:00:00+00:00"
}
```

Los turnos persistidos incluyen además `userMessage` y `assistantMessage`, con ID, rol, texto
completo, fecha UTC y marca de error. Esos campos se omiten en una generación sin estado.

La API devuelve `401` con un token inválido, `422` para DTOs inválidos y `503` cuando el
proveedor o el almacenamiento no están disponibles. Un turno concurrente o invalidado por
borrado devuelve `409`. En una validación fallida, `detail` contiene únicamente `loc`
y `type`, por ejemplo `body.history.0.role (literal_error)`. FastAPI y NestJS registran ese
diagnóstico sin el valor rechazado ni el cuerpo original. NestJS traduce el `422` interno
a `400` público con el campo inválido; los fallos operativos del puente siguen siendo `502`.
No incluir detalles de Google, URLs firmadas, prompts completos ni secretos en esos errores.


Límites de entrada del chat: mensaje 250 000 caracteres, contexto del documento activo y
presupuesto de edición 1 500 000, hasta 10 adjuntos con 800 000 caracteres por adjunto textual,
2 400 000 caracteres de texto y 32 MiB de contenido codificado acumulado.
Los binarios mantienen su límite individual de 4 MiB (PDF, imágenes `png`/`jpeg`/`webp`/`gif` y
audios `audio/wav`, `audio/mp3`, `audio/mpeg`, `audio/ogg`, `audio/aac`, `audio/flac`,
`audio/webm`, `audio/mp4` en Base64 enviados a Vertex mediante `inlineData`). NestJS acepta
cuerpos de IA de hasta 64 MiB; nginx admite 100 MiB y espera hasta 360 segundos. Los límites HTTP
están alineados en Angular, NestJS y FastAPI; la ventana real sigue dependiendo del
proveedor/modelo. AI_MAX_DOCUMENT_CHARS permite reducir el contexto efectivo por configuración.
