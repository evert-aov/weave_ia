"""Historial MongoDB propio de FastAPI, aislado por usuario autenticado en NestJS."""

from dataclasses import dataclass
from datetime import datetime, timezone
import time
from uuid import uuid4

from pymongo import ASCENDING, DESCENDING, ReturnDocument
from pymongo.errors import DuplicateKeyError, PyMongoError

from app.models import HistoryPage, StoredChatMessage, ConversationSummary, GeneratedImage


class ConversationBusy(RuntimeError):
    """Otro turno del mismo usuario sigue en curso."""


class ConversationChanged(RuntimeError):
    """La conversación se borró o cambió mientras se generaba una respuesta."""


@dataclass(frozen=True)
class PendingTurn:
    """Referencia de un turno que solo puede completarse en su revisión original."""

    user_id: str
    revision: int
    request_id: str
    sequence: int
    user_message: StoredChatMessage
    history: list[StoredChatMessage]


class ChatHistoryStore:
    """Usa colecciones propias en el MongoDB compartido; no escribe notas ni usuarios."""

    def __init__(self, database, lease_seconds: int = 120, collection_prefix: str = "ai_chat"):
        self.conversations = database[f"{collection_prefix}_conversations"]
        self.messages = database[f"{collection_prefix}_messages"]
        self.threads = database[f"{collection_prefix}_threads"]
        self.lease_seconds = lease_seconds

    async def initialize(self) -> None:
        """Crea el índice de propietario, revisión y secuencia sin alterar mensajes existentes."""
        await self.threads.create_index([("owner", ASCENDING), ("updatedAt", DESCENDING)])
        await self.messages.create_index(
            [("user_id", ASCENDING), ("revision", ASCENDING), ("sequence", DESCENDING)],
            unique=True, name="messages_by_user_revision_sequence",
        )

    async def _ensure_conversation(self, user_id: str) -> None:
        try:
            await self.conversations.update_one(
                {"_id": user_id}, {"$setOnInsert": {
                    "revision": 0, "next_sequence": 0, "active_request": None, "active_since": None,
                }}, upsert=True,
            )
        except DuplicateKeyError:
            # Otra instancia pudo crear simultáneamente la misma conversación.
            pass

    @staticmethod
    def _message(document) -> StoredChatMessage:
        return StoredChatMessage(
            id=document["_id"], role=document["role"], content=document["content"],
            timestamp=document["timestamp"], error=bool(document["error"]),
            images=document.get("images") or [],
        )

    @staticmethod
    def _new_message(
        role: str, content: str, error: bool = False, images: list[GeneratedImage] | None = None
    ) -> StoredChatMessage:
        return StoredChatMessage(
            id=str(uuid4()), role=role, content=content,
            timestamp=datetime.now(timezone.utc).isoformat(), error=error,
            images=images or [],
        )

    async def _insert(self, user_id: str, revision: int, request_id: str,
                      sequence: int, message: StoredChatMessage) -> None:
        await self.messages.insert_one({
            "_id": message.id, "user_id": user_id, "revision": revision,
            "request_id": request_id, "sequence": sequence,
            **message.model_dump(exclude={"id"}),
        })

    async def begin_turn(self, user_id: str, content: str, history_limit: int) -> PendingTurn:
        """Reserva atómicamente un turno y guarda la pregunta antes de consultar al proveedor."""
        await self._ensure_conversation(user_id)
        request_id = str(uuid4())
        now = time.time()
        conversation = await self.conversations.find_one_and_update(
            {"_id": user_id, "$or": [
                {"active_request": None}, {"active_since": {"$lt": now - self.lease_seconds}},
            ]},
            {"$set": {"active_request": request_id, "active_since": now}, "$inc": {"next_sequence": 2}},
            return_document=ReturnDocument.AFTER,
        )
        if conversation is None:
            raise ConversationBusy()
        revision = conversation["revision"]
        sequence = conversation["next_sequence"] - 1
        ownership = {"_id": user_id, "revision": revision, "active_request": request_id}
        user_message = self._new_message("user", content)
        try:
            await self._insert(user_id, revision, request_id, sequence, user_message)
            rows = await self.messages.find({
                "user_id": user_id, "revision": revision, "error": False,
                "sequence": {"$lt": sequence},
            }).sort("sequence", DESCENDING).limit(history_limit).to_list(length=history_limit)
            if await self.conversations.find_one(ownership) is None:
                await self.messages.delete_many({"user_id": user_id, "request_id": request_id})
                raise ConversationChanged()
        except PyMongoError:
            # Libera solo la reserva propia, sin interferir con un borrado o un turno posterior.
            try:
                await self.conversations.update_one(ownership, {"$set": {"active_request": None, "active_since": None}})
            except PyMongoError:
                pass
            raise
        return PendingTurn(user_id, revision, request_id, sequence, user_message,
                           [self._message(row) for row in reversed(rows)])

    async def finish_turn(
        self, turn: PendingTurn, content: str, error: bool = False, images: list[GeneratedImage] | None = None
    ) -> StoredChatMessage:
        """No publica respuestas de una revisión borrada, incluso si terminó en otra instancia."""
        ownership = {"_id": turn.user_id, "revision": turn.revision, "active_request": turn.request_id}
        if await self.conversations.find_one(ownership) is None:
            raise ConversationChanged()
        message = self._new_message("assistant", content, error, images)
        await self._insert(turn.user_id, turn.revision, turn.request_id, turn.sequence + 1, message)
        released = await self.conversations.update_one(
            ownership, {"$set": {"active_request": None, "active_since": None}},
        )
        if not released.matched_count:
            await self.messages.delete_many({"user_id": turn.user_id, "request_id": turn.request_id})
            raise ConversationChanged()
        return message

    async def page(self, user_id: str, limit: int = 50, before: int | None = None) -> HistoryPage:
        """Filtra siempre por propietario y revisión activa; el cursor no concede acceso."""
        conversation = await self.conversations.find_one({"_id": user_id})
        if conversation is None:
            return HistoryPage(messages=[])
        query = {"user_id": user_id, "revision": conversation["revision"]}
        if before is not None:
            query["sequence"] = {"$lt": before}
        rows = await self.messages.find(query).sort("sequence", DESCENDING).limit(limit + 1).to_list(length=limit + 1)
        has_more = len(rows) > limit
        selected = rows[:limit]
        return HistoryPage(
            messages=[self._message(row) for row in reversed(selected)], hasMore=has_more,
            nextBefore=selected[-1]["sequence"] if has_more else None,
        )

    async def clear(self, user_id: str) -> None:
        """Cambia la revisión antes de borrar para que las respuestas tardías no reaparezcan."""
        await self._ensure_conversation(user_id)
        conversation = await self.conversations.find_one_and_update(
            {"_id": user_id}, {"$inc": {"revision": 1}, "$set": {"active_request": None, "active_since": None}},
            return_document=ReturnDocument.AFTER,
        )
        # No elimina un turno nuevo que haya empezado después del cambio de revisión.
        await self.messages.delete_many({"user_id": user_id, "revision": {"$lt": conversation["revision"]}})


    async def _legacy_thread(self, user_id: str) -> None:
        """Conserva el historial anterior sin migrar ni duplicar sus mensajes."""
        try:
            await self.threads.update_one({"_id": user_id}, {"$setOnInsert": {
                "owner": user_id, "id": "default", "title": "Chat principal", "deleted": False,
                "updatedAt": datetime.now(timezone.utc).isoformat(),
            }}, upsert=True)
        except DuplicateKeyError:
            pass

    async def list_conversations(self, user_id: str, limit: int = 200) -> list[ConversationSummary]:
        await self._legacy_thread(user_id)
        rows = await self.threads.find({"owner": user_id, "deleted": False}).sort("updatedAt", DESCENDING).limit(limit).to_list(length=limit)
        return [ConversationSummary(id=row["id"], title=row["title"], updatedAt=row["updatedAt"]) for row in rows]

    async def create_conversation(self, user_id: str, title: str) -> ConversationSummary:
        conversation_id = str(uuid4())
        item = ConversationSummary(id=conversation_id, title=title, updatedAt=datetime.now(timezone.utc).isoformat())
        await self.threads.insert_one({"_id": f"{user_id}:chat:{conversation_id}", "owner": user_id,
                                       "deleted": False, **item.model_dump()})
        return item

    async def conversation_scope(self, user_id: str, conversation_id: str = "default") -> str:
        if conversation_id == "default":
            await self._legacy_thread(user_id)
        row = await self.threads.find_one({"owner": user_id, "id": conversation_id, "deleted": False})
        if row is None:
            raise ConversationChanged()
        return row["_id"]

    async def rename_conversation(self, user_id: str, conversation_id: str, title: str) -> None:
        scope = await self.conversation_scope(user_id, conversation_id)
        await self.threads.update_one({"_id": scope, "deleted": False}, {"$set": {
            "title": title, "updatedAt": datetime.now(timezone.utc).isoformat(),
        }})

    async def touch_conversation(self, user_id: str, conversation_id: str, message: str) -> None:
        scope = await self.conversation_scope(user_id, conversation_id)
        await self.threads.update_one({"_id": scope, "title": "Nuevo chat"}, {"$set": {"title": message.strip()[:80]}})
        await self.threads.update_one({"_id": scope}, {"$set": {"updatedAt": datetime.now(timezone.utc).isoformat()}})

    async def delete_conversation(self, user_id: str, conversation_id: str) -> None:
        scope = await self.conversation_scope(user_id, conversation_id)
        await self.threads.update_one({"_id": scope}, {"$set": {"deleted": True}})
        await self.clear(scope)
