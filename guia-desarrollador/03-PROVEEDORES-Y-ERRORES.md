# 03 — Proveedor de modelos y errores

[Volver al índice](README.md)

[VertexProvider](../app/providers/vertex.py) es un adaptador HTTP asíncrono a Vertex AI/Gemini.
Recibe una instrucción y mensajes normalizados, transforma los roles al formato del proveedor y
devuelve `ChatResponse`. Sus credenciales, URL y configuración no se filtran a `ChatService` ni
a la respuesta HTTP.

Soporta autenticación dual transparente:
1. **Con clave de API (`GEMINI_API_KEY`)**: si está presente, envía `x-goog-api-key`.
2. **Sin clave de API (OAuth 2.0 / ADC / gcloud)**: si `GEMINI_API_KEY` está vacía, obtiene
   un token Bearer mediante `gcloud auth print-access-token` (sesión activa local) o
   `google-auth` (Application Default Credentials / Service Account en Docker o Cloud Run),
   renovándolo automáticamente con caché en memoria.

El adaptador atrapa errores de red, estado HTTP y respuestas con forma inesperada y los transforma
en `ProviderUnavailable`. La API lo convierte en `503` con un mensaje seguro. No registrar cuerpos
de petición o cabeceras: pueden incluir contexto privado y la clave en la URL de Vertex.

## Añadir un proveedor

1. Crear `app/providers/<nombre>.py` con `generate(system_instruction, messages)` y `close()`.
2. Mantener la salida `ChatResponse`; no hacer que Angular conozca el formato del proveedor.
3. Añadir configuración explícita y documentarla en `.env.example` y el capítulo 00.
4. Componerlo en `main.py` o en una factoría dedicada, sin fallback silencioso.
5. Cubrir respuestas correctas, timeouts y errores sanitizados con un doble de red.

No colocar llamadas del SDK cloud en controladores FastAPI. El controlador solo conoce el caso de
uso y la autenticación del puente.

## Diagnóstico y recuperación de edición

La generación conversacional solicita hasta `AI_MAX_OUTPUT_TOKENS` (8 192 por defecto) y la
edición hasta `AI_EDIT_MAX_OUTPUT_TOKENS` (131 072 por defecto). Para modelos Gemini 4, la
integración conserva el límite REST de 32 768 tokens por segmento y sigue `continuationToken`,
reenviando el mismo prompt hasta `STOP` o hasta consumir el presupuesto configurado. Concatena
solo partes de texto visibles y omite las partes `thought`. El resto de modelos queda limitado a
32 768 tokens por llamada. Una salida `MAX_TOKENS` o una continuación incompleta se rechaza; en
edición puede activar un único reintento correctivo, nunca se aplica contenido parcial. Si el turno
no contiene `editTargets`, el prompt desactiva explícitamente la capacidad de edición. En modo edición,
la validación rechaza una respuesta que afirme haber cambiado el documento sin incluir operaciones.
Ajusta `AI_REQUEST_TIMEOUT_SECONDS` por segmento junto con `AI_SERVICE_TIMEOUT_MS` en Nest si aumentas
el presupuesto. Una respuesta muy larga puede tardar varios minutos y consumir más cuota.

Gemini 4 admite una ventana conjunta de 1 048 576 tokens para entrada y salida. La documentación
de Google especifica que la API REST no streaming devuelve segmentos de hasta 32 768 tokens y
requiere reenviar el `continuationToken` con el prompt original para continuar.
Ver [límites y decodificación larga de Gemini 4](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/guides/gemini-4-argon#long-decodes).
`ChatService` permite un único reintento correctivo cuando la salida está truncada o no supera
la validación de IDs, fragmentos únicos, esquema o presupuesto. Revalida la segunda salida
completa; no devuelve cambios parciales inválidos ni reintenta errores de autenticación/HTTP.
Los logs distinguen estado HTTP del proveedor, timeout, motivo de parada y tipo de validación,
sin cuerpos, prompts, fragmentos, credenciales ni respuestas del proveedor. Un 503 por sí solo
no demuestra una desconexión: también puede corresponder a una salida de edición rechazada.
