# 07 — Historial persistente

[Volver al índice](README.md)

## Responsabilidad e identidad

FastAPI es propietario del almacenamiento de mensajes. Angular mantiene la vista y NestJS
actúa como gateway autenticado. Cada usuario puede crear varias conversaciones independientes,
compartidas entre documentos de su cuenta. Cambiar de documento no cambia el chat seleccionado.

NestJS toma la identidad del JWT y envía `x-weave-user-id`. FastAPI exige además el token
interno `x-ai-service-token`. El navegador no puede elegir otro propietario por JSON o query.
Python no valida JWT ni expone CORS público.

| Ruta pública en NestJS | Ruta interna en FastAPI | Operación |
| --- | --- | --- |
| `POST /api/ai/chat` | `POST /internal/chat` | Generar y guardar un turno cuando `persistHistory` es `true`. |
| `GET /api/ai/history?conversationId=…&before=…` | `GET /internal/history?conversationId=…&before=…` | Leer mensajes del chat autorizado. |
| `DELETE /api/ai/history?conversationId=…` | `DELETE /internal/history?conversationId=…` | Vaciar solo ese chat. |
| `GET/POST /api/ai/conversations` | `GET/POST /internal/conversations` | Listar/crear chats. |
| `PATCH/DELETE /api/ai/conversations/:id` | `PATCH/DELETE /internal/conversations/:id` | Renombrar/eliminar un chat propio. |

La API interna admite `limit` entre 1 y 100, con 50 por defecto. El cursor `before` es una
secuencia positiva. La respuesta contiene `messages` en orden cronológico, `hasMore` y
`nextBefore`. Los mensajes contienen `id`, `role`, `content`, `timestamp` UTC y `error`.

## Almacenamiento

[ChatHistoryStore](../app/history.py) usa el cliente asíncrono oficial de PyMongo. FastAPI se
conecta al mismo servidor y base que NestJS: configurar `MONGODB_URI` en `ia/.env` con el mismo
valor efectivo del backend. Por defecto ambos usan `mongodb://127.0.0.1:27017/weave_db`.
Conservar también las credenciales y opciones de autenticación de la URI cuando corresponda.
FastAPI lee exclusivamente su propio entorno; no importa ni lee el `.env` de NestJS al arrancar.

Las colecciones pertenecen a FastAPI:

- `ai_chat_threads`: metadatos `{owner, id, title, updatedAt, deleted}` e índice por propietario/fecha.
- `ai_chat_conversations`: reservas de turno y revisión por ámbito de chat.
- `ai_chat_messages`: mensajes, revisión y secuencia por ámbito de chat.

`conversation_scope` valida propietario e ID antes de resolver el ámbito interno. Para un chat
nuevo es `<usuario>:chat:<uuid>`; para `default` sigue siendo el ID del usuario, conservando
el historial anterior sin copiar mensajes ni alterar su índice único. En las colecciones antiguas,
el campo histórico `user_id` representa ahora ese ámbito, no necesariamente el ID literal del JWT.
Nunca construirlo desde un ID de chat sin consultar primero la pertenencia en `ai_chat_threads`.

`default` se muestra como «Chat principal». El borrado conserva una marca `deleted` para no
recrearlo automáticamente. Los mensajes se eliminan mediante el cambio de revisión existente.
El nombre «Nuevo chat» toma hasta 80 caracteres del primer mensaje; renombrar admite hasta 100.

El cliente `AsyncMongoClient` se crea y cierra en el lifespan de FastAPI. Sus operaciones de
red se esperan con `await`; no hay E/S de archivos ni almacenamiento local del historial.
`MONGODB_TIMEOUT_MS` acota conexión y operaciones. El pool se comparte dentro de la instancia
ASGI; cada réplica crea su propio cliente hacia el mismo MongoDB.

En Docker se usa el MongoDB existente y ya no se monta un volumen de historial en el contenedor
de IA. `localhost` dentro de un contenedor identifica ese contenedor, no el host: usar el nombre
del servicio Mongo en la red compartida o `host.docker.internal`, incluido en `extra_hosts`,
si Mongo corre en el host. Las copias de seguridad corresponden al MongoDB compartido.

## Generación y límites

1. Autorizar el chat y reservar un turno para su ámbito y guardar su pregunta.
2. Recuperar el historial persistido, sin confiar en el historial enviado por el navegador.
3. Aplicar los presupuestos de `ChatService` y llamar al proveedor.
4. Guardar la respuesta completa y devolver `userMessage` y `assistantMessage` con sus IDs
   y fechas definitivos, además de los campos de respuesta existentes.

El presupuesto del prompt no recorta el texto guardado ni el mostrado en el historial.
El extracto del documento sirve para esa generación y no se almacena como un mensaje extra.
Ante un fallo operativo del proveedor se conservan la pregunta y un mensaje de error seguro;
el endpoint devuelve `503`. No se guardan detalles técnicos del proveedor ni credenciales.

Word utiliza el asistente principal, sin redactor separado. `persistHistory: false` sigue disponible
para clientes internos sin estado; el gateway público mantiene `true` por defecto.
La respuesta puede incluir cambios estructurados, descritos en [edición](08-EDICION-DE-DOCUMENTOS.md).

## Borrado y concurrencia

MongoDB reserva el turno con `find_one_and_update`, comparando el usuario y la reserva activa
o vencida. Un segundo turno del mismo chat recibe `409` mientras el primero sigue activo.
Se reservan dos secuencias por turno. La reserva dura al menos 120 segundos para recuperarse
de un proceso interrumpido.

Borrar el historial incrementa su revisión y elimina los mensajes. La respuesta pendiente
solo puede guardarse si coinciden revisión y turno activo: una respuesta anterior al borrado
recibe `409` y no vuelve a poblar la conversación. El borrado físico filtra únicamente revisiones
anteriores: no elimina un turno nuevo que empiece después del cambio. Las escrituras tardías
se limpian si pierden la reserva y nunca se muestran como parte de la revisión vigente.
Chats y usuarios diferentes mantienen reservas y revisiones independientes. Esta coordinación funciona
en MongoDB standalone y replica sets; no requiere transacciones entre colecciones.

Angular cancela sus solicitudes al cambiar de chat o cuenta y después de confirmar el borrado. Los
IDs de FastAPI reemplazan el mensaje optimista sin duplicarlo. La interfaz comienza vacía,
sin saludo automático ni sugerencias; solo se muestran mensajes reales y errores operativos.

## Verificación

```sh
uv run python -m unittest discover -s tests -v
```

La suite sin servicios externos usa `mongomock` mediante un adaptador asíncrono y proveedores
falsos. Verifica recreación de la aplicación, dos usuarios, paginación, respuestas largas,
fallos de Mongo y borrado concurrente entre las escrituras de reserva y respuesta.

`test_mongo_integration.py` ofrece una comprobación adicional con el driver y un servidor real.
Configurar `MONGODB_TEST_URI` con la URI del entorno de pruebas y ejecutar la misma suite.
La prueba usa colecciones temporales `ai_test_<uuid>_*` y las elimina al terminar; no toca las
colecciones normales. Sin esa variable, se omite explícitamente. Un emulador no sustituye
la comprobación de red, credenciales e índices contra el MongoDB del despliegue.

Referencia del driver: [PyMongo Async](https://www.mongodb.com/docs/languages/python/pymongo-driver/current/reference/migration/).
