"""Pruebas de enrutamiento automático y persistencia de imágenes generadas."""

import unittest

from app.config import Settings
from app.conversations import ConversationService
from app.models import ChatRequest, ChatResponse, EditTarget, GeneratedImage
from app.providers.vertex import IMAGE_GENERATION_MODEL
from app.service import ChatService, is_image_generation_request
from tests.mongo_helpers import make_test_store


class RecordingProvider:
    """Proveedor doble que registra el modelo efectivo usado en cada turno."""

    def __init__(self, images: list[GeneratedImage] | None = None, reply: str = "Listo"):
        self.calls: list[dict] = []
        self._images = images or []
        self._reply = reply

    async def generate(self, system_instruction, messages, editing=False, model=None, attachments=None):
        self.calls.append({"model": model, "editing": editing, "messages": messages})
        return ChatResponse(
            reply=self._reply,
            model=model or "gemini-3.8-flash",
            timestamp="2026-11-23T00:00:00+00:00",
            images=self._images,
        )


class ImageRoutingTests(unittest.IsolatedAsyncioTestCase):
    """Verifica detección de intención de imagen, enrutamiento automático y persistencia."""

    def test_detects_image_generation_prompts_without_false_positives(self):
        for prompt in (
            "Genera una imagen de un gato astronauta",
            "Genérame un logo minimalista para Weave",
            "Crea una ilustración de una montaña",
            "Dibújame un paisaje nocturno",
            "Generate an image of a red circle",
            "Create a simple icon for a notebook",
        ):
            with self.subTest(positive=prompt):
                self.assertTrue(is_image_generation_request(prompt))

        for prompt in (
            "Describe esta imagen\n\n[Adjuntos: imagen.png]",
            "Analiza la foto adjunta",
            "Resume el documento actual",
            "Genera una tabla con los ingresos trimestrales",
            "Crea un script en Python para redimensionar imágenes",
        ):
            with self.subTest(negative=prompt):
                self.assertFalse(is_image_generation_request(prompt))

    async def test_routes_image_request_from_text_model_to_default_image_model(self):
        provider = RecordingProvider(
            images=[GeneratedImage(mimeType="image/png", data="iVBORw0KGgo=")],
            reply="Imagen generada.",
        )
        service = ChatService(provider, Settings(_env_file=None, ai_service_token="token"))

        response = await service.chat(
            ChatRequest(message="Genera una imagen de un bosque", model="gemini-3.8-flash")
        )

        self.assertEqual(IMAGE_GENERATION_MODEL, "gemini-nano-banana-2.1")
        self.assertEqual(provider.calls[0]["model"], "gemini-nano-banana-2.1")
        self.assertEqual(response.model, "gemini-nano-banana-2.1")
        self.assertEqual(len(response.images), 1)

    async def test_keeps_selected_model_when_editing_document(self):
        provider = RecordingProvider(reply='{"reply":"Sin cambios necesarios","edits":[]}')
        service = ChatService(provider, Settings(_env_file=None, ai_service_token="token"))

        await service.chat(
            ChatRequest(
                message="Genera una imagen en el texto",
                model="gemini-3.8-flash",
                editTargets=[EditTarget(id="p1", text="Hola")],
            )
        )

        self.assertEqual(provider.calls[0]["model"], "gemini-3.8-flash")
        self.assertTrue(provider.calls[0]["editing"])

    async def test_persists_generated_images_in_history(self):
        store = make_test_store()
        await store.initialize()
        provider = RecordingProvider(
            images=[GeneratedImage(mimeType="image/png", data="iVBORw0KGgo=")],
            reply="Aquí tienes la imagen.",
        )
        conversations = ConversationService(
            ChatService(provider, Settings(_env_file=None, ai_service_token="token")),
            store,
        )

        response = await conversations.chat(
            "user-1",
            ChatRequest(message="Crea un icono minimalista", model="gemini-3.8-flash", persistHistory=True),
        )
        self.assertEqual(len(response.images), 1)
        self.assertEqual(len(response.assistantMessage.images), 1)

        page = await store.page(await store.conversation_scope("user-1", "default"))
        self.assertEqual(len(page.messages[-1].images), 1)
        self.assertEqual(page.messages[-1].images[0].data, "iVBORw0KGgo=")
