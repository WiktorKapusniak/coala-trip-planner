import { cityOf, day, duration, money, plural, safeUrl } from "@/lib/format";
import { FUELS, isFromHome, litres } from "@/lib/road";
import type { RoadOffer, StayOffer } from "@/lib/types";
import { Icon } from "./icon";

/** Nobody sells campers and campsites online in one place. */
export const ESTIMATES =
  "Wynajem kampera to szacunek, o ile nie masz swojej ceny, a cena kempingu wynika ze średniej w kraju.";

/** The way by car in two lines, for a card. */
export function RoadLine({ road }: { road: RoadOffer }) {
  const [there] = road.legs;
  return (
    <div className="flex items-center gap-3 not-first:mt-3">
      <span className="grid size-12 shrink-0 place-items-center">
        <Icon name="car" size={26} weight={1.8} />
      </span>
      <div className="min-w-0">
        <h3 className="font-semibold text-pretty tabular-nums">
          {isFromHome(road)
            ? `${cityOf(there.start)} – ${cityOf(there.end)}, ok. ${duration(there.minutes)}`
            : `Między miejscami, ok. ${duration(road.minutes)}`}
        </h3>
        <p className="text-small text-pretty text-soft tabular-nums">
          Cała droga {road.km} km: paliwo {money(road.fuel_price)}
          {Number(road.fees_price) > 0 && `, opłaty ${money(road.fees_price)}`}
          {road.hire_price &&
            `, kamper ${road.hire_estimated ? "ok. " : ""}${money(road.hire_price)}`}
        </p>
      </div>
    </div>
  );
}

/** Every part of the way and every fee, for the details. */
export function RoadDetails({ road }: { road: RoadOffer }) {
  const camper = road.vehicle === "camper";
  const title = camper
    ? "Droga kamperem"
    : isFromHome(road) ? "Droga autem" : "Autem między miejscami";
  return (
    <section aria-label={title} className="mt-4 rounded-[1.375rem] bg-fill p-4 text-small">
      <h3 className="flex items-center gap-2.5 text-body font-semibold">
        <Icon name="car" size={24} weight={1.8} /> {title}
      </h3>
      <ul className="mt-2 flex flex-col gap-1.5">
        {road.legs.map((leg, index) => (
          <li key={index} className="flex flex-wrap justify-between gap-x-4 tabular-nums">
            <span>
              {cityOf(leg.start)} – {cityOf(leg.end)}
              <span className="text-soft">, {day(leg.day)}</span>
            </span>
            <span className="text-soft">
              {leg.km} km, ok. {duration(leg.minutes)}
            </span>
          </li>
        ))}
      </ul>
      <ul className="mt-3 border-t border-line pt-3">
        {road.hire_price && (
          <li className="flex min-h-8 items-center justify-between gap-4">
            <span>
              Wynajem kampera
              <span className="text-soft">
                , {plural(road.hire_days ?? 0, "doba", "doby", "dób")}
                {road.hire_estimated && ", szacunek"}
              </span>
            </span>
            <span className="font-semibold tabular-nums">{money(road.hire_price)}</span>
          </li>
        )}
        <li className="flex min-h-8 items-center justify-between gap-4">
          <span>
            Paliwo
            <span className="text-soft">
              , {plural(road.litres, "litr", "litry", "litrów")}, {FUELS[road.fuel].toLowerCase()}{" "}
              {litres(road.consumption)}
            </span>
          </span>
          <span className="font-semibold tabular-nums">{money(road.fuel_price)}</span>
        </li>
        {road.fees.map((fee) => (
          <li key={fee.name}>
            <a
              href={safeUrl(fee.url)}
              target="_blank"
              rel="noreferrer"
              className="flex min-h-11 items-center justify-between gap-4 lg:min-h-8"
            >
              <span className="min-w-0 text-pretty underline decoration-ink/30 underline-offset-4">
                {fee.name}
              </span>
              <span className="font-semibold tabular-nums">{money(fee.total_price)}</span>
            </a>
          </li>
        ))}
      </ul>
      {road.fees_missing && (
        <p className="mt-2 flex gap-2 font-semibold text-pretty">
          <Icon name="warning" size={18} weight={2.2} className="mt-px" />
          Części opłat lub promów nie dało się sprawdzić
          {road.unchecked.length > 0 && `: ${road.unchecked.join(", ")}`}
        </p>
      )}
      <p className="mt-2 text-note text-pretty text-muted">
        Czas {camper && "dla auta osobowego, kamperem dłużej, "}bez postojów i korków.{" "}
        {road.hire_estimated && <HireSource />} <RoadSource /> Przed wyjazdem sprawdź winiety i opłaty.
      </p>
    </section>
  );
}

function HireSource() {
  return (
    <>
      Wynajem to środek polskich cenników z{" "}
      <a
        href="https://kb.pl/cenniki/uslugi/cennik-wynajmu-kampera-w-sezonie-i-poza-nim/"
        target="_blank"
        rel="noreferrer"
        className="underline underline-offset-2"
      >
        kb.pl
      </a>{" "}
      (2026). Gdy masz ofertę, wpisz jej cenę w „Czym jedziesz?”.
    </>
  );
}

/** Where the price of a campsite comes from. */
export function CampsiteSource({ stays }: { stays: StayOffer[] }) {
  return (
    <>
      Cena kempingu to szacunek ze średniej w kraju, pory roku i gwiazdek, a postoju połowa tej
      średniej. Średnie są dla rodziny, według{" "}
      <a
        href="https://urlaubszeit.de/camping/camping-kosten-europa/"
        target="_blank"
        rel="noreferrer"
        className="underline underline-offset-2"
      >
        PiNCAMP
      </a>
      .
      {stays.some((stay) => stay.provider === "openstreetmap") && (
        <>
          {" "}
          Kempingi:{" "}
          <a
            href="https://www.openstreetmap.org/copyright"
            target="_blank"
            rel="noreferrer"
            className="underline underline-offset-2"
          >
            © OpenStreetMap
          </a>{" "}
          (ODbL).
        </>
      )}
    </>
  );
}

/** The licence of the data wants this link next to it. */
export function RoadSource() {
  return (
    <>
      Trasa, paliwo i opłaty:{" "}
      <a
        href="https://openvan.camp/"
        target="_blank"
        rel="noreferrer"
        className="underline underline-offset-2"
      >
        OpenVan.camp
      </a>{" "}
      (CC BY 4.0).
    </>
  );
}
