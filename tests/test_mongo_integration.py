"""Verificación opcional contra MongoDB real, en colecciones temporales propias de la prueba."""

import os
import unittest
from uuid import uuid4

from pymongo import AsyncMongoClient

from app.history import ChatHistoryStore, ConversationBusy


@unittest.skipUnless(os.environ.get("MONGODB_TEST_URI"), "Configurar MONGODB_TEST_URI para probar MongoDB real")
class MongoIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = AsyncMongoClient(os.environ["MONGODB_TEST_URI"], serverSelectionTimeoutMS=2000)
        self.database = self.client.get_default_database(default="weave_db")
        self.prefix = f"ai_test_{uuid4().hex}"
        self.store = ChatHistoryStore(self.database, collection_prefix=self.prefix)
        self.addAsyncCleanup(self.cleanup)
        await self.store.initialize()

    async def cleanup(self):
        try:
            await self.database.drop_collection(f"{self.prefix}_messages")
            await self.database.drop_collection(f"{self.prefix}_conversations")
            await self.database.drop_collection(f"{self.prefix}_threads")
        finally:
            await self.client.close()

    async def test_persistence_across_connections_user_isolation_and_clear(self):
        turn = await self.store.begin_turn("test-user-a", "Pregunta de prueba", 20)
        with self.assertRaises(ConversationBusy):
            await self.store.begin_turn("test-user-a", "Segundo turno", 20)
        await self.store.finish_turn(turn, "Respuesta de prueba")
        other_client = AsyncMongoClient(os.environ["MONGODB_TEST_URI"], serverSelectionTimeoutMS=2000)
        try:
            reopened = ChatHistoryStore(other_client.get_default_database(default="weave_db"), collection_prefix=self.prefix)
            self.assertEqual([message.content for message in (await reopened.page("test-user-a")).messages],
                             ["Pregunta de prueba", "Respuesta de prueba"])
            self.assertEqual((await reopened.page("test-user-b")).messages, [])
            await reopened.clear("test-user-a")
            self.assertEqual((await self.store.page("test-user-a")).messages, [])
        finally:
            await other_client.close()
