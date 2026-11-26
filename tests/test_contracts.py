"""Contratos de la frontera FastAPI."""

import unittest
from pydantic import ValidationError

from app.models import ChatRequest


class ContractTests(unittest.TestCase):
    """Verifica privacidad y rigor en el DTO del puente."""

    def test_document_context_is_removed_when_user_opted_out(self):
        """El opt-out prevalece incluso si un cliente conserva el objeto en memoria."""
        request = ChatRequest(
            message="Resume esto",
            includeDocumentContext=False,
            documentContext={"title": "Privado", "content": "No debe enviarse"},
        )
        self.assertIsNone(request.documentContext)

    def test_rejects_blank_messages_and_unknown_fields(self):
        """No acepta solicitudes ambiguas ni extensiones silenciosas del contrato."""
        for payload in ({"message": "   "}, {"message": "Hola", "unknown": True}):
            with self.subTest(payload=payload), self.assertRaises(ValidationError):
                ChatRequest.model_validate(payload)

    def test_long_previous_reply_is_bounded_without_rejecting_the_next_turn(self):
        """El historial conserva un extracto; no limita el texto visible de la respuesta original."""
        request = ChatRequest.model_validate({
            "message": "Continúa",
            "history": [{"role": "assistant", "content": "x" * 50_000}],
        })
        self.assertEqual(len(request.history[0].content), 12_000)

    def test_accepts_model_selection(self):
        """Acepta un modelo específico en la solicitud."""
        for model in ("gemini-4-argon", "gemini-4-hydrogen", "gemini-4-carbon"):
            with self.subTest(model=model):
                request = ChatRequest.model_validate({"message": "Hola", "model": model})
                self.assertEqual(request.model, model)

    def test_accepts_large_documents_with_more_than_two_thousand_edit_targets(self):
        """El contrato admite los destinos que puede capturar el editor en documentos grandes."""
        targets = [{"id": f"page:{index}", "text": ""} for index in range(2_500)]
        request = ChatRequest.model_validate({"message": "Actualiza el documento", "editTargets": targets})
        self.assertEqual(len(request.editTargets), 2_500)
