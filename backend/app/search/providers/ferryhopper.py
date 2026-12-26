"""Ferries, from the official server of Ferryhopper. Free, without a key."""

import asyncio
import logging
import re
from datetime import datetime
from decimal import Decimal
from typing import Any

from app.search.cache import TimedCache
from app.search.places import Place, plain
from app.search.providers.base import ProviderError, ToolCaller
from app.search.providers.nbp import Rates
from app.search.providers.virail import distance
from app.search.schemas import RideOffer, RideQuery

NAME = "ferryhopper"
KEEP_SECONDS = 3 * 3600
# Each sailing needs two more questions, so only the first few of the day get a price.
SAILINGS = 3
# Cabins for guests with special needs. Nobody should get one because it is the cheapest.
SPECIAL = re.compile(r"ALLERG|HANDICAP|WHEEL|DISAB|PET", re.IGNORECASE)
# Polish and English names of ports differ from those of the cities only here and there.
PORTS = {"athens": ("piraeus", "rafina", "lavrio"), "rome": ("civitavecchia",)}

log = logging.getLogger(__name__)


class Ferries:
    name = NAME

    def __init__(self, call: ToolCaller, rates: Rates) -> None:
        self._call, self._rates = call, rates
        self._cache = TimedCache(KEEP_SECONDS)

    async def search(self, query: RideQuery, start: Place, end: Place) -> list[RideOffer]:
        """Direct sailings on that day with a price for the whole group.

        Children count as adults, because a ferry asks for the age of each one.
        """
        key = (start.name, end.name, query.day, query.people)
        if saved := self._cache.get(key):
            return saved[1]
        leg = {
            "departureLocation": start.name,
            "arrivalLocation": end.name,
            "departureDate": query.day.isoformat(),
        }
        try:
            data = await self._call("search_ferry_trips", {"legs": [leg]})
        except ProviderError as error:
            # A town without a port they know has no ferry either. That is an answer, not a failure.
            if not re.search("NO_ROUTE|No route|PORT_NOT_FOUND", str(error)):
                raise
            data = {}
        found = next(iter(data.get("legs") or []), None)
        options = found["options"] if found and sails_between(found, start, end) else []
        direct = [o for o in options if len(o["segments"]) == 1][:SAILINGS]
        priced = await asyncio.gather(*(self._priced(option, query) for option in direct))
        offers = [
            offer.model_copy(update={"km": distance(start, end)}) for offer in priced if offer
        ]
        self._cache.put(key, offers)
        return offers

    async def _priced(self, option: dict[str, Any], query: RideQuery) -> RideOffer | None:
        """The search knows only prices for one person in a cabin, so the group gets a quote."""
        [segment] = option["segments"]
        overnight = segment["departureDateTime"][:10] != segment["arrivalDateTime"][:10]
        place = choose_place(segment.get("accommodations") or [], query.people, overnight)
        if place is None:
            return None
        passengers = [f"p{number}" for number in range(query.people)]
        choice = [{"passengerRef": ref, "classAbbreviation": place["type"]} for ref in passengers]
        try:
            quote, link = await asyncio.gather(
                self._call(
                    "get_quote",
                    {
                        "trips": [{"id": option["id"], "accommodationSelections": choice}],
                        "passengers": [{"ref": ref} for ref in passengers],
                    },
                ),
                self._call("get_booking_link", {"tripIds": [option["id"]]}),
            )
            rate = await self._rates.in_pln("EUR")
        except ProviderError as error:
            log.warning("A price of a ferry failed: %s", error)
            return None
        start, end = (_local(segment[f"{way}DateTime"]) for way in ("departure", "arrival"))
        price = Decimal(quote["totalPriceInCents"]) / 100 * rate
        return RideOffer(
            provider=NAME,
            seller=segment["marketingCompany"]["name"].title(),
            total_price=price.quantize(Decimal("0.01")),
            currency="PLN",
            url=link["deepLink"],
            mode="ferry",
            start=query.start,
            end=query.end,
            day=query.day,
            people=query.people,
            minutes=int((end - start).total_seconds() // 60),
            departure=start,
            arrival=end,
            from_place=segment["departurePort"]["name"].title(),
            to_place=segment["arrivalPort"]["name"].title(),
            changes=0,
        )


def sails_between(leg: dict[str, Any], start: Place, end: Place) -> bool:
    """The search guesses when it does not know a name: Oslo to Bergen became Naples to Sorrento."""
    return _is_port_of(leg["departurePort"]["name"], start) and _is_port_of(
        leg["arrivalPort"]["name"], end
    )


def _is_port_of(port: str, place: Place) -> bool:
    names = plain(place.name).split(",")[0], *PORTS.get(plain(place.name), ())
    return any(name in plain(port) for name in names)


def choose_place(
    options: list[dict[str, Any]], people: int, overnight: bool
) -> dict[str, Any] | None:
    """The cheapest cabin for a night and the cheapest seat for a day.

    A cabin is sold whole, so the group has to fill it: two people take a cabin for two.
    """

    def fits(option: dict[str, Any]) -> bool:
        kind = option["classAnalysis"]
        if kind["category"] != "CABIN":
            return True
        return not option.get("sharedBerths") and people % kind["capacity"] == 0

    options = [o for o in options if not SPECIAL.search(o["type"]) and fits(o)]
    cabins = [o for o in options if o["classAnalysis"]["category"] == "CABIN"]
    seats = [o for o in options if o not in cabins]
    # A cabin for one costs almost as much as a cabin for two.
    cabins.sort(
        key=lambda o: (-o["classAnalysis"]["capacity"], o["expectedPrice"]["totalPriceInCents"])
    )
    seats.sort(key=lambda o: o["expectedPrice"]["totalPriceInCents"])
    return next(iter(cabins + seats if overnight else seats + cabins), None)


def _local(text: str) -> datetime:
    """The server ends the hours with Z, but they are those from the timetable of the port."""
    return datetime.fromisoformat(text).replace(tzinfo=None)
