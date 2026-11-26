# 06 — Mapa de directorios y responsabilidades

[Volver al índice](README.md)

| Ruta desde `ia/` | Responsabilidad |
| --- | --- |
| `app/main.py` | Factoría ASGI, lifespan, autenticación de servicio y rutas. |
| `app/config.py` | Variables del entorno exclusivas del servicio IA. |
| `app/models.py` | DTOs Pydantic y límites de la frontera interna. |
| `app/service.py` | Caso de uso de chat, historial acotado y delegación. |
| `app/conversations.py` | Turnos persistentes y contexto recuperado del almacenamiento. |
| `app/history.py` | MongoDB, aislamiento por usuario, paginación y revisión de conversaciones. |
| `app/prompt.py` | Instrucción de Weave y contexto autorizado. |
| `app/providers/vertex.py` | Adaptador de Vertex/Gemini y normalización de fallos. |
| `tests/` | Pruebas sin proveedor ni cuota reales. |
| `.env.example` | Inventario seguro de configuración; no contiene secretos. |
| `guia-desarrollador/` | Decisiones, operación y fronteras del servicio. |

```mermaid
flowchart TD
  API[main.py] --> Contracts[models.py]
  API --> UseCase[service.py]
  API --> Conversations[conversations.py]
  Conversations --> UseCase
  Conversations --> History[history.py: MongoDB]
  UseCase --> Prompt[prompt.py]
  UseCase --> Provider[providers/vertex.py]
  API --> Config[config.py]
  Prompt --> Config
  Provider --> Config
```

Agregar campos de la solicitud en `models.py`, luego actualizar el puente NestJS, el modelo de
Angular, pruebas y documentación en una misma modificación. Agregar comportamiento del modelo en
`service.py`/`prompt.py`; agregar particularidades de un SDK o API solo dentro de `providers/`.
No invertir esas dependencias ni importar componentes TypeScript desde Python.
