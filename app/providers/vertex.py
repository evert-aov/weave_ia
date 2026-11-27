"""Adaptador HTTP para Vertex AI/Gemini sin filtrar credenciales al cliente."""

import asyncio
from datetime import datetime, timezone
import shutil
import subprocess
import time

import httpx

from app.config import Settings
from app.models import ChatMessage, ChatResponse, GeneratedImage


class ProviderUnavailable(RuntimeError):
    """Fallo operativo seguro de un proveedor externo."""


IMAGE_GENERATION_MODEL = "gemini-nano-banana-2.1"
IMAGE_GENERATION_MODELS = frozenset({
    "gemini-2.5-flash-image",
    "gemini-3.1-flash-image",
    "gemini-nano-banana-2.1",
})
GENERATED_IMAGE_MIMES = frozenset({"image/png", "image/jpeg", "image/webp"})

SUPPORTED_MODELS = {
    "gemini-2.5-flash": "gemini-2.5-flash",
    "gemini-2.5-flash-image": "gemini-2.5-flash-image",
    "gemini-3.1-flash-image": "gemini-3.1-flash-image",
    "gemini-nano-banana-2.1": "gemini-nano-banana-2.1",
    "nano-banana": "gemini-nano-banana-2.1",
    "image": IMAGE_GENERATION_MODEL,
    "gemini-3.8-flash": "gemini-3.8-flash",
    "gemini-4-argon": "gemini-4-argon",
    "argon": "gemini-4-argon",
    "gemini-4-hydrogen": "gemini-4-hydrogen",
    "hydrogen": "gemini-4-hydrogen",
    "gemini-4-carbon": "gemini-4-carbon",
    "carbon": "gemini-4-carbon",
}


