"""Puts the agent together: a model, tools, limits and a memory in the database."""

from typing import Any

from langchain.agents import create_agent
from langchain.agents.middleware import AgentMiddleware
from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph.state import CompiledStateGraph

from app.agent.context import AgentContext
from app.agent.guard import Guard
from app.agent.prompt import SYSTEM_PROMPT
from app.agent.state import CoalaState
from app.agent.tools import TOOLS
from app.config import Settings


def build_agent(
    model: BaseChatModel, model_name: str, config: Settings, memory: BaseCheckpointSaver
) -> CompiledStateGraph[Any, AgentContext, Any, Any]:
    """The loop is: ask the model, run the tool it chose, show it the result, ask again."""
    middleware: list[AgentMiddleware] = [Guard(model_name, config)]
    if model_name.startswith("anthropic:"):
        # Only here, because loading it takes 0.7 s of computing and 50 MB. The free server has a
        # tenth of a processor, so for the other models that is 7 seconds of waking up for nothing.
        from langchain_anthropic.middleware import AnthropicPromptCachingMiddleware

        # Marks the repeated beginning of the conversation as cached.
        middleware.append(AnthropicPromptCachingMiddleware(unsupported_model_behavior="ignore"))
    return create_agent(
        model,
        tools=TOOLS,
        system_prompt=SYSTEM_PROMPT,
        middleware=middleware,
        state_schema=CoalaState,
        context_schema=AgentContext,
        checkpointer=memory,
    )
