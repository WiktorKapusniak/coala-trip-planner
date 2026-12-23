import asyncio
from types import SimpleNamespace

import pytest
from mcp.shared.exceptions import ConnectionClosedError

from app.search.providers import mcp_tools
from app.search.providers.base import ProviderError
from app.search.providers.mcp_tools import McpToolCaller


class FakeClient:
    """Stands in for the client of the MCP library and counts the connections."""

    opened = closed = 0
    failures: list[Exception] = []

    def __init__(self, url: str, **options) -> None:
        pass

    async def __aenter__(self):
        FakeClient.opened += 1
        return self

    async def __aexit__(self, *_) -> None:
        FakeClient.closed += 1

    async def call_tool(self, tool, arguments):
        await asyncio.sleep(0)
        if self.failures:
            raise self.failures.pop()
        return SimpleNamespace(is_error=False, structured_content=arguments, content=[])


@pytest.fixture(autouse=True)
def client(monkeypatch):
    FakeClient.opened = FakeClient.closed = 0
    FakeClient.failures = []
    monkeypatch.setattr(mcp_tools, "Client", FakeClient)


def lost() -> ConnectionClosedError:
    return ConnectionClosedError(code=-32000, message="Connection closed")


async def test_all_calls_share_one_connection():
    async with McpToolCaller("https://x", 1) as call:
        answers = await asyncio.gather(*(call("tool", {"n": n}) for n in range(5)))
        assert answers == [{"n": n} for n in range(5)]
        await call("tool", {})
        assert (FakeClient.opened, FakeClient.closed) == (1, 0)
    assert FakeClient.closed == 1


async def test_a_lost_connection_is_opened_again():
    async with McpToolCaller("https://x", 1) as call:
        await call("tool", {})
        FakeClient.failures = [lost()]
        assert await call("tool", {"n": 1}) == {"n": 1}
        assert FakeClient.opened == 2


async def test_a_dead_server_is_a_source_error_and_later_works_again():
    async with McpToolCaller("https://x", 1) as call:
        FakeClient.failures = [lost(), lost()]
        with pytest.raises(ProviderError):
            await call("tool", {})
        assert await call("tool", {"n": 1}) == {"n": 1}


async def test_a_search_that_gives_up_does_not_close_the_connection():
    async with McpToolCaller("https://x", 1) as call:
        impatient = asyncio.create_task(call("tool", {}))
        await asyncio.sleep(0)
        impatient.cancel()
        assert await call("tool", {"n": 1}) == {"n": 1}
        assert FakeClient.opened == 1