class VertexProvider:
    """Implementa el contrato de generación contra la API REST de Vertex AI.

    Soporta autenticación dual con detección automática:
    1. Si `GEMINI_API_KEY` está configurada, se usa la cabecera `x-goog-api-key`.
    2. Si `GEMINI_API_KEY` está vacía, recurre automáticamente a credenciales de
       Google Cloud (OAuth2 Bearer token vía `gcloud` en desarrollo o `google-auth` /
       Application Default Credentials en Docker / Cloud Run / Kubernetes).
    """

    def __init__(self, settings: Settings):
        """Crea un cliente reutilizable; no hace llamadas de red en el constructor."""
        self.settings = settings
        self.client = httpx.AsyncClient(timeout=settings.ai_request_timeout_seconds)
        self._credentials = None
        self._cached_token: str | None = None
        self._token_expires_at: float = 0.0

    async def _get_auth_headers_and_params(
        self, force_refresh: bool = False
    ) -> tuple[dict[str, str], dict[str, str] | None]:
        """Devuelve cabeceras y parámetros de autenticación (API Key o Bearer Token)."""
        api_key = (self.settings.gemini_api_key or "").strip()
        if api_key:
            return {"x-goog-api-key": api_key}, {"key": api_key}

        token = await self._get_oauth_token(force_refresh=force_refresh)
        if not token:
            raise ProviderUnavailable(
                "Vertex AI is not configured: neither GEMINI_API_KEY nor Google Cloud credentials found"
            )
        return {"Authorization": f"Bearer {token}"}, None

    async def _get_oauth_token(self, force_refresh: bool = False) -> str | None:
        """Obtiene un token de acceso OAuth2 con caché en memoria."""
        now = time.monotonic()
        if not force_refresh and self._cached_token and now < self._token_expires_at:
            return self._cached_token

        token = None
        # Intento 1: En entornos de desarrollo con CLI gcloud instalado
        if shutil.which("gcloud"):
            token = await self._fetch_gcloud_token()

        # Intento 2: google.auth (ADC / Service Account / Cloud Run / GKE Metadata)
        if not token:
            token = await self._fetch_adc_token(force_refresh=force_refresh)

        if token:
            self._cached_token = token
            # Los tokens OAuth de GCP duran 3600s; cacheamos 2700s (45 minutos)
            self._token_expires_at = now + 2700.0

        return token

    async def _fetch_gcloud_token(self) -> str | None:
        """Obtiene el token de la sesión activa de gcloud auth login."""
        try:
            def _run() -> str:
                result = subprocess.run(
                    ["gcloud", "auth", "print-access-token"],
                    check=True,
                    capture_output=True,
                    text=True,
                )
                return result.stdout.strip()

            return await asyncio.to_thread(_run)
        except Exception:
            return None

    async def _fetch_adc_token(self, force_refresh: bool = False) -> str | None:
        """Obtiene el token desde Application Default Credentials o Service Account."""
        try:
            import google.auth
            from google.auth.transport.requests import Request

            if self._credentials is None:
                self._credentials, _ = google.auth.default(
                    scopes=["https://www.googleapis.com/auth/cloud-platform"]
                )

            if force_refresh or not self._credentials.valid:
                await asyncio.to_thread(self._credentials.refresh, Request())

            return self._credentials.token
        except Exception:
            return None

    def _resolve_project_id(self) -> str:
        """Determina el proyecto de GCP a partir de configuración, gcloud o credenciales."""
        project_id = (self.settings.gcp_project_id or "").strip()
        if project_id:
            return project_id

        # Fallback a gcloud config si está disponible
        if shutil.which("gcloud"):
            try:
                res = subprocess.run(
                    ["gcloud", "config", "get-value", "project"],
                    check=True,
                    capture_output=True,
                    text=True,
                )
                detected = res.stdout.strip()
                if detected and detected != "(unset)":
                    return detected
            except Exception:
                pass

        if self._credentials:
            quota_project = getattr(self._credentials, "quota_project_id", None)
            if quota_project:
                return quota_project
            project = getattr(self._credentials, "project_id", None)
            if project:
                return project

        raise ProviderUnavailable("Vertex AI is not configured: GCP_PROJECT_ID is required")

    def _resolve_model(self, requested_model: str | None) -> str:
        """Resuelve el nombre canónico del modelo contra la lista blanca soportada."""
        if not requested_model:
            default = (self.settings.gemini_model or "").strip().lower()
            return SUPPORTED_MODELS.get(default, "gemini-3.8-flash")
        cleaned = requested_model.strip().lower()
        resolved = SUPPORTED_MODELS.get(cleaned)
        if resolved is None:
            raise ProviderUnavailable("Requested model is not supported")
        return resolved

    async def generate(
        self,
        system_instruction: str,
        messages: list[ChatMessage],
        editing: bool = False,
        model: str | None = None,
        attachments: list | None = None,
    ) -> ChatResponse:
        """Envía el turno normalizado y devuelve solo el texto seguro de la respuesta."""
        auth_headers, auth_params = await self._get_auth_headers_and_params()
        project_id = self._resolve_project_id()
        target_model = self._resolve_model(model)

        location = self.settings.gcp_location
        host = "aiplatform.googleapis.com" if location == "global" else f"{location}-aiplatform.googleapis.com"
        endpoint = (
            f"https://{host}/v1beta1/projects/"
            f"{project_id}/locations/{location}/publishers/google/"
            f"models/{target_model}:generateContent"
        )
        contents = [
            {
                "role": "model" if message.role in {"assistant", "model"} else "user",
                "parts": [{"text": message.content}],
            }
            for message in messages
        ]
        for attachment in attachments or []:
            if attachment.mimeType != 'text/plain':
                contents[-1]['parts'].append({'inlineData': {'mimeType': attachment.mimeType, 'data': attachment.data}})
            else:
                contents[-1]['parts'].append({'text': f"Archivo adjunto: {attachment.name}\n{attachment.text}"})
        # Gemini 4 REST foreground calls can continue past the 32,768-token
        # segment boundary when maxOutputTokens is higher and the continuation
        # token is passed back with the original request. Earlier model families
        # retain the direct-call limit.
        supports_long_decode = target_model.startswith("gemini-4-")
        is_image_generation = target_model in IMAGE_GENERATION_MODELS and not editing
        max_output_tokens = (
            self.settings.ai_max_output_tokens
            if supports_long_decode
            else min(self.settings.ai_max_output_tokens, 8_192 if is_image_generation else 32_768)
        )
        generation = {
            "temperature": 0.7,
            "topP": 0.95,
            "maxOutputTokens": max_output_tokens,
        }
        if is_image_generation:
            generation["responseModalities"] = ["TEXT", "IMAGE"]
        if editing:
            from app.edits import EDIT_SCHEMA
            max_output_tokens = (
                self.settings.ai_edit_max_output_tokens
                if supports_long_decode
                else min(self.settings.ai_edit_max_output_tokens, 32_768)
            )
            generation.update({"temperature": 0.2, "maxOutputTokens": max_output_tokens,
                               "responseMimeType": "application/json", "responseSchema": EDIT_SCHEMA})

        post_headers = {"Content-Type": "application/json", **auth_headers}
        request_payload = {
            "systemInstruction": {"parts": [{"text": system_instruction}]},
            "contents": contents,
            "generationConfig": generation,
        }
        post_kwargs: dict = {
            "headers": post_headers,
            "json": request_payload,
        }
        if auth_params:
            post_kwargs["params"] = auth_params

        try:
            output_parts: list[str] = []
            output_images: list[GeneratedImage] = []
            continuation_token: str | None = None
            max_segments = max(1, (max_output_tokens + 32_767) // 32_768)
            for segment in range(max_segments):
                segment_payload = dict(request_payload)
                if continuation_token:
                    segment_payload["continuationToken"] = continuation_token
                post_kwargs["json"] = segment_payload
                response = await self.client.post(endpoint, **post_kwargs)
                if response.status_code == 401 and not (self.settings.gemini_api_key or "").strip():
                    # Reintento con token refrescado si expiró
                    self._cached_token = None
                    self._credentials = None
                    auth_headers, _ = await self._get_auth_headers_and_params(force_refresh=True)
                    post_kwargs["headers"] = {"Content-Type": "application/json", **auth_headers}
                    response = await self.client.post(endpoint, **post_kwargs)

                response.raise_for_status()
                payload = response.json()
                candidate = payload["candidates"][0]
                finish = candidate.get("finishReason")
                if finish == "CONTINUATION" and supports_long_decode:
                    output_parts.extend(
                        part.get("text", "") for part in candidate.get("content", {}).get("parts", [])
                        if not part.get("thought")
                    )
                    continuation_token = candidate.get("continuationToken")
                    if not continuation_token:
                        raise ProviderUnavailable("Vertex continuation token missing")
                    if segment + 1 >= max_segments:
                        break
                    continue
                if finish and finish != "STOP":
                    # Nunca devolver una salida incompleta (sobre todo una edición).
                    reason = finish if finish in {"MAX_TOKENS", "SAFETY", "RECITATION", "IMAGE_SAFETY", "IMAGE_RECITATION"} else "OTHER"
                    if editing and reason == "MAX_TOKENS":
                        from app.edits import InvalidEditResponse
                        raise InvalidEditResponse("Vertex output reached configured token budget (MAX_TOKENS)")
                    raise ProviderUnavailable(f"Vertex generation stopped ({reason})")
                for part in candidate["content"]["parts"]:
                    if part.get("thought"):
                        continue
                    if "text" in part:
                        output_parts.append(part.get("text", ""))
                    inline = part.get("inlineData")
                    if (
                        isinstance(inline, dict)
                        and inline.get("mimeType") in GENERATED_IMAGE_MIMES
                        and inline.get("data")
                        and len(output_images) < 4
                    ):
                        output_images.append(
                            GeneratedImage(mimeType=inline["mimeType"], data=inline["data"])
                        )
                continuation_token = None
                break
            if continuation_token:
                reason = "Vertex long decode reached configured token budget"
                if editing:
                    from app.edits import InvalidEditResponse
                    raise InvalidEditResponse(reason)
                raise ProviderUnavailable(reason)
            reply = "".join(output_parts).strip()
            if not reply and output_images:
                reply = "Imagen generada."
            if not reply:
                raise ValueError("empty provider reply")
        except httpx.HTTPStatusError as exc:
            raise ProviderUnavailable(f"Vertex HTTP {exc.response.status_code}") from None
        except httpx.TimeoutException:
            raise ProviderUnavailable("Vertex request timed out") from None
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
            raise ProviderUnavailable("Vertex AI request failed") from exc
        return ChatResponse(
            reply=reply,
            model=target_model,
            timestamp=datetime.now(timezone.utc).isoformat(),
            images=output_images,
        )

    async def close(self) -> None:
        """Libera conexiones HTTP durante la detención de Uvicorn."""
        await self.client.aclose()
