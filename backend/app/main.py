from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.agent.chat import ChatService
from app.agent.graph import build_agent
from app.agent.memory import open_memory
from app.agent.model import build_model, choose_model
from app.api import chat, export, login, photos, profile, search
from app.auth import get_login
from app.config import Settings, settings
from app.db import SessionFactory
from app.logs import set_up_logs
from app.photos.chosen import ChosenPhotos
from app.photos.commons import CommonsPhotos
from app.photos.finder import PhotoFinder
from app.photos.schemas import PhotoSource
from app.photos.unsplash import UnsplashPhotos
from app.search.engine import SearchEngine
from app.search.places import PlaceResolver
from app.search.providers.base import PlaceError, ProviderError
from app.search.providers.beaches import Beaches
from app.search.providers.campsites import Campsites
from app.search.providers.car_rental_brain import CarRentalBrain
from app.search.providers.ferryhopper import Ferries
from app.search.providers.google_ways import GoogleWays
from app.search.providers.kiwi import KiwiFlights
from app.search.providers.mcp_tools import McpToolCaller
from app.search.providers.nbp import Rates
from app.search.providers.openfootball import Fixtures
from app.search.providers.openvan import OpenVan
from app.search.providers.serpapi import SerpApiFlights
from app.search.providers.sights import Sights
from app.search.providers.skiplagged import SkiplaggedFlights
from app.search.providers.tourradar import TourRadarTours
from app.search.providers.trivago import TrivagoStays
from app.search.providers.viator import ViatorTours
from app.search.providers.virail import Virail
from app.search.rides import RideSearch
from app.search.roads import RoadSearch
from app.search.tours import TourSearch


@asynccontextmanager
async def open_engine(config: Settings, client: httpx.AsyncClient) -> AsyncIterator[SearchEngine]:
    timeout = config.provider_timeout_seconds
    key = config.serpapi_api_key
    google = SerpApiFlights(client, key) if key else None
    places, rates = PlaceResolver(client), Rates(client)
    roads = OpenVan(client) if config.use_openvan else None
    async with (
        McpToolCaller(config.kiwi_mcp_url, timeout) as kiwi,
        McpToolCaller(config.trivago_mcp_url, timeout) as trivago,
        McpToolCaller(config.skiplagged_mcp_url, timeout) as skiplagged,
        McpToolCaller(config.viator_mcp_url, timeout) as viator,
        McpToolCaller(config.tourradar_mcp_url, timeout) as tourradar,
        McpToolCaller(config.virail_mcp_url, timeout) as virail,
        McpToolCaller(config.ferryhopper_mcp_url, timeout) as ferryhopper,
        McpToolCaller(config.car_rental_brain_mcp_url, timeout) as cars,
        McpToolCaller(config.campsites_mcp_url, timeout) as camping,
    ):
        flights = KiwiFlights(kiwi)
        yield SearchEngine(
            places=places,
            kiwi=flights,
            trivago=TrivagoStays(trivago),
            google=google,
            skiplagged=SkiplaggedFlights(skiplagged) if config.use_skiplagged else None,
            beaches=Beaches(client),
            sights=Sights(client),
            tours=TourSearch(places, ViatorTours(viator), TourRadarTours(tourradar, rates)),
            rides=RideSearch(
                places,
                flights,
                GoogleWays(client, key, SessionFactory) if key else None,
                Virail(virail, rates) if config.use_virail else None,
                Ferries(ferryhopper, rates) if config.use_ferryhopper else None,
                roads,
            ),
            roads=RoadSearch(places, roads, rates) if roads else None,
            hire=CarRentalBrain(cars) if config.use_car_rental_brain else None,
            campsites=Campsites(client, rates, camping if config.use_buscatucamping else None),
        )


def photo_sources(config: Settings, client: httpx.AsyncClient) -> list[PhotoSource]:
    key = config.unsplash_access_key
    best = [UnsplashPhotos(client, key.get_secret_value())] if key else []
    return [ChosenPhotos(), *best, CommonsPhotos(client)]


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    get_login()  # stops here when nobody decided how people log in
    async with (
        httpx.AsyncClient(timeout=settings.provider_timeout_seconds) as client,
        open_engine(settings, client) as engine,
    ):
        model_name = choose_model(settings)
        async with open_memory(settings.database_url) as memory:
            agent = build_agent(build_model(model_name, settings), model_name, settings, memory)
            app.state.search_engine = engine
            app.state.photos = PhotoFinder(
                PlaceResolver(client), photo_sources(settings, client), SessionFactory
            )
            app.state.model_name = model_name
            app.state.chat = ChatService(agent, engine, Fixtures(client), SessionFactory)
            yield
            await app.state.chat.close()


def allow_website(app: FastAPI, origins: Iterable[str]) -> None:
    """Lets pages from these addresses ask this server from a browser. No cookies are used: the
    login goes in a header, which another page does not have."""
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(origins),
        allow_methods=["GET", "POST", "PUT", "PATCH"],
        allow_headers=["Authorization", "Content-Type"],
        expose_headers=["Content-Disposition"],  # the name of the PDF
        max_age=7200,  # the longest Chrome remembers, so it does not ask before every question
    )


set_up_logs()
app = FastAPI(title="Coala API", lifespan=lifespan)
allow_website(app, settings.website_origins)
app.include_router(login.router)
app.include_router(search.router)
app.include_router(chat.router)
app.include_router(export.router)
app.include_router(photos.router)
app.include_router(profile.router)


@app.exception_handler(ProviderError)
async def source_failed(_: Request, error: ProviderError) -> JSONResponse:
    status = 422 if isinstance(error, PlaceError) else 502
    return JSONResponse(status_code=status, content={"detail": str(error)})


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
