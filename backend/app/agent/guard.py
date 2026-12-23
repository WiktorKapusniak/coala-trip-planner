"""Keeps the agent within its limits: steps, length of the conversation and money."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import (
    AgentMiddleware,
    ModelRequest,
    ModelResponse,
    ToolCallRequest,
    hook_config,
)
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage
from langgraph.runtime import Runtime
from langgraph.types import Command

from app.agent.context import AgentContext
from app.agent.costs import cache_written, cost_usd, spent_this_month
from app.agent.failures import is_temporary
from app.agent.model import PLAN_EFFORT
from app.agent.state import CoalaState
from app.config import Settings
from app.models import ModelCall

log = logging.getLogger(__name__)

TOO_MANY_STEPS = "Zatrzymałem się, bo to zadanie zajęło zbyt wiele kroków. Napisz, co dalej."
TOO_LONG = "Ta rozmowa jest już bardzo długa, a przez to droga. Zacznij nową podróż."
NO_MONEY = "Wspólny limit na AI w tym miesiącu się skończył. Wróć pierwszego dnia miesiąca."
NO_MONEY_FOR_USER = "Twój limit na AI w tym miesiącu się skończył. Wróć pierwszego dnia miesiąca."
NO_ANSWER = "Nie umiem na to odpowiedzieć. Spróbuj napisać to inaczej."
ASKING_AGAIN = "Model AI jest przeciążony, próbuję jeszcze raz"
# Seconds before the second, third and fourth attempt.
WAITS = (2, 6, 15)


class Guard(AgentMiddleware[CoalaState, AgentContext]):
    state_schema = CoalaState

    def __init__(self, model_name: str, config: Settings) -> None:
        super().__init__()
        self._model_name = model_name
        self._config = config

    @hook_config(can_jump_to=["end"])
    async def abefore_model(
        self, state: CoalaState, runtime: Runtime[AgentContext]
    ) -> dict[str, Any] | None:
        reason = self._over_length(state["messages"]) or await self._over_budget(runtime.context)
        if reason is None:
            return None
        return {"jump_to": "end", "messages": [AIMessage(reason)]}

    def _over_length(self, messages: list[AnyMessage]) -> str | None:
        steps = 0
        for message in reversed(messages):
            if isinstance(message, HumanMessage):
                break
            steps += isinstance(message, AIMessage)
        if steps >= self._config.max_steps:
            return TOO_MANY_STEPS
        sizes = [m.usage_metadata for m in messages if isinstance(m, AIMessage)]
        last = next((usage for usage in reversed(sizes) if usage), None)
        if last and last["total_tokens"] > self._config.max_context_tokens:
            return TOO_LONG
        return None

    async def _over_budget(self, context: AgentContext) -> str | None:
        async with context.sessions() as session:
            if await spent_this_month(session) >= self._config.monthly_limit_usd:
                return NO_MONEY
            spent = await spent_this_month(session, context.user_key)
        return NO_MONEY_FOR_USER if spent >= self._config.monthly_limit_per_user_usd else None

    async def awrap_model_call(
        self,
        request: ModelRequest[AgentContext],
        handler: Callable[[ModelRequest[AgentContext]], Awaitable[ModelResponse]],
    ) -> ModelResponse | AIMessage:
        # Tools build on each other's results, so they must run one after another.
        # Gemini has no such switch; awrap_tool_call covers it.
        if self._model_name.startswith(("anthropic:", "openai:")):
            settings = {**request.model_settings, "parallel_tool_calls": False}
            request = request.override(model_settings=settings)
        effort = PLAN_EFFORT.get(self._model_name.partition(":")[0])
        if effort and request.state.get("chosen") and not self._config.ai_effort:
            settings = {**request.model_settings, "reasoning_effort": effort}
            request = request.override(model_settings=settings)
        response = await self._ask(request, handler)
        answer = response.result[-1]
        if isinstance(answer, AIMessage):
            await self._record(answer, request.runtime.context)
            if not answer.tool_calls and not answer.text.strip():
                return AIMessage(NO_ANSWER, usage_metadata=answer.usage_metadata)
        return response

    async def _ask(
        self,
        request: ModelRequest[AgentContext],
        handler: Callable[[ModelRequest[AgentContext]], Awaitable[ModelResponse]],
    ) -> ModelResponse:
        """Asks again when the provider is overloaded, also when the answer broke off half way."""
        for seconds in WAITS:
            try:
                return await handler(request)
            except Exception as error:
                if not is_temporary(error):
                    raise
                log.warning("Model failed, next attempt in %s s: %r", seconds, error)
            # The screen also drops the unfinished answer when it gets a status.
            request.runtime.stream_writer({"status": ASKING_AGAIN})
            await asyncio.sleep(seconds)
        return await handler(request)

    async def _record(self, answer: AIMessage, context: AgentContext) -> None:
        usage = answer.usage_metadata
        if usage is None:
            # Without this number the limits would not work, so better to stop than to guess.
            raise RuntimeError(f"{self._model_name} did not report token usage")
        details = usage.get("input_token_details") or {}
        async with context.sessions() as session:
            session.add(
                ModelCall(
                    conversation_id=context.conversation_id,
                    user_key=context.user_key,
                    model=self._model_name,
                    input_tokens=usage["input_tokens"],
                    cache_read_tokens=details.get("cache_read") or 0,
                    cache_write_tokens=cache_written(usage),
                    output_tokens=usage["output_tokens"],
                    cost_usd=cost_usd(self._model_name, usage),
                )
            )
            await session.commit()

    async def awrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command]],
    ) -> ToolMessage | Command:
        call = request.tool_call
        asked = next(m for m in reversed(request.state["messages"]) if isinstance(m, AIMessage))
        if call["id"] != asked.tool_calls[0]["id"]:
            text = "Skipped: call one tool at a time and wait for its result."
            return ToolMessage(text, tool_call_id=call["id"])
        return await handler(request)
