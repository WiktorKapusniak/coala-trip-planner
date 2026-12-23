from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Values come from environment variables or a local .env file, never from the code."""

    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"), extra="ignore", env_ignore_empty=True
    )

    database_url: str = "postgresql+psycopg://coala:coala@localhost:5433/coala"
    kiwi_mcp_url: str = "https://mcp.kiwi.com"
    trivago_mcp_url: str = "https://mcp.trivago.com/mcp"
    # Without a key the second flight source is simply switched off.
    serpapi_api_key: str | None = None
    provider_timeout_seconds: float = 45

    # "provider:model". Left empty, the first provider with a key is used at its cheapest model.
    ai_model: str | None = None
    ai_effort: str | None = None
    anthropic_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    google_api_key: SecretStr | None = None

    # Safety limits. The first two are in USD and start again every month.
    monthly_limit_usd: float = Field(20, ge=0)
    monthly_limit_per_user_usd: float = Field(3, ge=0)
    max_steps: int = Field(20, ge=1, description="Model calls allowed for one user message")
    max_context_tokens: int = Field(90_000, ge=5_000)
    max_answer_tokens: int = Field(12_000, ge=500)


settings = Settings()
