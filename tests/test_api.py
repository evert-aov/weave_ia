"""Pruebas de la API con un proveedor sustituido, sin tráfico a Vertex."""

from datetime import datetime, timezone
import asyncio
import unittest

import httpx

from app.config import Settings
from app.main import create_app
from app.models import ChatResponse
from app.service import ChatService
from mongo_helpers import AsyncMockDatabase, make_test_store


class FakeProvider:
    """Registra la llamada que recibiría el adaptador cloud."""

    def __init__(self):
        self.instruction = ""
        self.messages = []

    async def generate(self, instruction, messages, *args, **kwargs):
        self.instruction = instruction
        self.messages = messages
        return ChatResponse(
            reply="Respuesta de prueba",
            model="fake-model",
            timestamp=datetime.now(timezone.utc).isoformat(),
        )


class ApiTests(unittest.IsolatedAsyncioTestCase):
    """Comprueba el endpoint sin realizar llamadas cloud."""

    def setUp(self):
        self.database = AsyncMockDatabase()

    async def test_long_history_has_a_total_budget_and_keeps_the_newest_turns(self):
        """Respuestas extensas previas no hacen crecer sin límite la petición al proveedor."""
        settings = Settings(_env_file=None, ai_service_token="test-token")
        provider = FakeProvider()
        app = create_app(ChatService(provider, settings), settings, history_store=make_test_store(self.database))
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                response = await client.post(
                    "/internal/chat", headers={"x-ai-service-token": "test-token"},
                    json={"message": "Continúa", "history": [
                        {"role": "assistant", "content": f"{index}:" + "x" * 30_000}
                        for index in range(40)
                    ]},
                )
        self.assertEqual(response.status_code, 200)
        self.assertLessEqual(sum(len(turn.content) for turn in provider.messages[:-1]), settings.ai_max_history_chars)
        self.assertTrue(provider.messages[-2].content.startswith("39:"))
        self.assertEqual(provider.messages[-1].content, "Continúa")

    def test_internal_chat_requires_token_and_preserves_public_contract(self):
        """NestJS recibe la misma forma de respuesta que ya consume Angular."""
        settings = Settings(_env_file=None, ai_service_token="test-token")
        provider = FakeProvider()
        app = create_app(ChatService(provider, settings), settings, history_store=make_test_store(self.database))
        async def request():
            """Ejecuta lifespan explícitamente para no requerir un servidor real en la suite."""
            async with app.router.lifespan_context(app):
                transport = httpx.ASGITransport(app=app)
                async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                    unauthorized = await client.post("/internal/chat", json={"message": "Hola"})
                    response = await client.post(
                        "/internal/chat",
                        headers={"x-ai-service-token": "test-token"},
                        json={
                            "message": "Haz un resumen",
                            "history": [{"role": "assistant", "content": "¿Qué necesitas?"}],
                            "documentContext": {"title": "Plan", "content": "Primer punto"},
                        },
                    )
            return unauthorized, response

        unauthorized, response = asyncio.run(request())
        self.assertEqual(unauthorized.status_code, 401)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["reply"], "Respuesta de prueba")
        self.assertEqual(provider.messages[-1].content, "Haz un resumen")
        self.assertIn("Título: Plan", provider.instruction)
        self.assertIn("no incluye destinos editables", provider.instruction)
        self.assertIn("todavía no se aplicó ninguno", provider.instruction)

    async def test_full_document_is_accepted_and_only_bounded_excerpt_reaches_provider(self):
        """Un documento largo no bloquea el chat al activar el contexto desde Angular."""
        settings = Settings(_env_file=None, ai_service_token="test-token")
        provider = FakeProvider()
        app = create_app(ChatService(provider, settings), settings, history_store=make_test_store(self.database))
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                response = await client.post(
                    "/internal/chat",
                    headers={"x-ai-service-token": "test-token"},
                    json={
                        "message": "Resume el documento",
                        "documentContext": {
                            "title": "Documento largo",
                            "docType": "doc",
                            "content": "x" * (settings.ai_max_document_chars + 1_000) + "OUTSIDE_EXCERPT",
                        },
                        "includeDocumentContext": True,
                    },
                )
        self.assertEqual(response.status_code, 200)
        self.assertIn("x" * settings.ai_max_document_chars, provider.instruction)
        self.assertNotIn("x" * (settings.ai_max_document_chars + 1), provider.instruction)
        self.assertNotIn("OUTSIDE_EXCERPT", provider.instruction)

    async def test_validation_identifies_invalid_field_without_returning_its_value(self):
        """El diagnóstico señala el contrato roto y omite texto privado y el cuerpo original."""
        settings = Settings(_env_file=None, ai_service_token="test-token")
        provider = FakeProvider()
        app = create_app(ChatService(provider, settings), settings, history_store=make_test_store(self.database))
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                with self.assertLogs("app.main", level="WARNING") as captured:
                    response = await client.post(
                        "/internal/chat",
                        headers={"x-ai-service-token": "test-token"},
                        json={
                            "message": "Hola",
                            "documentContext": {"content": {"private": "CONFIDENTIAL_TEXT"}},
                        },
                    )
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["detail"], [
            {"loc": ["body", "documentContext", "content"], "type": "string_type"},
        ])
        self.assertNotIn("CONFIDENTIAL_TEXT", response.text)
        self.assertIn("body.documentContext.content (string_type)", captured.output[0])
        self.assertNotIn("CONFIDENTIAL_TEXT", captured.output[0])
        self.assertEqual(provider.messages, [])
