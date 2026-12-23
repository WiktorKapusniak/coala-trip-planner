"""Chooses the language model. The rest of the app does not know which company it is from."""

from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel

from app.agent.costs import PRICES, STAND_IN
from app.agent.stand_in import StandInModel
from app.config import Settings

# Order matters: with several keys and no AI_MODEL, the first one wins.
CHEAPEST = {
    "anthropic": "anthropic:claude-haiku-5-5",
    "openai": "openai:gpt-6-luna",
    "google_genai": "google_genai:gemini-3.5-flash-lite",
}
# Without it OpenAI thinks at "medium": a whole conversation took 75 s instead of 32 s.
DEFAULT_EFFORT = {"openai": "low"}
PLAN_EFFORT = {"openai": "medium"}


def choose_model(config: Settings) -> str:
    keys = _keys(config)
    if not config.ai_model:
        return next((model for provider, model in CHEAPEST.items() if keys[provider]), STAND_IN)
    if config.ai_model not in PRICES:
        known = ", ".join(PRICES)
        # An unknown price would count as zero and switch the spending limits off.
        raise ValueError(f"AI_MODEL={config.ai_model} has no price in costs.py. Known: {known}")
    provider = config.ai_model.partition(":")[0]
    if config.ai_model != STAND_IN and not keys[provider]:
        raise ValueError(f"AI_MODEL={config.ai_model} needs an API key in the .env file")
    return config.ai_model


def build_model(name: str, config: Settings) -> BaseChatModel:
    if name == STAND_IN:
        return StandInModel()
    provider = name.partition(":")[0]
    options = {
        "api_key": _keys(config)[provider],
        "max_tokens": config.max_answer_tokens,
        "timeout": 90,
        # Only for the start of an answer. Guard repeats the ones broken in the middle.
        "max_retries": 2,
    }
    if effort := config.ai_effort or DEFAULT_EFFORT.get(provider):
        options["reasoning_effort"] = effort
    if provider == "openai":
        # The Responses API is the one that lets reasoning models use tools.
        options |= {"use_responses_api": True, "store": False}
    return init_chat_model(name, **options)


def _keys(config: Settings) -> dict[str, object]:
    return {
        "anthropic": config.anthropic_api_key,
        "openai": config.openai_api_key,
        "google_genai": config.google_api_key,
    }
