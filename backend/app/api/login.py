from fastapi import APIRouter
from pydantic import BaseModel

from app.auth import CurrentPerson
from app.config import settings

router = APIRouter(prefix="/api")


class LoginOptions(BaseModel):
    """What the website needs to start a Google login. Both empty: login is off."""

    supabase_url: str | None
    publishable_key: str | None


class Me(BaseModel):
    email: str | None


@router.get("/login")
async def login_options() -> LoginOptions:
    """Open to everyone, because it is read before the login. Holds nothing secret."""
    return LoginOptions(
        supabase_url=settings.supabase_url, publishable_key=settings.supabase_publishable_key
    )


@router.get("/me")
async def me(person: CurrentPerson) -> Me:
    return Me(email=person.email)
