import asyncio
import logging
from typing import Any, Self

from mcp import Client
from mcp.shared.exceptions import ConnectionClosedError, SessionNotFoundError

from app.search.providers.base import ProviderError

log = logging.getLogger(__name__)


class McpToolCaller:
    """Calls tools on a remote MCP server and returns only their structured data.

    Free text and images in the answer are dropped on purpose: Trivago, for example, puts
    instructions for the language model there.

    One connection serves all calls. Opening one costs two to four more requests, so a new one
    for each call made every call 0.6-0.9 s longer.
    """

    def __init__(self, url: str, timeout_seconds: float) -> None:
        self._url = url
        self._timeout = timeout_seconds
        self._connection: _Connection | None = None

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        if self._connection:
            await self._connection.close()

    async def __call__(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        try:
            result = await self._ask(tool, arguments)
        except Exception as error:  # the SDK raises many unrelated types, also in groups
            raise ProviderError(f"{self._url} nie odpowiada ({type(error).__name__})") from error
        if result.is_error:
            text = next((c.text for c in result.content if c.type == "text"), "no details")
            raise ProviderError(f"{tool} odrzuca pytanie: {text[:200]}")
        if not isinstance(result.structured_content, dict):
            raise ProviderError(f"{tool} zwraca nieczytelną odpowiedź")
        return result.structured_content

    async def _ask(self, tool: str, arguments: dict[str, Any]) -> Any:
        connection = self._current()
        try:
            return await (await connection.client()).call_tool(tool, arguments)
        except (ConnectionClosedError, SessionNotFoundError) as error:
            # Servers forget quiet connections. Every tool here only reads, so asking twice is safe.
            log.info("%s closed the connection, opening a new one: %r", self._url, error)
            if self._connection is connection:
                self._connection = None
                connection.stop()
        return await (await self._current().client()).call_tool(tool, arguments)

    def _current(self) -> "_Connection":
        if self._connection is None or self._connection.closed:
            self._connection = _Connection(self._url, self._timeout)
        return self._connection


class _Connection:
    """Keeps a client open in its own task, because it must be closed by the task that opened it."""

    def __init__(self, url: str, timeout_seconds: float) -> None:
        self._ready: asyncio.Future[Client] = asyncio.get_running_loop().create_future()
        self._stop = asyncio.Event()
        self._task = asyncio.create_task(self._keep_open(url, timeout_seconds))

    @property
    def closed(self) -> bool:
        return self._stop.is_set() or self._task.done()

    async def client(self) -> Client:
        # Shielded: a search that gives up must not break the connection for the others.
        return await asyncio.shield(self._ready)

    def stop(self) -> None:
        self._stop.set()

    async def close(self) -> None:
        self.stop()
        await self._task

    async def _keep_open(self, url: str, timeout_seconds: float) -> None:
        try:
            async with Client(
                url, read_timeout_seconds=timeout_seconds, keep_open_on_network_error=True
            ) as client:
                self._ready.set_result(client)
                await self._stop.wait()
        except Exception as error:
            if self._ready.done():
                log.info("%s: the connection ended with %r", url, error)
            else:
                self._ready.set_exception(error)
