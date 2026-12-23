from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Values come from environment variables or a local .env file, never from the code."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://coala:coala@localhost:5432/coala"
    kiwi_mcp_url: str = "https://mcp.kiwi.com"
    trivago_mcp_url: str = "https://mcp.trivago.com/mcp"
    # Without a key the second flight source is simply switched off.
    serpapi_api_key: str | None = None
    provider_timeout_seconds: float = 45


settings = Settings()
