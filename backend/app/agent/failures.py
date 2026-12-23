"""What went wrong with the model, whether asking again helps, and how to tell the user."""

import httpx
from langchain_core.exceptions import (
    ModelAuthenticationError,
    ModelError,
    ModelPermissionDeniedError,
    ModelRateLimitError,
)

BAD_KEY = "Klucz API do modelu AI jest nieprawidłowy. Sprawdź plik .env i uruchom serwer ponownie."
NO_FUNDS = "Na koncie u dostawcy modelu AI skończyły się środki. Doładuj je i spróbuj ponownie."
TOO_FAST = "Dostawca modelu AI chwilowo ogranicza liczbę pytań. Odczekaj minutę i spróbuj ponownie."
OVERLOADED = (
    "Model AI chwilowo nie odpowiada, to awaria po stronie jego dostawcy. "
    "Rozmowa i wyniki są zapisane, więc możesz spróbować ponownie."
)
FAILED = "Coś się zepsuło po mojej stronie. Rozmowa jest zapisana, więc możesz spróbować ponownie."


def is_out_of_funds(error: BaseException) -> bool:
    """OpenAI reports an empty account with the same status as too many questions."""
    return getattr(error, "code", None) == "insufficient_quota"


def is_temporary(error: BaseException) -> bool:
    if is_out_of_funds(error):
        return False
    if isinstance(error, ModelError):
        return error.is_retryable
    return isinstance(error, httpx.TransportError)


def explain(error: BaseException) -> str:
    if isinstance(error, ModelAuthenticationError | ModelPermissionDeniedError):
        return BAD_KEY
    if is_out_of_funds(error):
        return NO_FUNDS
    if isinstance(error, ModelRateLimitError):
        return TOO_FAST
    return OVERLOADED if is_temporary(error) else FAILED
