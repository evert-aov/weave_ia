# 04 — Integración con Weave

[Volver al índice](README.md)

La migración mantiene el contrato que Angular ya consume:

```text
Angular -- JWT --> POST /api/ai/chat (NestJS)
NestJS -- x-ai-service-token --> POST /internal/chat (FastAPI)
FastAPI -- credenciales privadas --> Vertex AI / Gemini
```

NestJS conserva `JwtAuthGuard`, el endpoint público y la responsabilidad de decidir qué usuario
puede usar la función. Su `AiService` solo reenvía DTOs validados y no tiene una clave de Google
ni construye prompts. El gateway envía también `x-weave-user-id` tomado del JWT; las operaciones
de lectura y borrado del historial pasan por el mismo gateway. FastAPI mantiene el prompt,
el proveedor y el historial MongoDB; por ello puede evolucionar o
probarse por separado sin acoplar Python al código Angular.

Configurar los dos procesos:

```env
# ia/.env
AI_SERVICE_TOKEN=secreto-compartido
GEMINI_API_KEY=credencial-solo-de-fastapi
GCP_PROJECT_ID=mi-proyecto

# backend/.env
AI_SERVICE_URL=http://127.0.0.1:5002
AI_SERVICE_TOKEN=secreto-compartido
```

No reutilizar `JWT_SECRET`, no exponer `AI_SERVICE_TOKEN` en `environment.ts`, y no añadir una
llamada directa del navegador a FastAPI. Para un despliegue en contenedores, la URL debe apuntar
al nombre interno del servicio y ambos secretos deben provenir del gestor de secretos del entorno.
