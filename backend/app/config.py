import re
from typing import Annotated, Self

import jwt
from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

ORIGIN = re.compile(r"https?://[^/\s*]+")


class Settings(BaseSettings):
    """Values come from environment variables or a local .env file, never from the code."""

    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"),
        extra="ignore",
        env_ignore_empty=True,
        # Otherwise a mistake in .env would print the keys in the log.
        hide_input_in_errors=True,
    )

    database_url: str = "postgresql+psycopg://coala:coala@localhost:5433/coala"

    # Addresses of the website when it is on another server than this API, separated with commas.
    # Only these pages may ask from a browser. Empty: the website passes the questions on itself.
    website_origins: Annotated[frozenset[str], NoDecode] = frozenset()

    # Login. Both Supabase values are public: the website sends them to every browser.
    supabase_url: str | None = None
    supabase_publishable_key: str | None = None
    # Separated with commas. Only these people can use the app, whoever has an account.
    invited_emails: Annotated[frozenset[str], NoDecode] = frozenset()
    # Everybody is the same person, without accounts. Only docker-compose.yml turns it on, so a
    # public server without Supabase refuses to start. Ignored when Supabase is set.
    local_without_login: bool = False

    kiwi_mcp_url: str = "https://mcp.kiwi.com"
    trivago_mcp_url: str = "https://mcp.trivago.com/mcp"
    viator_mcp_url: str = "https://exp-app-mcp.prod.ep.viator.com/mcp"
    tourradar_mcp_url: str = "https://ai.tourradar.com/mcp/v2/main"
    # Prices of direct flights. USE_SKIPLAGGED=false switches it off.
    use_skiplagged: bool = True
    skiplagged_mcp_url: str = "https://mcp.skiplagged.com/mcp"
    # Tickets for buses and ferries between the stops of a route. Each can be switched off, and the
    # rest still works.
    use_virail: bool = True
    virail_mcp_url: str = "https://virail.ai/mcp"
    use_ferryhopper: bool = True
    ferryhopper_mcp_url: str = "https://mcp.ferryhopper.com/mcp"
    # Kilometres, fuel and tolls of a trip by car. USE_OPENVAN=false switches it off.
    use_openvan: bool = True
    # Prices of hired cars. USE_CAR_RENTAL_BRAIN=false switches them off.
    use_car_rental_brain: bool = True
    car_rental_brain_mcp_url: str = "https://app.carrentalbrain.com/mcp"
    # Campsites for a camper. Without it they come from OpenStreetMap alone.
    use_buscatucamping: bool = True
    campsites_mcp_url: str = "https://www.buscatucamping.com/mcp-guia"
    # Without a key there are no second prices of flights and fewer trains between the stops.
    serpapi_api_key: str | None = None
    # Photos of places. Without a key they come from Wikimedia Commons.
    unsplash_access_key: SecretStr | None = None
    provider_timeout_seconds: float = 45

    # "provider:model". Left empty, the first provider with a key is used at its cheapest model.
    ai_model: str | None = None
    # How long the model thinks before it writes. Left empty, OpenAI gets "low" for the talk and
    # "medium" once a variant is chosen, because the plan of the days is worth the wait.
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

    @field_validator("database_url")
    @classmethod
    def _name_the_driver(cls, value: str) -> str:
        """Hosting companies give the address without the driver that this app uses."""
        return re.sub(r"^postgres(ql)?://", "postgresql+psycopg://", value)

    @field_validator("website_origins")
    @classmethod
    def _exact_origins(cls, value: frozenset[str]) -> frozenset[str]:
        # A browser compares the whole text, so an address with a slash at the end never matches.
        if wrong := [origin for origin in value if not ORIGIN.fullmatch(origin)]:
            raise ValueError(f"must look like https://coala.vercel.app, not {', '.join(wrong)}")
        return value

    @field_validator("invited_emails", "website_origins", mode="before")
    @classmethod
    def _split(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        return frozenset(filter(None, (part.strip().lower() for part in value.split(","))))

    @field_validator("supabase_url")
    @classmethod
    def _clean_url(cls, value: str | None) -> str | None:
        if value and not value.startswith(("https://", "http://localhost", "http://127.0.0.1")):
            raise ValueError("must start with https://")
        return value.rstrip("/") if value else None

    @field_validator("supabase_publishable_key")
    @classmethod
    def _only_a_public_key(cls, value: str | None) -> str | None:
        """The website shows this key to everyone, so a secret one must never get here."""
        if value is None or value.startswith("sb_publishable_"):
            return value
        try:
            role = jwt.decode(value, options={"verify_signature": False}).get("role")
        except jwt.PyJWTError:
            role = None
        if role != "anon":
            raise ValueError("must be the publishable key, which starts with sb_publishable_")
        return value

    @model_validator(mode="after")
    def _all_or_nothing(self) -> Self:
        if bool(self.supabase_url) != bool(self.supabase_publishable_key):
            raise ValueError("SUPABASE_URL and SUPABASE_PUBLISHABLE_KEY go together")
        if self.invited_emails and not self.supabase_url:
            raise ValueError("INVITED_EMAILS needs SUPABASE_URL")
        return self


settings = Settings()
