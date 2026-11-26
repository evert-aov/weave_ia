# 05 — Pruebas y operación

[Volver al índice](README.md)

Ejecutar desde `ia/`:

```sh
uv run python -m unittest discover -s tests -v
```

| Área | Cobertura esperada |
| --- | --- |
| Configuración | Requiere token interno y no depende de `.env` en los tests. |
| Contratos | Mensajes vacíos, campos desconocidos y opt-out de contexto. |
| API | 401 sin token, contrato de respuesta y composición con proveedor falso. |
| Documentos largos | Se aceptan extractos de más de 30 000 caracteres y se limita lo enviado al modelo. |
| Validaciones | Los registros señalan campo y tipo, sin devolver el valor rechazado. |
| Proveedor | Errores de red/forma de respuesta sin claves ni contenido sensible en logs. |
| Historial MongoDB | Recreación de aplicación, aislamiento por usuario, páginas sin duplicados y borrado; integración real opcional. |
| Concurrencia | Dos turnos simultáneos y borrado durante generación; no reaparecen respuestas eliminadas. |

`GET /health` sirve para un health check de proceso. No afirma que Google esté disponible ni que
las credenciales sean válidas. La primera prueba integrada debe usar una cuenta y un documento de
prueba; no convertir esa prueba en una suite que consume cuota en cada ejecución.

Ante un `503`, comprobar que `ia/.env` tenga proyecto, clave y token, que la red del servicio pueda
alcanzar Vertex y que el modelo sea válido para la región. Ante un `401`, comprobar que
`AI_SERVICE_TOKEN` coincide en ambos procesos. Nunca pegar secretos ni respuestas completas en
incidencias, commits o logs.

Si FastAPI devuelve `422`, consultar `AI request validation failed` o `AI service validation failed`:
el registro identifica el campo, por ejemplo `body.history.0.role (literal_error)`.
No corresponde a una llamada fallida a Vertex: el cuerpo todavía no superó la validación interna.
