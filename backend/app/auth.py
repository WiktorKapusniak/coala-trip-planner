"""Who is asking. Every address that costs money or shows somebody's trips goes through here."""

import asyncio
import logging
from functools import lru_cache
from typing import Annotated, Any, Protocol

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from app.config import Settings, settings

log = logging.getLogger(__name__)

# Only algorithms with a public key. Accepting HS256 as well would let anyone sign a token,
# with the public key used as the password.
ALGORITHMS = ["ES256", "RS256", "EdDSA"]
THIS_COMPUTER = {"localhost", "127.0.0.1", "::1"}

SIGN_IN = "Zaloguj się, żeby korzystać z Coali."
NOT_INVITED = "Tego adresu nie ma na liście zaproszonych."
LOCAL_ONLY = "Logowanie jest wyłączone, więc aplikacja działa tylko pod adresem localhost."
NO_KEYS = "Nie mogę teraz sprawdzić logowania. Spróbuj za chwilę."


class Person(BaseModel):
    key: str
    email: str | None = None


class Login(Protocol):
    async def person(self, request: Request, token: str | None) -> Person: ...


class LocalLogin:
    """No accounts: one person on their own computer. See LOCAL_WITHOUT_LOGIN in config.py."""

    async def person(self, request: Request, token: str | None) -> Person:
        # The website passes on the address typed in the browser in X-Forwarded-Host. If this mode
        # ever reaches a public server, the first visit fails instead of letting everybody in.
        host = request.headers.get("x-forwarded-host") or request.headers.get("host") or ""
        if _name(host) not in THIS_COMPUTER:
            raise HTTPException(403, LOCAL_ONLY)
        return Person(key="local")


class SupabaseLogin:
    def __init__(self, url: str, invited: frozenset[str], keys: jwt.PyJWKClient) -> None:
        self._issuer = f"{url}/auth/v1"
        self._invited = invited
        self._keys = keys

    async def person(self, request: Request, token: str | None) -> Person:
        claims = await self._claims(token) if token else None
        if claims is None:
            raise HTTPException(401, SIGN_IN, {"WWW-Authenticate": "Bearer"})
        email = str(claims.get("email") or "").lower()
        # Only a Google login proves who owns the address. One with a password may not.
        if "oauth" not in _methods(claims) or email not in self._invited:
            raise HTTPException(403, NOT_INVITED)
        return Person(key=claims["sub"], email=email)

    async def _claims(self, token: str) -> dict[str, Any] | None:
        """What a valid token says, or None. The signature is checked here, without a request to
        Supabase: only its public keys are fetched, and they are remembered for five minutes."""
        try:
            # In a thread, because this library waits for the network in a blocking way.
            key = await asyncio.to_thread(self._keys.get_signing_key_from_jwt, token)
            claims = jwt.decode(
                token,
                key,
                algorithms=ALGORITHMS,
                audience="authenticated",
                issuer=self._issuer,
                leeway=10,
                options={"require": ["exp", "iss", "aud", "sub"]},
            )
        except jwt.PyJWKClientConnectionError as error:
            log.warning("Cannot fetch the public keys of Supabase: %s", error)
            raise HTTPException(503, NO_KEYS) from error
        except jwt.PyJWTError as error:
            log.info("Token refused: %s", error)
            return None
        return claims if claims.get("role") == "authenticated" else None


def build_login(config: Settings) -> Login:
    """Raises when nobody decided how people log in, so the server does not start wide open."""
    if config.supabase_url:
        if not config.invited_emails:
            log.warning("INVITED_EMAILS is empty, so nobody can use the app")
        keys = jwt.PyJWKClient(f"{config.supabase_url}/auth/v1/.well-known/jwks.json", timeout=10)
        return SupabaseLogin(config.supabase_url, config.invited_emails, keys)
    if config.local_without_login:
        log.warning("Login is off: everybody on this computer is the same person")
        return LocalLogin()
    raise RuntimeError("Set SUPABASE_URL, or LOCAL_WITHOUT_LOGIN=true on your own computer")


@lru_cache
def get_login() -> Login:
    return build_login(settings)


bearer = HTTPBearer(auto_error=False, description="Access token from Supabase")


async def get_person(
    request: Request,
    login: Annotated[Login, Depends(get_login)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> Person:
    return await login.person(request, credentials.credentials if credentials else None)


CurrentPerson = Annotated[Person, Depends(get_person)]


def _name(host: str) -> str:
    """ "localhost:3000" -> "localhost", "[::1]:8000" -> "::1" """
    return host[1:].partition("]")[0] if host.startswith("[") else host.partition(":")[0]


def _methods(claims: dict[str, Any]) -> set[str]:
    entries = claims.get("amr") or []
    return {entry.get("method") if isinstance(entry, dict) else entry for entry in entries}
