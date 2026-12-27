import { cityOf, day, duration, money, plural, safeUrl } from "@/lib/format";
import { FUELS, isFromHome, litres } from "@/lib/road";
import type { RoadOffer } from "@/lib/types";
import { Icon } from "./icon";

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
        </p>
      </div>
    </div>
  );
}

/** Every part of the way and every fee, for the details. */
export function RoadDetails({ road }: { road: RoadOffer }) {
  const title = isFromHome(road) ? "Droga autem" : "Autem między miejscami";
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
        Czas bez postojów i korków. <RoadSource /> Przed wyjazdem sprawdź winiety i opłaty.
      </p>
    </section>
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
