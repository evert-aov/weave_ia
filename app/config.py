"""Configuración del servicio, aislada de la aplicación NestJS."""

from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Lee únicamente el archivo ``ia/.env`` y el entorno del proceso."""

    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[1] / ".env",
        extra="ignore",
        case_sensitive=False,
    )

    ai_service_token: str = ""
    gemini_api_key: str = ""
    gcp_project_id: str = ""
    gcp_location: str = "global"
    gemini_model: str = "gemini-3.8-flash"
    ai_request_timeout_seconds: int = Field(default=300, ge=5, le=300)
    ai_max_history_messages: int = Field(default=30, ge=1, le=50)
    ai_max_history_chars: int = Field(default=60_000, ge=1_000, le=300_000)
    ai_max_document_chars: int = Field(default=1_500_000, ge=1_000, le=1_500_000)
    ai_max_output_tokens: int = Field(default=8_192, ge=512, le=1_048_576)
    ai_edit_max_output_tokens: int = Field(default=131_072, ge=1_024, le=1_048_576)
    mongodb_uri: SecretStr = SecretStr("mongodb://127.0.0.1:27017/weave_db")
    mongodb_timeout_ms: int = Field(default=5_000, ge=100, le=30_000)

    @property
    def service_token(self) -> str:
        """Exige una credencial interna independiente del JWT de usuarios."""
        token = self.ai_service_token.strip()
        if not token:
            raise ValueError("AI_SERVICE_TOKEN must be configured")
        return token
