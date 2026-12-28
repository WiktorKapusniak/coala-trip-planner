"""Talks with the real model about invented offers, and says which rules it broke.

Usage: uv run python -m evals.run [--max-usd 0.10] [--only NAME ...] [--model stand-in]

It costs real money, 0.016 USD for all the talks with gpt-6-luna, so ask the owner before running
it. It needs the key of the model in .env and `docker compose up -d db`: it makes its own database,
coala_evals. The app's own guard stops it at --max-usd. The talks are saved in evals/out/.
"""

import argparse
import asyncio
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import psycopg

SERVER = os.environ.get("TEST_DATABASE_SERVER", "postgresql://coala:coala@localhost:5433")
DATABASE = "coala_evals"
# Before the app reads its settings, so that nothing reaches the trips of real people.
os.environ["DATABASE_URL"] = f"{SERVER.replace('://', '+psycopg://')}/{DATABASE}"

import httpx  # noqa: E402

from app import db  # noqa: E402
from app.agent.model import build_model, choose_model  # noqa: E402
from app.config import Settings  # noqa: E402
from app.search.places import PlaceResolver  # noqa: E402
from evals.talker import run_all  # noqa: E402
from evals.talks import TALKS  # noqa: E402
from evals.world import build  # noqa: E402

OUT = Path(__file__).parent / "out"


def make_database() -> None:
    with psycopg.connect(f"{SERVER}/postgres", autocommit=True, connect_timeout=3) as server:
        known = server.execute("select 1 from pg_database where datname = %s", [DATABASE])
        if not known.fetchone():
            server.execute(f"create database {DATABASE}")
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True)


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("--max-usd", type=float, default=0.10)
    parser.add_argument("--only", nargs="+", choices=[talk.name for talk in TALKS])
    parser.add_argument("--model", help="another one from costs.py; stand-in is free")
    options = parser.parse_args()
    make_database()
    config = Settings(**({"ai_model": options.model} if options.model else {}))
    name = choose_model(config)
    talks = [talk for talk in TALKS if not options.only or talk.name in options.only]
    async with httpx.AsyncClient(timeout=20) as client:
        failed = await run_all(
            build_model(name, config),
            name,
            build(PlaceResolver(client)),
            talks,
            options.max_usd,
            OUT / f"{datetime.now():%Y-%m-%d-%H%M}",
        )
    await db.engine.dispose()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
