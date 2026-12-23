from typing import Any

from mcp import Client

from app.search.providers.base import ProviderError


class McpToolCaller:
    """Calls one tool on a remote MCP server and returns only its structured data.

    Free text and images in the answer are dropped on purpose: Trivago, for example, puts
    instructions for the language model there.
    """

    def __init__(self, url: str, timeout_seconds: float) -> None:
        self._url = url
        self._timeout = timeout_seconds

    async def __call__(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        try:
            async with Client(self._url, read_timeout_seconds=self._timeout) as client:
                result = await client.call_tool(tool, arguments)
        except Exception as error:  # the SDK raises many unrelated types, also in groups
            raise ProviderError(
                f"{self._url} is not responding ({type(error).__name__})"
            ) from error
        if result.is_error:
            text = next((c.text for c in result.content if c.type == "text"), "no details")
            raise ProviderError(f"{tool} rejected the request: {text[:200]}")
        if not isinstance(result.structured_content, dict):
            raise ProviderError(f"{tool} returned no structured data")
        return result.structured_content
