"""Configuración leída de variables de entorno (o del .env de la raíz del repo)."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

RAIZ_REPO = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=RAIZ_REPO / ".env", extra="ignore")

    db_host: str = "localhost"
    db_port: int = 5432
    db_name: str = "bogota_vial"
    db_user: str = "postgres"
    db_password: str = ""

    # Orígenes permitidos para el frontend (separados por coma)
    cors_origins: str = "http://localhost:5173,http://localhost:3000"

    # Chatbot: cualquier API compatible con OpenAI (por defecto Groq, plan gratuito).
    # Sin llm_api_key el chat responde 503 y el resto de la app funciona igual.
    llm_base_url: str = "https://api.groq.com/openai/v1"
    llm_api_key: str = ""
    llm_model: str = "qwen/qwen3.8-27b"
    # Esfuerzo de razonamiento, solo para modelos que lo admiten (p. ej. gpt-oss: "low").
    # Vacío = no se envía.
    llm_reasoning_effort: str = ""

    @property
    def dsn(self) -> str:
        return (
            f"host={self.db_host} port={self.db_port} dbname={self.db_name} "
            f"user={self.db_user} password={self.db_password}"
        )


settings = Settings()
