from typing import Any, Protocol


class ProviderError(Exception):
    """A source failed or answered with something we cannot trust."""


class PlaceError(ProviderError):
    """The user named a place we cannot use."""


class ToolCaller(Protocol):
    async def __call__(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]: ...
