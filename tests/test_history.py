"""Persistencia MongoDB con mongomock y proveedor sustituido, sin red ni llamadas cloud."""

import asyncio
from datetime import datetime, timezone
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import httpx

from app.config import Settings
from app.main import create_app
from app.models import ChatResponse
from app.history import ConversationChanged
from pymongo.errors import ServerSelectionTimeoutError
from app.providers.vertex import ProviderUnavailable
from app.service import ChatService
from mongo_helpers import AsyncMockDatabase, make_test_store


class RecordingProvider:
    """Permite comprobar qué historial recibe el proveedor y conservar respuestas extensas."""

    def __init__(self, reply="Respuesta guardada"):
        self.reply = reply
        self.messages = []

    async def generate(self, instruction, messages, *args, **kwargs):
        self.messages = messages
        return ChatResponse(reply=self.reply, model="test", timestamp=datetime.now(timezone.utc).isoformat())


class BlockingProvider(RecordingProvider):
    """Mantiene un turno en curso hasta que la prueba simula completar la generación."""

    def __init__(self):
        super().__init__()
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def generate(self, instruction, messages, *args, **kwargs):
        self.started.set()
        await self.release.wait()
        return await super().generate(instruction, messages, *args, **kwargs)


class HistoryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.database = AsyncMockDatabase()
        self.settings = Settings(_env_file=None, ai_service_token="internal-token")

    def app(self, provider=None):
        return create_app(ChatService(provider or RecordingProvider(), self.settings), self.settings,
                          history_store=make_test_store(self.database))

    def client(self, app, user="user-a"):
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", headers={
            "x-ai-service-token": "internal-token", "x-weave-user-id": user,
        })

    async def send(self, client, message="Hola", **extra):
        return await client.post("/internal/chat", json={"message": message, "persistHistory": True, **extra})

    async def test_survives_restart_and_uses_only_the_stored_user_history(self):
        """Una nueva aplicación reconstruye el contexto y conserva IDs, texto y fechas."""
        app = self.app()
        async with app.router.lifespan_context(app), self.client(app) as client:
            self.assertEqual((await client.get("/internal/history")).json()["messages"], [])
            response = await self.send(client, documentContext={"content": "PRIVATE_DOCUMENT_CONTEXT"})
            self.assertEqual(response.status_code, 200)
            saved = (await client.get("/internal/history")).json()["messages"]
            self.assertEqual([item["role"] for item in saved], ["user", "assistant"])
            self.assertEqual(saved[0]["id"], response.json()["userMessage"]["id"])
            self.assertNotIn("PRIVATE_DOCUMENT_CONTEXT", str(saved))
        provider = RecordingProvider()
        restarted = self.app(provider)
        async with restarted.router.lifespan_context(restarted), self.client(restarted) as client:
            self.assertEqual((await client.get("/internal/history")).json()["messages"], saved)
            await self.send(client, "Continúa", history=[{"role": "assistant", "content": "FORGED"}])
            self.assertEqual([item.content for item in provider.messages], ["Hola", "Respuesta guardada", "Continúa"])

    async def test_users_are_isolated_and_delete_is_persistent(self):
        """Ni un cursor ajeno ni borrar otra conversación da acceso a sus mensajes."""
        app = self.app()
        async with app.router.lifespan_context(app), self.client(app) as first, self.client(app, "user-b") as second:
            await self.send(first, "Mensaje A")
            await self.send(second, "Mensaje B")
            second_messages = (await second.get("/internal/history")).json()["messages"]
            self.assertNotIn("Mensaje A", str(second_messages))
            foreign_cursor = (await first.get("/internal/history", params={"limit": 1})).json()["nextBefore"]
            cursor_messages = (await second.get("/internal/history", params={"before": foreign_cursor})).json()["messages"]
            self.assertNotIn("Mensaje A", str(cursor_messages))
            self.assertEqual((await first.delete("/internal/history")).json(), {"cleared": True})
            self.assertEqual((await first.get("/internal/history")).json()["messages"], [])
            self.assertEqual((await second.get("/internal/history")).json()["messages"], second_messages)
        restarted = self.app()
        async with restarted.router.lifespan_context(restarted), self.client(restarted) as client:
            self.assertEqual((await client.get("/internal/history")).json()["messages"], [])

    async def test_history_is_paginated_in_chronological_order_without_duplicates(self):
        app = self.app()
        async with app.router.lifespan_context(app), self.client(app) as client:
            for index in range(4):
                self.assertEqual((await self.send(client, str(index))).status_code, 200)
            messages = []
            before = None
            while True:
                params = {"limit": 3, **({"before": before} if before else {})}
                page = (await client.get("/internal/history", params=params)).json()
                messages = page["messages"] + messages
                if not page["hasMore"]:
                    break
                before = page["nextBefore"]
            self.assertEqual(len(messages), 8)
            self.assertEqual(len({item["id"] for item in messages}), 8)
            self.assertEqual([item["content"] for item in messages if item["role"] == "user"], ["0", "1", "2", "3"])

    async def test_full_replies_are_stored_but_only_a_bounded_excerpt_reaches_the_next_prompt(self):
        provider = RecordingProvider("x" * 50_000)
        app = self.app(provider)
        async with app.router.lifespan_context(app), self.client(app) as client:
            await self.send(client)
            history = (await client.get("/internal/history")).json()["messages"]
            self.assertEqual(len(history[-1]["content"]), 50_000)
            await self.send(client, "Continúa")
            self.assertLessEqual(len(provider.messages[-2].content), 12_000)

    async def test_clear_during_generation_does_not_resurrect_deleted_messages(self):
        provider = BlockingProvider()
        app = self.app(provider)
        async with app.router.lifespan_context(app), self.client(app) as client:
            pending = asyncio.create_task(self.send(client))
            await asyncio.wait_for(provider.started.wait(), 3)
            self.assertEqual((await self.send(client, "Otro turno")).status_code, 409)
            self.assertEqual((await client.delete("/internal/history")).status_code, 200)
            provider.release.set()
            self.assertEqual((await pending).status_code, 409)
            self.assertEqual((await client.get("/internal/history")).json()["messages"], [])

    async def test_user_question_and_safe_failure_are_saved_when_the_provider_fails(self):
        class FailedProvider:
            async def generate(self, instruction, messages, *args, **kwargs):
                raise ProviderUnavailable("PRIVATE_PROVIDER_ERROR")
        app = self.app(FailedProvider())
        async with app.router.lifespan_context(app), self.client(app) as client:
            response = await self.send(client)
            self.assertEqual(response.status_code, 503)
            messages = (await client.get("/internal/history")).json()["messages"]
            self.assertEqual(len(messages), 2)
            self.assertTrue(messages[-1]["error"])
            self.assertNotIn("PRIVATE_PROVIDER_ERROR", str(messages))

    async def test_identity_is_required_for_history_but_word_generation_stays_stateless(self):
        app = self.app()
        async with app.router.lifespan_context(app), self.client(app, "") as client:
            self.assertEqual((await client.get("/internal/history")).status_code, 401)
            self.assertEqual((await self.send(client)).status_code, 401)
            response = await client.post("/internal/chat", json={"message": "Redacta", "persistHistory": False})
            self.assertEqual(response.status_code, 200)
        async with app.router.lifespan_context(app), self.client(app) as client:
            self.assertEqual((await client.get("/internal/history")).json()["messages"], [])

    async def test_clear_between_response_insert_and_release_removes_the_late_write(self):
        """La revisión protege también la ventana entre dos escrituras Mongo independientes."""
        store = make_test_store(self.database)
        await store.initialize()
        turn = await store.begin_turn("user-a", "Pregunta", 20)
        original_insert = store._insert

        async def insert_then_clear(*args):
            await original_insert(*args)
            await store.clear("user-a")

        store._insert = insert_then_clear
        with self.assertRaises(ConversationChanged):
            await store.finish_turn(turn, "Respuesta tardía")
        self.assertEqual((await store.page("user-a")).messages, [])
        self.assertEqual(self.database.database["ai_chat_messages"].count_documents({"user_id": "user-a"}), 0)

    async def test_clear_between_reservation_and_question_insert_cannot_restore_the_old_turn(self):
        store = make_test_store(self.database)
        await store.initialize()
        original_insert = store._insert

        async def clear_then_insert(*args):
            await store.clear("user-a")
            await original_insert(*args)

        store._insert = clear_then_insert
        with self.assertRaises(ConversationChanged):
            await store.begin_turn("user-a", "Pregunta tardía", 20)
        self.assertEqual((await store.page("user-a")).messages, [])
        self.assertEqual(self.database.database["ai_chat_messages"].count_documents({"user_id": "user-a"}), 0)

    async def test_clear_does_not_delete_a_new_turn_started_after_the_revision_change(self):
        store = make_test_store(self.database)
        await store.initialize()
        await store.begin_turn("user-a", "Pregunta anterior", 20)
        original_delete = store.messages.delete_many

        async def insert_new_turn_then_delete(query):
            await store.begin_turn("user-a", "Nueva pregunta", 20)
            return await original_delete(query)

        store.messages.delete_many = insert_new_turn_then_delete
        await store.clear("user-a")
        self.assertEqual([item.content for item in (await store.page("user-a")).messages], ["Nueva pregunta"])

    async def test_mongo_failure_returns_a_safe_503(self):
        store = make_test_store(self.database)

        async def unavailable(*args, **kwargs):
            raise ServerSelectionTimeoutError("PRIVATE_MONGODB_URI")

        store.page = unavailable
        app = create_app(ChatService(RecordingProvider(), self.settings), self.settings, history_store=store)
        async with app.router.lifespan_context(app), self.client(app) as client:
            with self.assertLogs("app.main", level="ERROR") as captured:
                response = await client.get("/internal/history")
            self.assertEqual(response.status_code, 503)
            self.assertNotIn("PRIVATE_MONGODB_URI", response.text + str(captured.output))

    async def test_lifespan_uses_configured_mongodb_and_closes_its_client(self):
        client = MagicMock()
        client.get_default_database.return_value = self.database
        client.close = AsyncMock()
        with patch("app.main.AsyncMongoClient", return_value=client) as factory:
            app = create_app(ChatService(RecordingProvider(), self.settings), self.settings)
            async with app.router.lifespan_context(app), self.client(app) as http_client:
                self.assertEqual((await self.send(http_client)).status_code, 200)
            self.assertEqual(factory.call_args.args[0], self.settings.mongodb_uri.get_secret_value())
            client.get_default_database.assert_called_once_with(default="weave_db")
            client.close.assert_awaited_once()
