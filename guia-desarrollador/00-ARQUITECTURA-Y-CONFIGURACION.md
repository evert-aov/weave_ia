# 00 — Arquitectura y configuración

[Volver al índice](README.md)

```mermaid
flowchart LR
  Browser[Navegador Angular] -->|JWT| Nest[NestJS: permisos y API pública]
  Nest -->|HTTP interno + token| FastAPI[FastAPI: Weave AI]
  FastAPI --> Prompt[Contexto y prompt]
  Prompt --> Vertex[Vertex AI / Gemini]
  FastAPI --> History[Gestión del historial IA]
  History --> Mongo[(MongoDB de Weave)]
  Nest --> Mongo
```

La frontera evita que el navegador vea `GEMINI_API_KEY` y que el servicio de IA tome decisiones
de autorización. NestJS autentica al usuario, construye el DTO público y reenvía la petición;
FastAPI autentica solo al proceso llamante con un secreto propio.

`create_app()` en [app/main.py](../app/main.py) es una factoría ASGI. Durante su lifespan crea
el adaptador `VertexProvider` y el cliente asíncrono de MongoDB; ambos se cierran al apagar Uvicorn. Importar módulos no
abre conexiones ni inicia solicitudes cloud.

## Entorno

[Settings](../app/config.py) localiza `ia/.env` mediante una ruta relativa al paquete, por lo
que no depende del directorio desde el que se inicie Uvicorn. El entorno del proceso prevalece
sobre el archivo. Nunca lee `backend/.env`.

| Variable | Propósito |
| --- | --- |
| `AI_SERVICE_TOKEN` | Secreto obligatorio del puente; distinto del JWT. |
| `GEMINI_API_KEY` | Credencial de Google (opcional si se usa autenticación gcloud/ADC). |
| `GCP_PROJECT_ID`, `GCP_LOCATION` | Proyecto y ubicación Vertex (`global` por defecto). |
| `GEMINI_MODEL` | Modelo de generación, por defecto `gemini-3.8-flash`. |
| `AI_REQUEST_TIMEOUT_SECONDS` | Límite HTTP por segmento al proveedor, de 5 a 300 segundos (300 s por defecto). |
| `AI_MAX_HISTORY_MESSAGES` | Ventana máxima de historial entregada al modelo. |
| `AI_MAX_HISTORY_CHARS` | Presupuesto total del historial, 60 000 caracteres por defecto. |
| `AI_MAX_DOCUMENT_CHARS` | Presupuesto de caracteres del extracto activo, 1 500 000 caracteres por defecto. |
| `AI_MAX_OUTPUT_TOKENS` | Presupuesto máximo de salida conversacional, 8 192 por defecto. |
| `AI_EDIT_MAX_OUTPUT_TOKENS` | Presupuesto de salida para edición, 131 072 por defecto. Gemini 4 continúa automáticamente cada 32 768 tokens; los demás modelos se limitan a 32 768 por llamada. |
| `MONGODB_URI` | Misma conexión y base que NestJS; por defecto `mongodb://127.0.0.1:27017/weave_db`. |
| `MONGODB_TIMEOUT_MS` | Timeout de conexión y operaciones Mongo, 5000 ms por defecto. |

## Comandos

```sh
uv sync
uv run python -m app --reload
uv run python -m unittest discover -s tests -v
```

Retirar `--reload` para un proceso estable. Reiniciar Uvicorn luego de cambiar `.env`: la
recarga de Python no garantiza releer todas las variables de entorno.

`compose.yaml` y [Dockerfile](../Dockerfile) empaquetan exclusivamente FastAPI. Construirlos
requiere que el entorno de construcción pueda resolver el lockfile; las credenciales se inyectan
en ejecución mediante `.env`, nunca durante la imagen.
