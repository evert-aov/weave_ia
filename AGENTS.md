# IA — reglas locales

- Mantener FastAPI como frontera interna; no implementar JWT de usuarios ni CORS público.
- Las credenciales de IA viven en `ia/.env`; NestJS conserva solo URL y token del puente.
- Código e identificadores en inglés; docstrings y documentación para desarrolladores en español.
- La IA devuelve respuestas y cambios estructurados cuando se activa la edición. Angular valida destinos y conflictos y aplica mediante los editores y NestJS; FastAPI no escribe notas ni archivos del usuario directamente.
- El historial se guarda en el mismo MongoDB de Weave, mediante PyMongo y colecciones propias de FastAPI. No usar SQLite ni persistir conversaciones en Angular o NestJS.
- Al cambiar contratos, actualizar backend, pruebas y la guía.
- Verificar con `uv run python -m unittest discover -s tests -v`.
