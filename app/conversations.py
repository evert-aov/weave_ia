"""Orquestación del chat persistente, separada del proveedor y de HTTP."""

from app.history import ChatHistoryStore
from app.models import ChatMessage, ChatRequest, ChatResponse
from app.providers.vertex import ProviderUnavailable
from app.service import ChatService


class ConversationService:
    """El contexto conversacional proviene del almacenamiento del usuario, no del navegador."""

    def __init__(self, chat_service: ChatService, store: ChatHistoryStore):
        self.chat_service = chat_service
        self.store = store

    async def chat(self, user_id: str, request: ChatRequest) -> ChatResponse:
        scope = await self.store.conversation_scope(user_id, request.conversationId)
        turn = await self.store.begin_turn(
            scope, request.message,
            self.chat_service.settings.ai_max_history_messages,
        )
        history = [ChatMessage(role=item.role, content=item.content) for item in turn.history]
        bounded_request = request.model_copy(update={"history": history})
        try:
            response = await self.chat_service.chat(bounded_request)
        except ProviderUnavailable:
            await self.store.finish_turn(
                turn,
                "No se pudo completar la respuesta de IA. Inténtalo de nuevo.", True,
            )
            raise
        await self.store.touch_conversation(user_id, request.conversationId, request.message)
        assistant = await self.store.finish_turn(turn, response.reply, images=response.images)
        return response.model_copy(update={"userMessage": turn.user_message, "assistantMessage": assistant})
