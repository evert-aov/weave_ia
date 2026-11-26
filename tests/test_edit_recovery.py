"""Recuperación acotada de edición y diagnósticos sin contenido privado."""
import json
import unittest
from unittest.mock import AsyncMock
from app.config import Settings
from app.models import ChatRequest, ChatResponse, EditTarget
from app.service import ChatService
from app.edits import InvalidEditResponse

class EditRecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_plain_chat_cannot_claim_it_modified_the_document(self):
        provider = AsyncMock()
        provider.generate.return_value = ChatResponse(
            reply="He actualizado el libro y agregué una hoja nueva.",
            model="fake", timestamp="2026-11-08T00:00:00Z",
        )
        response = await ChatService(provider, Settings(_env_file=None)).chat(
            ChatRequest(message="Actualiza mi libro")
        )
        self.assertIn("No se aplicaron cambios", response.reply)
        self.assertIn("Editar documento", response.reply)

    async def test_retries_invalid_changes_once_and_validates_again(self):
        good = ChatResponse(reply=json.dumps({"reply": "Prefijo preparado", "edits": [
            {"target": "page:last:text:0", "before": "2.4 ", "after": ""}
        ]}), model="fake", timestamp="2026-11-08T00:00:00Z")
        provider = AsyncMock()
        provider.generate.side_effect = [good.model_copy(update={"reply": "{incomplete"}), good]
        request = ChatRequest(message="Elimina numeración", editTargets=[EditTarget(id="page:last:text:0", text="2.4 OFERTA")])
        response = await ChatService(provider, Settings(_env_file=None)).chat(request)
        self.assertEqual(response.edits[0].after, "")
        self.assertEqual(provider.generate.await_count, 2)
        self.assertIn("no se aplicó", provider.generate.call_args.args[1][-1].content)

    async def test_does_not_return_invalid_response_after_second_failure(self):
        provider = AsyncMock()
        provider.generate.return_value = ChatResponse(reply="{incomplete", model="fake", timestamp="2026-11-08T00:00:00Z")
        with self.assertRaises(InvalidEditResponse):
            await ChatService(provider, Settings(_env_file=None)).chat(ChatRequest(
                message="Corrige", editTargets=[EditTarget(id="page:x:text:0", text="Texto")]))
        self.assertEqual(provider.generate.await_count, 2)
