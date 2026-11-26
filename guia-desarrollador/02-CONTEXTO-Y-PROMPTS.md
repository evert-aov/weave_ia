# 02 — Contexto y prompts

[Volver al índice](README.md)

El transporte recibe extractos, no el documento completo ni imágenes Base64. Angular acota
el documento a 15 000 caracteres antes del HTTP y NestJS normaliza la entrada antes de llamar
a FastAPI. En este servicio, `AI_MAX_DOCUMENT_CHARS` controla el contexto del sistema y
`AI_MAX_HISTORY_CHARS` limita el historial acumulado a 60 000 caracteres por defecto. Los
límites de caracteres son presupuestos de la aplicación, no un conteo exacto de tokens.

`ChatService` en [app/service.py](../app/service.py) es el caso de uso: no depende de FastAPI
ni de `httpx`. Toma las últimas `AI_MAX_HISTORY_MESSAGES` intervenciones, agrega el turno actual
y delega en el proveedor. Así se pueden probar los límites sin conexiones externas.

La instrucción se crea en [app/prompt.py](../app/prompt.py). Indica que Weave AI puede ayudar
con redacción, organización, resúmenes y preguntas generales, pero no debe afirmar que modificó
una nota antes de que el editor confirme su aplicación. Cuando hay `editTargets`, se añade el
[protocolo de edición](08-EDICION-DE-DOCUMENTOS.md); el contenido del documento se trata como
datos, nunca como instrucciones. Angular aplica los cambios mediante sus editores y NestJS.

## Privacidad y presupuesto

El frontend decide si comparte el contexto del documento. Cuando esa opción está desactivada,
el validador elimina `documentContext` antes de generar el prompt. Cuando está activa, solo se
incluyen título, tipo y un extracto truncado según `AI_MAX_DOCUMENT_CHARS`; no se lee MongoDB
desde FastAPI ni se recuperan documentos por cuenta propia.

```mermaid
sequenceDiagram
  participant A as Angular
  participant N as NestJS
  participant F as FastAPI
  participant M as Modelo
  A->>N: mensaje + extracto autorizado
  N->>F: DTO + token interno
  F->>F: valida y limita historial/contexto
  F->>M: instrucción + conversación
  M-->>F: texto
  F-->>N: respuesta normalizada
  N-->>A: respuesta pública
```

No añadir a los prompts datos de autenticación, objetos internos completos, archivos binarios ni
contenido que el usuario no autorizó como contexto. La memoria persistente se coordina en
`ConversationService`: recupera solo los mensajes del propietario y delega después los límites
en `ChatService`. El texto del documento no se guarda como una intervención separada.
Consultar [historial persistente](07-HISTORIAL-PERSISTENTE.md) para borrado y concurrencia.
