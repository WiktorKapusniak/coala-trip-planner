"""The log of the server: when something happened, and no keys."""

import os
import subprocess
import sys

SCRIPT = """
import logging
import logging.config
from uvicorn.config import LOGGING_CONFIG
logging.config.dictConfig(LOGGING_CONFIG)
from app.logs import set_up_logs
set_up_logs()
logging.getLogger("app.search.engine").info("searching")
line = '%s - "%s %s HTTP/%s" %d'
logging.getLogger("uvicorn.access").info(line, "1.2.3.4", "GET", "/x", "1", 200)
logging.getLogger("uvicorn.access").info(line, "1.2.3.4", "GET", "/health", "1", 200)
logging.getLogger("httpx").info("GET https://serpapi.com/search?api_key=secret")
"""


def test_lines_have_the_time_and_the_addresses_of_sources_stay_out():
    # A separate process, because pytest puts its own handlers on the logs.
    done = subprocess.run(
        [sys.executable, "-c", SCRIPT], capture_output=True, text=True, check=True, env=os.environ
    )
    ours, access = done.stderr.splitlines()
    assert done.stdout == ""
    assert ours.endswith(" INFO app.search.engine: searching") and ours.startswith("20")
    assert access.endswith(' INFO uvicorn.access: 1.2.3.4 - "GET /x HTTP/1" 200')
