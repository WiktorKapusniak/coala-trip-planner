"""What each model costs and how much has been spent this month."""

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from langchain_core.messages.ai import UsageMetadata
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ModelCall

MILLION = 1_000_000
STAND_IN = "stand-in"


@dataclass(frozen=True)
class Price:
    """USD for a million tokens."""

    input: float
    output: float
    cache_read: float
    cache_write: float
    # Some models charge more for the whole question once it is longer than this.
    long_from: int | None = None
    long_factor: float = 1


# Checked on 2026-12-23. Gemini is counted at the paid price even on the free tier.
# https://platform.claude.com/docs/en/about-claude/pricing
# https://developers.openai.com/api/docs/pricing
# https://aistudio.google.com/docs/pricing
PRICES = {
    STAND_IN: Price(0, 0, 0, 0),
    "anthropic:claude-haiku-5-5": Price(0.10, 0.50, 0.01, 0.125, 100_000, 5),
    "anthropic:claude-sonnet-5-6": Price(2, 10, 0.10, 2.50),
    "anthropic:claude-opus-5-6": Price(4, 20, 0.20, 5),
    "openai:gpt-6-luna": Price(0.10, 0.50, 0.01, 0.125, 272_000, 2),
    "openai:gpt-6.1-terra": Price(1, 5, 0.05, 1.25, 272_000, 2),
    "openai:gpt-6.2-sol": Price(2, 10, 0.10, 2.50, 272_000, 2),
    "google_genai:gemini-3.5-flash-lite": Price(0.30, 2.50, 0.03, 0.30),
    # The price from January 2027, twice the one before.
    "google_genai:gemini-3.8-flash": Price(1.50, 7.50, 0.15, 1.50),
}


def cost_usd(model: str, usage: UsageMetadata) -> Decimal:
    price = PRICES[model]
    details = usage.get("input_token_details") or {}
    read = details.get("cache_read") or 0
    written = cache_written(usage)
    plain = usage["input_tokens"] - read - written
    total = (
        plain * price.input
        + read * price.cache_read
        + written * price.cache_write
        + usage["output_tokens"] * price.output
    )
    if price.long_from and usage["input_tokens"] > price.long_from:
        total *= price.long_factor
    return Decimal(str(total / MILLION))


def cache_written(usage: UsageMetadata) -> int:
    details = usage.get("input_token_details") or {}
    names = ("cache_creation", "ephemeral_5m_input_tokens", "ephemeral_1h_input_tokens")
    return sum(details.get(name) or 0 for name in names)


async def spent_this_month(session: AsyncSession, user_key: str | None = None) -> Decimal:
    start = datetime.now(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    query = select(func.coalesce(func.sum(ModelCall.cost_usd), 0)).where(
        ModelCall.created_at >= start
    )
    if user_key is not None:
        query = query.where(ModelCall.user_key == user_key)
    return Decimal(await session.scalar(query))
