"""What the server writes in its log, one format for this app and for uvicorn."""

import logging

FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


def _not_a_health_check(record: logging.LogRecord) -> bool:
    """Docker asks all the time whether the server is alive."""
    return "/health " not in record.getMessage()


def set_up_logs() -> None:
    """Time and level in every line. Only this app speaks at INFO: httpx would write the whole
    address of every question, and for SerpApi the key is a part of it."""
    logging.basicConfig(level=logging.WARNING, format=FORMAT, datefmt="%Y-%m-%dT%H:%M:%S%z")
    logging.getLogger("app").setLevel(logging.INFO)
    # Uvicorn has its own handlers, without the time.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
    logging.getLogger("uvicorn.access").addFilter(_not_a_health_check)
