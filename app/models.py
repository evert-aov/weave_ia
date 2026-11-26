"""Contratos HTTP validados para el puente interno de Weave."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Contract(BaseModel):
    """No permite campos silenciosamente ignorados en la frontera del servicio."""

    model_config = ConfigDict(extra="forbid")


class ChatMessage(Contract):
    """Una intervención previa, ya autorizada por el backend principal."""

    role: Literal["user", "assistant", "model"]
    content: str = Field(min_length=1, max_length=12_000)

    @field_validator("content", mode="before")
    @classmethod
    def bound_history_turn(cls, value: object) -> object:
        """Una respuesta anterior extensa no debe bloquear el siguiente turno."""
        return value[:12_000] if isinstance(value, str) else value


class DocumentContext(Contract):
    """Extracto legible del documento activo, no el documento persistido completo."""

    title: str | None = Field(default=None, max_length=500)
    docType: str | None = Field(default=None, max_length=100)
    content: str | None = Field(default=None, max_length=1_500_000)

    @field_validator("content", mode="before")
    @classmethod
    def bound_document_excerpt(cls, value: object) -> object:
        """Recorta el documento antes de validarlo; Angular puede enviar su texto completo."""
        return value[:1_500_000] if isinstance(value, str) else value


class EditTarget(Contract):
    """Unidad textual editable expuesta por el editor, nunca contenido binario."""

    id: str = Field(min_length=1, max_length=200)
    text: str = Field(max_length=100_000)


class DocumentEdit(Contract):
    """Reemplazo exacto; before vacío agrega texto al final del destino."""

    target: str = Field(min_length=1, max_length=200)
    before: str = Field(max_length=100_000)
    after: str = Field(max_length=100_000)


class EditResult(Contract):
    reply: str = Field(min_length=1, max_length=50_000)
    edits: list[DocumentEdit] = Field(default_factory=list, max_length=100)


def _is_mp3_or_mpeg(value: bytes) -> bool:
    """Comprueba cabecera ID3v2 o sincronía de trama MPEG."""
    return value.startswith(b"ID3") or (len(value) >= 2 and value[0] == 0xFF and (value[1] & 0xE0) == 0xE0)


def _is_aac(value: bytes) -> bool:
    """Comprueba cabecera ADTS o ADIF de audio AAC."""
    return value.startswith(b"ADIF") or (len(value) >= 2 and value[0] == 0xFF and (value[1] & 0xF6) == 0xF0)


def _has_valid_binary_signature(mime_type: str, value: bytes) -> bool:
    """Verifica que los bytes decodificados coincidan con el formato binario declarado."""
    signatures = {
        "application/pdf": value.startswith(b"%PDF-"),
        "image/png": value.startswith(b"\x89PNG\r\n\x1a\n"),
        "image/jpeg": value.startswith(b"\xff\xd8\xff"),
        "image/gif": value.startswith((b"GIF87a", b"GIF89a")),
        "image/webp": value.startswith(b"RIFF") and value[8:12] == b"WEBP",
        "audio/wav": value.startswith(b"RIFF") and value[8:12] == b"WAVE",
        "audio/mp3": _is_mp3_or_mpeg(value),
        "audio/mpeg": _is_mp3_or_mpeg(value),
        "audio/ogg": value.startswith(b"OggS"),
        "audio/aac": _is_aac(value),
        "audio/flac": value.startswith(b"fLaC"),
        "audio/webm": value.startswith(b"\x1a\x45\xdf\xa3"),
        "audio/mp4": len(value) >= 12 and value[4:8] == b"ftyp",
    }
    return signatures.get(mime_type, False)


class AiAttachment(Contract):
    """Adjunto textual o binario en Base64 enviado junto al turno actual."""

    name: str = Field(min_length=1, max_length=255)
    mimeType: Literal[
        "text/plain",
        "application/pdf",
        "image/png",
        "image/jpeg",
        "image/webp",
        "image/gif",
        "audio/wav",
        "audio/mp3",
        "audio/mpeg",
        "audio/ogg",
        "audio/aac",
        "audio/flac",
        "audio/webm",
        "audio/mp4",
    ]
    text: str | None = Field(default=None, max_length=800_000)
    data: str | None = Field(default=None, max_length=5_600_000)

    @model_validator(mode="after")
    def valid_content(self):
        if self.mimeType != "text/plain":
            import base64

            if not self.data or self.text is not None:
                raise ValueError("Binary attachment data required")
            try:
                value = base64.b64decode(self.data, validate=True)
            except Exception as exc:
                raise ValueError("Invalid attachment encoding") from exc
            if len(value) > 4 * 1024 * 1024 or not _has_valid_binary_signature(self.mimeType, value):
                raise ValueError("Invalid binary attachment")
        elif not self.text or self.data is not None:
            raise ValueError("Text attachment required")
        return self


class ChatRequest(Contract):
    """Solicitud que NestJS envía después de autenticar al usuario."""

    attachments: list[AiAttachment] = Field(default_factory=list, max_length=10)
    message: str = Field(min_length=1, max_length=250_000)
    history: list[ChatMessage] = Field(default_factory=list, max_length=50)
    documentContext: DocumentContext | None = None
    includeDocumentContext: bool = True
    persistHistory: bool = False
    conversationId: str = Field(default="default", pattern=r"^(default|[a-f0-9-]{36})$")
    model: str | None = Field(default=None, max_length=50)
    editTargets: list[EditTarget] = Field(default_factory=list, max_length=10_000)

    @field_validator("editTargets")
    @classmethod
    def bound_edit_targets(cls, targets):
        if sum(len(item.text) + len(item.id) for item in targets) > 1_500_000:
            raise ValueError("edit context exceeds budget")
        if len({item.id for item in targets}) != len(targets):
            raise ValueError("duplicate edit targets")
        return targets


    @field_validator("message")
    @classmethod
    def message_must_not_be_blank(cls, value: str) -> str:
        """Evita gastar una solicitud de proveedor en contenido sin significado."""
        if not value.strip():
            raise ValueError("message must not be blank")
        return value

    @model_validator(mode="after")
    def document_context_requires_opt_in(self):
        """Evita enviar por accidente el extracto cuando el usuario lo desactivó."""
        if sum(len(a.data or a.text or '') for a in self.attachments) > 32 * 1024 * 1024:
            raise ValueError('Attachments exceed budget')
        if sum(len(a.text or '') for a in self.attachments) > 2_400_000:
            raise ValueError('Attachment text exceeds context budget')
        if not self.includeDocumentContext:
            self.documentContext = None
            self.editTargets = []
        return self


class GeneratedImage(Contract):
    """Imagen generada por el proveedor devuelta en Base64 al cliente."""

    mimeType: Literal["image/png", "image/jpeg", "image/webp"]
    data: str = Field(min_length=1, max_length=12_000_000)


class StoredChatMessage(Contract):
    """Mensaje completo persistido; el presupuesto del prompt no recorta su contenido visible."""

    id: str
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1)
    timestamp: str
    error: bool = False
    images: list[GeneratedImage] = Field(default_factory=list, max_length=4)


class HistoryPage(Contract):
    """Página del historial del usuario, ordenada de antiguo a reciente."""

    messages: list[StoredChatMessage]
    hasMore: bool = False
    nextBefore: int | None = None


class ChatResponse(Contract):
    """Respuesta estable que NestJS retransmite al cliente web."""

    reply: str = Field(min_length=1)
    model: str
    provider: Literal["vertex"] = "vertex"
    timestamp: str
    userMessage: StoredChatMessage | None = None
    assistantMessage: StoredChatMessage | None = None
    edits: list[DocumentEdit] = Field(default_factory=list, max_length=100)
    images: list[GeneratedImage] = Field(default_factory=list, max_length=4)


class ConversationTitle(Contract):
    title: str = Field(default="Nuevo chat", min_length=1, max_length=100)

    @field_validator("title")
    @classmethod
    def non_blank(cls, value):
        if not value.strip():
            raise ValueError("blank title")
        return value.strip()


class ConversationSummary(Contract):
    id: str
    title: str
    updatedAt: str
