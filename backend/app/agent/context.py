"""What every tool gets besides the arguments from the model, and how it answers."""

import uuid
from dataclasses import dataclass
from typing import Any

from langchain.tools import ToolRuntime
from langchain_core.messages import ToolMessage
from langgraph.types import Command
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent.state import CoalaState
from app.search.engine import SearchEngine
from app.search.providers.openfootball import Fixtures


@dataclass(frozen=True)
class AgentContext:
    """Things the tools need and the model never sees."""

    engine: SearchEngine
    fixtures: Fixtures
    sessions: async_sessionmaker[AsyncSession]
    conversation_id: uuid.UUID
    user_key: str


Runtime = ToolRuntime[AgentContext, CoalaState]


def answer(runtime: Runtime, text: str, artifact: Any = None, **update: Any) -> Command:
    """Text for the model. `artifact` is for the screen only, `update` changes the saved state."""
    message = ToolMessage(text, tool_call_id=runtime.tool_call_id, artifact=artifact)
    return Command(update={"messages": [message], **update})
