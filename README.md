# Weave AI Service

Microservicio FastAPI que concentra la integración con el modelo de IA de Weave. NestJS
mantiene autenticación, permisos y la API pública; este servicio guarda las credenciales del
proveedor, construye el contexto y responde por un puente HTTP interno autenticado.
FastAPI gestiona también el historial en las colecciones `ai_chat_conversations` y
`ai_chat_messages` del mismo MongoDB que usa el backend.

## Inicio rápido

```sh
cd ia
cp .env.example .env
# completar AI_SERVICE_TOKEN, credenciales de Google y la misma MONGODB_URI del backend
uv sync
uv run python -m app --reload
```

El punto de entrada usa `127.0.0.1:5002` de forma predeterminada. Admite `--host`,
`--port`, `--reload` y las variables de proceso `UVICORN_HOST`/`UVICORN_PORT`.
Con Uvicorn directo especifica `--port 5002`; `python -m app` es el arranque recomendado.
Para Docker dev del stack completo, consultar [la raíz](../README.md#docker-de-desarrollo-cambios-al-guardar).

`GET /health` confirma que ASGI inició. La ruta de generación es interna:
`POST /internal/chat`, con el encabezado `x-ai-service-token`. No debe exponerse al navegador.

Configurar en `backend/.env` el mismo `AI_SERVICE_TOKEN` y la URL del proceso:

```env
AI_SERVICE_URL=http://127.0.0.1:5002
AI_SERVICE_TOKEN=el-mismo-secreto-de-ia
```

Configurar `MONGODB_URI` en `ia/.env` con la URI efectiva de NestJS, incluyendo base de datos,
credenciales y opciones de autenticación. FastAPI administra el historial directamente;
NestJS conserva el gateway JWT. No se necesita una base de datos local adicional.

## Desarrollo

```sh
uv run python -m unittest discover -s tests -v
```

La guía completa está en [guia-desarrollador/README.md](guia-desarrollador/README.md).
