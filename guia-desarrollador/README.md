# Guía del desarrollador — servicio IA con FastAPI

`ia/` es el servicio propietario de la comunicación con modelos de IA. Recibe solicitudes
internas del backend NestJS, limita el contexto del documento, genera respuestas y conserva
el historial de chat por usuario en el MongoDB compartido. No administra sesiones JWT, notas, espacios ni
archivos de documentos: esas responsabilidades siguen en NestJS.

## Contenido

| Capítulo | Tema |
| --- | --- |
| [00 — Arquitectura y configuración](00-ARQUITECTURA-Y-CONFIGURACION.md) | Límites, entorno y arranque. |
| [01 — API interna y contratos](01-API-INTERNA-Y-CONTRATOS.md) | Token de servicio, ruta y validaciones. |
| [02 — Contexto y prompts](02-CONTEXTO-Y-PROMPTS.md) | Presupuesto, historial y privacidad. |
| [03 — Proveedor de modelos](03-PROVEEDORES-Y-ERRORES.md) | Vertex/Gemini, fallos y extensibilidad. |
| [04 — Integración con Weave](04-INTEGRACION-CON-WEAVE.md) | Puente NestJS y contrato del frontend. |
| [05 — Pruebas y operación](05-PRUEBAS-Y-OPERACION.md) | Verificación y diagnóstico seguro. |
| [06 — Mapa de directorios](06-MAPA-DE-DIRECTORIOS.md) | Responsabilidades y puntos de extensión. |
| [07 — Historial persistente](07-HISTORIAL-PERSISTENTE.md) | MongoDB, identidad, paginación, borrado y concurrencia. |

[08 — Edición de documentos](08-EDICION-DE-DOCUMENTOS.md): protocolo estructurado y responsabilidad de aplicación.

## Inicio rápido

Desde `ia/`:

```sh
cp .env.example .env
uv sync
uv run python -m app --reload
```

Python debe satisfacer [pyproject.toml](../pyproject.toml). `GET /health` confirma que la
aplicación ASGI está disponible, pero no ejecuta una generación real. Antes de integrar,
configurar `AI_SERVICE_TOKEN` igual en `ia/.env` y `backend/.env`.

## Verificación

```sh
uv run python -m unittest discover -s tests -v
```

Las pruebas usan un proveedor falso y no consumen cuota de Google. Cualquier cambio de contrato
requiere verificar también el puente de NestJS y su consumidor Angular.
