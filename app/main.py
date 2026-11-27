"""Factoría ASGI y frontera autenticada del servicio de IA."""

import hmac
import logging
import os
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pymongo import AsyncMongoClient
from pymongo.errors import PyMongoError

from app.config import Settings
from app.models import ChatRequest, ChatResponse, HistoryPage, ConversationTitle, ConversationSummary
from app.history import ChatHistoryStore, ConversationBusy, ConversationChanged
from app.conversations import ConversationService
from app.providers.vertex import ProviderUnavailable, VertexProvider
from app.service import ChatService

logger = logging.getLogger(__name__)


def create_app(service: ChatService | None = None, settings: Settings | None = None,
               history_store: ChatHistoryStore | None = None) -> FastAPI:
    """Construye la aplicación sin inicializar un proveedor al importar el módulo."""
    config = settings or Settings()
    token = config.service_token

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        """Compone y cierra el adaptador real, o conserva el doble inyectado en pruebas."""
        provider = None
        mongo = None
        if service is None:
            provider = VertexProvider(config)
            application.state.chat_service = ChatService(provider, config)
        else:
            application.state.chat_service = service
        try:
            if history_store is None:
                mongo = AsyncMongoClient(
                    config.mongodb_uri.get_secret_value(), serverSelectionTimeoutMS=config.mongodb_timeout_ms,
                    connectTimeoutMS=config.mongodb_timeout_ms, socketTimeoutMS=config.mongodb_timeout_ms,
                )
                store = ChatHistoryStore(mongo.get_default_database(default="weave_db"),
                                         max(120, config.ai_request_timeout_seconds + 30))
            else:
                store = history_store
            await store.initialize()
            application.state.history_store = store
            application.state.conversations = ConversationService(application.state.chat_service, store)
            yield
        finally:
            if mongo is not None:
                await mongo.close()
            if provider is not None:
                await provider.close()

    expose_docs = os.environ.get("ENABLE_IA_DOCS", "").strip().lower() in {"1", "true", "yes"}
    application = FastAPI(
        title="Weave AI Service",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs" if expose_docs else None,
        redoc_url="/redoc" if expose_docs else None,
        openapi_url="/openapi.json" if expose_docs else None,
    )

    @application.exception_handler(PyMongoError)
    @application.exception_handler(OSError)
    async def storage_failure(request, error):
        """No devuelve rutas, consultas ni contenidos privados al cliente."""
        logger.error("AI history storage unavailable (%s)", type(error).__name__)
        return JSONResponse(status_code=503, content={"detail": "Chat history is temporarily unavailable"})

    @application.exception_handler(ConversationBusy)
    @application.exception_handler(ConversationChanged)
    async def conversation_conflict(request, error):
        """Un turno simultáneo o un historial borrado requiere refrescar la conversación."""
        return JSONResponse(status_code=409, content={"detail": "Conversation changed or another turn is in progress"})

    @application.exception_handler(RequestValidationError)
    async def invalid_chat_request(request, error: RequestValidationError):
        """Informa campos y tipos inválidos sin devolver el texto del documento ni secretos."""
        details = [{"loc": list(item["loc"]), "type": item["type"]} for item in error.errors()]
        summary = ", ".join(
            f"{'.'.join(map(str, item['loc']))} ({item['type']})" for item in details
        )
        logger.warning("AI request validation failed: %s", summary)
        return JSONResponse(status_code=422, content={"detail": details})

    async def authorize(x_ai_service_token: str = Header(default="")) -> None:
        """Autoriza solamente el backend, nunca peticiones directas del navegador."""
        if not hmac.compare_digest(x_ai_service_token, token):
            raise HTTPException(status_code=401, detail="Invalid service credential")

    async def chat_service() -> ChatService:
        """Obtiene el caso de uso configurado durante el lifespan de ASGI."""
        return application.state.chat_service

    async def current_user(x_weave_user_id: str = Header(default="")) -> str:
        """La identidad viene del JWT validado por NestJS y solo se acepta con el token interno."""
        if not x_weave_user_id.strip() or len(x_weave_user_id) > 200:
            raise HTTPException(status_code=401, detail="Authenticated user identity is required")
        return x_weave_user_id

    @application.get("/internal/history", response_model=HistoryPage, dependencies=[Depends(authorize)])
    async def history(
        user_id: str = Depends(current_user), limit: int = Query(default=50, ge=1, le=100),
        before: int | None = Query(default=None, gt=0),
        conversationId: str = Query(default="default", max_length=100),
    ) -> HistoryPage:
        """Lee exclusivamente los mensajes del usuario indicado por el gateway autenticado."""
        scope = await application.state.history_store.conversation_scope(user_id, conversationId)
        return await application.state.history_store.page(scope, limit, before)

    @application.delete("/internal/history", dependencies=[Depends(authorize)])
    async def clear_history(user_id: str = Depends(current_user), conversationId: str = Query(default="default", max_length=100)) -> dict[str, bool]:
        """Borra el historial e invalida respuestas que todavía estén generándose."""
        scope = await application.state.history_store.conversation_scope(user_id, conversationId)
        await application.state.history_store.clear(scope)
        return {"cleared": True}

    @application.get("/internal/conversations", response_model=list[ConversationSummary], dependencies=[Depends(authorize)])
    async def conversations(user_id: str = Depends(current_user)):
        return await application.state.history_store.list_conversations(user_id)

    @application.post("/internal/conversations", response_model=ConversationSummary, dependencies=[Depends(authorize)])
    async def create_conversation(body: ConversationTitle, user_id: str = Depends(current_user)):
        return await application.state.history_store.create_conversation(user_id, body.title)

    @application.patch("/internal/conversations/{conversation_id}", dependencies=[Depends(authorize)])
    async def rename_conversation(conversation_id: str, body: ConversationTitle, user_id: str = Depends(current_user)):
        await application.state.history_store.rename_conversation(user_id, conversation_id, body.title)
        return {"updated": True}

    @application.delete("/internal/conversations/{conversation_id}", dependencies=[Depends(authorize)])
    async def delete_conversation(conversation_id: str, user_id: str = Depends(current_user)):
        await application.state.history_store.delete_conversation(user_id, conversation_id)
        return {"deleted": True}

    @application.get("/health")
    async def health() -> dict[str, str]:
        """Indica que el proceso ASGI está disponible, sin consumir cuota del modelo."""
        return {"status": "ok"}

    @application.post(
        "/internal/chat",
        response_model=ChatResponse,
        response_model_exclude_none=True,
        dependencies=[Depends(authorize)],
    )
    async def chat(
        request: ChatRequest, current_service: ChatService = Depends(chat_service),
        x_weave_user_id: str = Header(default=""),
    ) -> ChatResponse:
        """Genera una respuesta para una solicitud ya autenticada por NestJS."""
        try:
            if request.persistHistory:
                user_id = await current_user(x_weave_user_id)
                return await application.state.conversations.chat(user_id, request)
            return await current_service.chat(request)
        except ProviderUnavailable as error:
            logger.warning("AI generation failed: %s", error)
            raise HTTPException(status_code=503, detail="AI provider is temporarily unavailable") from None

    return application
