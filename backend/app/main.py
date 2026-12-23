from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api.search import router
from app.config import Settings, settings
from app.search.engine import SearchEngine
from app.search.places import PlaceResolver
from app.search.providers.base import PlaceError, ProviderError
from app.search.providers.kiwi import KiwiFlights
from app.search.providers.mcp_tools import McpToolCaller
from app.search.providers.serpapi import SerpApiFlights
from app.search.providers.trivago import TrivagoStays


def build_engine(config: Settings, client: httpx.AsyncClient) -> SearchEngine:
    timeout = config.provider_timeout_seconds
    google = SerpApiFlights(client, config.serpapi_api_key) if config.serpapi_api_key else None
    return SearchEngine(
        places=PlaceResolver(client),
        kiwi=KiwiFlights(McpToolCaller(config.kiwi_mcp_url, timeout)),
        trivago=TrivagoStays(McpToolCaller(config.trivago_mcp_url, timeout)),
        google=google,
    )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    async with httpx.AsyncClient(timeout=settings.provider_timeout_seconds) as client:
        app.state.search_engine = build_engine(settings, client)
        yield


app = FastAPI(title="Coala API", lifespan=lifespan)
app.include_router(router)


@app.exception_handler(ProviderError)
async def source_failed(_: Request, error: ProviderError) -> JSONResponse:
    status = 422 if isinstance(error, PlaceError) else 502
    return JSONResponse(status_code=status, content={"detail": str(error)})


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
