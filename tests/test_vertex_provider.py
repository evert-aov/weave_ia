"""Pruebas unitarias para el adaptador de Vertex AI / Gemini."""

import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from app.config import Settings
from app.models import ChatMessage
from app.providers.vertex import ProviderUnavailable, VertexProvider


class VertexProviderTests(unittest.IsolatedAsyncioTestCase):
    """Verifica la construcción del endpoint y cabeceras para Vertex AI."""

    async def test_endpoint_uses_global_host_and_model(self):
        """Usa aiplatform.googleapis.com cuando location es global."""
        settings = Settings(
            _env_file=None,
            ai_service_token="test-token",
            gemini_api_key="test-api-key",
            gcp_project_id="test-project",
            gcp_location="global",
            gemini_model="gemini-3.8-flash",
        )
        provider = VertexProvider(settings)
        try:
            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.raise_for_status.return_value = None
            mock_response.json.return_value = {
                "candidates": [
                    {
                        "content": {
                            "role": "model",
                            "parts": [{"text": "Hola desde Gemini"}],
                        }
                    }
                ]
            }
            with patch.object(provider.client, "post", new_callable=AsyncMock) as mock_post:
                mock_post.return_value = mock_response
                res = await provider.generate(
                    "Instrucción", [ChatMessage(role="user", content="Hola")]
                )
                self.assertEqual(res.reply, "Hola desde Gemini")
                self.assertEqual(res.model, "gemini-3.8-flash")
                mock_post.assert_called_once()
                call_args, call_kwargs = mock_post.call_args
                self.assertEqual(
                    call_args[0],
                    "https://aiplatform.googleapis.com/v1beta1/projects/test-project/locations/global/publishers/google/models/gemini-3.8-flash:generateContent",
                )
                self.assertEqual(
                    call_kwargs["headers"]["x-goog-api-key"], "test-api-key"
                )
        finally:
            await provider.close()

    async def test_endpoint_uses_regional_host_when_location_is_regional(self):
        """Usa {location}-aiplatform.googleapis.com cuando location es regional."""
        settings = Settings(
            _env_file=None,
            ai_service_token="test-token",
            gemini_api_key="test-api-key",
            gcp_project_id="test-project",
            gcp_location="us-central1",
            gemini_model="gemini-3.8-flash",
        )
        provider = VertexProvider(settings)
        try:
            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.raise_for_status.return_value = None
            mock_response.json.return_value = {
                "candidates": [
                    {
                        "content": {
                            "role": "model",
                            "parts": [{"text": "Respuesta"}],
                        }
                    }
                ]
            }
            with patch.object(provider.client, "post", new_callable=AsyncMock) as mock_post:
                mock_post.return_value = mock_response
                await provider.generate(
                    "Instrucción", [ChatMessage(role="user", content="Hola")]
                )
                call_args, _ = mock_post.call_args
                self.assertEqual(
                    call_args[0],
                    "https://us-central1-aiplatform.googleapis.com/v1beta1/projects/test-project/locations/us-central1/publishers/google/models/gemini-3.8-flash:generateContent",
                )
        finally:
            await provider.close()

    async def test_oauth_bearer_authentication_when_no_api_key(self):
        """Usa Authorization: Bearer cuando gemini_api_key está vacía."""
        settings = Settings(
            _env_file=None,
            ai_service_token="test-token",
            gemini_api_key="",
            gcp_project_id="test-project",
            gcp_location="global",
            gemini_model="gemini-4-argon",
        )
        provider = VertexProvider(settings)
        try:
            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.raise_for_status.return_value = None
            mock_response.json.return_value = {
                "candidates": [
                    {
                        "content": {
                            "role": "model",
                            "parts": [{"text": "Hola desde Argon"}],
                        }
                    }
                ]
            }
            with patch.object(provider, "_get_oauth_token", new_callable=AsyncMock) as mock_token, \
                 patch.object(provider.client, "post", new_callable=AsyncMock) as mock_post:
                mock_token.return_value = "ya29.mock-oauth-token"
                mock_post.return_value = mock_response

                res = await provider.generate(
                    "Instrucción", [ChatMessage(role="user", content="Hola")]
                )
                self.assertEqual(res.reply, "Hola desde Argon")
                self.assertEqual(res.model, "gemini-4-argon")

                call_args, call_kwargs = mock_post.call_args
                self.assertIn("Authorization", call_kwargs["headers"])
                self.assertEqual(call_kwargs["headers"]["Authorization"], "Bearer ya29.mock-oauth-token")
                self.assertNotIn("x-goog-api-key", call_kwargs["headers"])
                self.assertNotIn("params", call_kwargs)
        finally:
            await provider.close()

    async def test_provider_unavailable_when_neither_key_nor_oauth_available(self):
        """Lanza ProviderUnavailable si no hay API key ni credenciales OAuth."""
        settings = Settings(
            _env_file=None,
            ai_service_token="test-token",
            gemini_api_key="",
            gcp_project_id="test-project",
            gcp_location="global",
        )
        provider = VertexProvider(settings)
        try:
            with patch.object(provider, "_get_oauth_token", new_callable=AsyncMock) as mock_token:
                mock_token.return_value = None
                with self.assertRaises(ProviderUnavailable):
                    await provider.generate(
                        "Instrucción", [ChatMessage(role="user", content="Hola")]
                    )
        finally:
            await provider.close()

    async def test_custom_model_selection_and_aliases(self):
        """Permite seleccionar modelos alternativos y alias de la familia Gemini."""
        settings = Settings(
            _env_file=None,
            ai_service_token="test-token",
            gemini_api_key="test-api-key",
            gcp_project_id="test-project",
            gcp_location="global",
            gemini_model="gemini-3.8-flash",
        )
        provider = VertexProvider(settings)
        try:
            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.raise_for_status.return_value = None
            mock_response.json.return_value = {
                "candidates": [{"content": {"role": "model", "parts": [{"text": "OK"}]}}]
            }
            cases = [
                ("gemini-2.5-flash", "gemini-2.5-flash"),
                ("gemini-2.5-flash-image", "gemini-2.5-flash-image"),
                ("gemini-3.1-flash-image", "gemini-3.1-flash-image"),
                ("gemini-nano-banana-2.1", "gemini-nano-banana-2.1"),
                ("nano-banana", "gemini-nano-banana-2.1"),
                ("image", "gemini-nano-banana-2.1"),
                ("argon", "gemini-4-argon"),
                ("gemini-4-hydrogen", "gemini-4-hydrogen"),
                ("hydrogen", "gemini-4-hydrogen"),
                ("gemini-4-carbon", "gemini-4-carbon"),
                ("carbon", "gemini-4-carbon"),
            ]
            with patch.object(provider.client, "post", new_callable=AsyncMock) as mock_post:
                mock_post.return_value = mock_response

                for requested_model, expected_model in cases:
                    with self.subTest(requested_model=requested_model):
                        res = await provider.generate(
                            "Instrucción",
                            [ChatMessage(role="user", content="Hola")],
                            model=requested_model,
                        )
                        self.assertEqual(res.model, expected_model)
                        call_args, _ = mock_post.call_args
                        self.assertIn(f"models/{expected_model}:generateContent", call_args[0])
        finally:
            await provider.close()

    async def test_reads_all_visible_parts_and_skips_thoughts(self):
        provider = VertexProvider(Settings(_env_file=None, gemini_api_key="test", gcp_project_id="test"))
        try:
            response = MagicMock(status_code=200)
            response.json.return_value = {"candidates": [{"finishReason": "STOP", "content": {"parts": [
                {"text": "private thought", "thought": True}, {"text": "Primera "}, {"text": "segunda"}
            ]}}]}
            with patch.object(provider.client, "post", new=AsyncMock(return_value=response)):
                result = await provider.generate("Instruction", [ChatMessage(role="user", content="Hola")])
                self.assertEqual(result.reply, "Primera segunda")
        finally:
            await provider.close()

    async def test_image_model_requests_image_modality_and_returns_inline_images(self):
        """Usa responseModalities TEXT+IMAGE en los modelos de imagen y extrae inlineData."""
        provider = VertexProvider(Settings(_env_file=None, gemini_api_key="test", gcp_project_id="test"))
        try:
            response = MagicMock(status_code=200)
            response.json.return_value = {
                "candidates": [{
                    "finishReason": "STOP",
                    "content": {
                        "parts": [
                            {"inlineData": {"mimeType": "image/png", "data": "iVBORw0KGgo="}},
                        ]
                    },
                }]
            }
            for image_model in ("gemini-nano-banana-2.1", "gemini-3.1-flash-image", "gemini-2.5-flash-image"):
                with self.subTest(image_model=image_model):
                    with patch.object(provider.client, "post", new=AsyncMock(return_value=response)) as mock_post:
                        result = await provider.generate(
                            "Instrucción",
                            [ChatMessage(role="user", content="Genera un ícono rojo")],
                            model=image_model,
                        )
                    self.assertEqual(result.model, image_model)
                    self.assertEqual(result.reply, "Imagen generada.")
                    self.assertEqual(len(result.images), 1)
                    self.assertEqual(result.images[0].mimeType, "image/png")
                    self.assertEqual(result.images[0].data, "iVBORw0KGgo=")
                    payload = mock_post.call_args.kwargs["json"]
                    self.assertEqual(payload["generationConfig"]["responseModalities"], ["TEXT", "IMAGE"])
        finally:
            await provider.close()

    async def test_truncated_edit_output_is_recoverable_and_never_returned(self):
        from app.edits import InvalidEditResponse
        provider = VertexProvider(Settings(_env_file=None, gemini_api_key="test", gcp_project_id="test"))
        try:
            response = MagicMock(status_code=200)
            response.json.return_value = {"candidates": [{"finishReason": "MAX_TOKENS", "content": {"parts": [{"text": "{incomplete"}]}}]}
            with patch.object(provider.client, "post", new=AsyncMock(return_value=response)):
                with self.assertRaisesRegex(InvalidEditResponse, "MAX_TOKENS"):
                    await provider.generate("Instruction", [ChatMessage(role="user", content="Hola")], editing=True)
        finally:
            await provider.close()

    async def test_gemini_4_edit_follows_continuation_and_joins_all_segments(self):
        settings = Settings(
            _env_file=None,
            gemini_api_key="test",
            gcp_project_id="test",
            gemini_model="gemini-4-argon",
            ai_edit_max_output_tokens=65_536,
        )
        provider = VertexProvider(settings)
        try:
            first = MagicMock(status_code=200)
            first.json.return_value = {"candidates": [{
                "finishReason": "CONTINUATION",
                "continuationToken": "opaque-next-segment",
                "content": {"parts": [{"text": '{"reply":"act'}]},
            }]}
            second = MagicMock(status_code=200)
            second.json.return_value = {"candidates": [{
                "finishReason": "STOP",
                "content": {"parts": [{"text": 'ualiza","edits":[]}'}]},
            }]}
            with patch.object(provider.client, "post", new=AsyncMock(side_effect=[first, second])) as mock_post:
                result = await provider.generate(
                    "Edita el documento", [ChatMessage(role="user", content="Actualiza")], editing=True
                )

            self.assertEqual(result.reply, '{"reply":"actualiza","edits":[]}')
            self.assertEqual(mock_post.await_count, 2)
            first_payload = mock_post.await_args_list[0].kwargs["json"]
            next_payload = mock_post.await_args_list[1].kwargs["json"]
            self.assertEqual(first_payload["generationConfig"]["maxOutputTokens"], 65_536)
            self.assertEqual(next_payload["continuationToken"], "opaque-next-segment")
            self.assertEqual(next_payload["contents"], first_payload["contents"])
        finally:
            await provider.close()

    async def test_non_gemini_4_output_budget_stays_within_direct_http_limit(self):
        settings = Settings(
            _env_file=None,
            gemini_api_key="test",
            gcp_project_id="test",
            gemini_model="gemini-3.8-flash",
            ai_max_output_tokens=65_536,
        )
        provider = VertexProvider(settings)
        try:
            response = MagicMock(status_code=200)
            response.json.return_value = {"candidates": [{
                "finishReason": "STOP", "content": {"parts": [{"text": "ok"}]}
            }]}
            with patch.object(provider.client, "post", new=AsyncMock(return_value=response)) as mock_post:
                await provider.generate("Instrucción", [ChatMessage(role="user", content="Hola")])
            self.assertEqual(mock_post.await_args.kwargs["json"]["generationConfig"]["maxOutputTokens"], 32_768)
        finally:
            await provider.close()

    async def test_rejects_unsupported_or_path_injected_model_names(self):
        provider = VertexProvider(Settings(_env_file=None, gemini_api_key="test", gcp_project_id="test"))
        try:
            for bad_model in ("../evil-model", "gemini-999-ultra", "model?key=leak"):
                with self.subTest(bad_model=bad_model):
                    with self.assertRaises(ProviderUnavailable):
                        await provider.generate(
                            "Instrucción",
                            [ChatMessage(role="user", content="Hola")],
                            model=bad_model,
                        )
        finally:
            await provider.close()
