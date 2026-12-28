"use client";

import { useState } from "react";
import { columnsFor } from "@/lib/cards";
import { checkedAt, cityOf, days, duration, plural, roughMoney, routeOf } from "@/lib/format";
import { MODES } from "@/lib/route";
import type { Photo as PhotoData, RouteCard, Routes } from "@/lib/types";
import { usePhoto } from "@/lib/use-photo";
import { Button } from "./button";
import { Icon } from "./icon";
import { Photo, PhotoCredit } from "./photo";
import { ESTIMATES, RoadSource } from "./road";
import { Move, roughly } from "./route-line";

type Props = {
  routes: Routes;
  /** The number of the card in the trip note. */
  chosen: string | null;
  /** An answer is being written, so the buttons wait. */
  busy: boolean;
  /** Only for the newest cards: older ones answer an older question. */
  onChoose?: (card: RouteCard) => void;
};

/** Trips through several places with rough prices. */
export function RouteCards({ routes, chosen, busy, onChoose }: Props) {
  const { cards, people } = routes;
  const [photos, setPhotos] = useState<Record<string, PhotoData>>({});
  const places = photoPlaces(cards);
  const byCar = cards.some((card) => card.road_price);
  const hired = cards.some((card) => card.hire_price);
  const byCamper = cards.some((card) => card.camper);
  const unpriced = cards.some((card) => card.rides.some((ride) => !ride.price && !ride.in_road));
  return (
    <section aria-label="Pomysły na trasę" className="flex flex-col gap-4 lg:gap-3">
      <ul className={`grid gap-4 lg:gap-3 ${columnsFor(cards.length)}`}>
        {cards.map((card, index) => (
          <Route
            key={card.number}
            card={card}
            place={places[index]}
            chosen={card.number === chosen}
            // One yellow button on the screen: the first route is the advice.
            main={!chosen && index === 0}
            busy={busy}
            onChoose={onChoose}
            onPhoto={(photo) => setPhotos((before) => ({ ...before, [card.number]: photo }))}
          />
        ))}
      </ul>
      <div className="flex flex-col gap-1 px-1 text-note text-muted">
        <p className="max-w-[60em] text-pretty">
          Ceny orientacyjne, razem dla {plural(people, "osoby", "osób", "osób")}, sprawdzone{" "}
          {checkedAt(cards[0].checked_at)}. Suma to{" "}
          {cards.some((card) => card.way_there)
            ? `droga z domu i z powrotem${hired ? ", wynajem" : ""} oraz ${byCamper ? "kempingi" : "noclegi"}`
            : `loty, noclegi${hired ? ", wynajem auta" : ""} i ${byCar ? "paliwo z opłatami" : "przejazdy"}`}
          {unpriced && ", ale bez tych, przy których nie ma kwoty"}. Dokładnie porównam ceny,
          gdy wybierzesz trasę. {byCamper && ESTIMATES} {byCar && <RoadSource />}
        </p>
        <PhotoCredit photos={cards.map((card) => photos[card.number])} />
      </div>
    </section>
  );
}

type RouteProps = Pick<Props, "busy" | "onChoose"> & {
  card: RouteCard;
  place: string;
  chosen: boolean;
  main: boolean;
  onPhoto: (photo: PhotoData) => void;
};

function Route({ card, place, chosen, main, busy, onChoose, onPhoto }: RouteProps) {
  const photo = usePhoto(place);
  return (
    <li
      className={`row-span-3 grid grid-rows-subgrid gap-0 overflow-hidden rounded-card bg-fill ring-ink ${chosen ? "ring-2" : ""}`}
    >
      <header>
        <div className="relative isolate flex h-48 flex-col justify-end overflow-hidden text-white lg:h-32 lg:[--reach:1.5rem] lg:[--rise:2.5rem] short:h-24 short:[--rise:2rem]">
          <div className="absolute inset-0 -z-10">
            <Photo photo={photo} first sizes="(min-width: 64rem) 30vw, 100vw" onShow={onPhoto} />
          </div>
          <div className={`px-5 pb-4 lg:px-4.5 lg:pb-3 ${photo ? "shade" : ""}`}>
            <h2 className="text-card font-semibold text-pretty">{card.name}</h2>
            <p className="text-small font-medium text-pretty">
              {routeOf(card.stops.map((stop) => stop.city))}
            </p>
          </div>
        </div>
        <p className="px-5 pt-4 text-small text-pretty lg:px-4.5 lg:pt-3">{card.why}</p>
      </header>

      <div className="px-5 py-4 lg:px-4.5 lg:py-3">
        {card.lands_at && (
          <p className="mb-3 text-small text-soft lg:mb-2">
            Przylot do {card.lands_at}, powrót z {card.leaves_from}
          </p>
        )}
        {card.way_there && card.way_home && (
          <p className="mb-3 text-small text-pretty text-soft lg:mb-2">
            {card.camper ? "Kamperem" : "Autem"} z: {cityOf(card.way_there.start)}, ok. {duration(card.way_there.minutes)} na
            początek i ok. {duration(card.way_home.minutes)} do domu, razem {card.road_km} km
          </p>
        )}
        <ol className="flex flex-col">
          {card.stops.map((stop, index) => {
            const ride = card.rides[index - 1];
            const left = stop.nights_there ?? stop.nights;
            const { text, price } = ride ? roughly(ride) : {};
            return (
              <li key={index}>
                {ride && (
                  <Move mode={ride.mode} text={`${MODES[ride.mode]}, ${text}`} price={price!} />
                )}
                <div className="flex gap-3">
                  <span className="grid size-12 shrink-0 place-items-center rounded-tile bg-white shadow-[0_0_0_0.5px_rgb(0_0_0/0.14)]">
                    <span className="text-center text-xs text-muted">
                      <span className="block text-body leading-5 font-semibold text-ink tabular-nums">
                        {left}
                      </span>
                      {plural(left, "noc", "noce", "nocy").split(" ")[1]}
                    </span>
                  </span>
                  <div className="min-w-0">
                    <h3 className="font-semibold">{cityOf(stop.city)}</h3>
                    <p className="text-small text-pretty text-soft">{stop.see}</p>
                    {left < stop.nights && (
                      <p className="text-small text-pretty text-soft">
                        {left === stop.nights - 1 ? "Jedna noc mija" : "Część nocy mija"} w drodze.
                      </p>
                    )}
                  </div>
                </div>
              </li>
            );
          })}
        </ol>
      </div>

      <div className="flex flex-col border-t border-line px-5 pt-3 pb-5 lg:px-4.5 lg:pb-4">
        <p className="text-head font-semibold tabular-nums">ok. {roughMoney(card.total_price)}</p>
        <p className="text-small text-pretty text-soft tabular-nums">
          {days(card.departure, card.back)}
          {card.flight_price && `, loty ${roughMoney(card.flight_price)}`}
          {card.hire_price && `, ${card.camper ? "kamper" : "auto"} ${roughMoney(card.hire_price)}`}
          {card.road_price && `, paliwo i opłaty ${roughMoney(card.road_price)}`},{" "}
          {card.camper ? "kempingi" : "noclegi"}{" "}
          {roughMoney(card.stay_price)}
          {card.hire_missing && ", bez wynajmu auta"}
        </p>
        {card.over_budget && (
          <p className="mt-1.5 flex items-center gap-2 text-small font-semibold">
            <Icon name="warning" size={18} weight={2.2} /> Ponad budżet
          </p>
        )}
        <div className="mt-auto flex flex-col pt-4 lg:pt-3">
          {chosen ? (
            <p className="flex min-h-12 items-center justify-center gap-2 font-semibold">
              <Icon name="check" weight={2.6} /> Wybrana trasa
            </p>
          ) : (
            onChoose && (
              <Button plain={!main} disabled={busy} onClick={() => onChoose(card)}>
                Wybierz tę trasę<span className="sr-only">: {card.name}</span>
              </Button>
            )
          )}
        </div>
      </div>
    </li>
  );
}

/** The place with the most nights, but another one for every card when the routes share it. */
function photoPlaces(cards: RouteCard[]): string[] {
  const used: string[] = [];
  for (const { stops } of cards) {
    const longest = stops.toSorted((a, b) => b.nights - a.nights).map((stop) => stop.city);
    used.push(longest.find((city) => !used.includes(city)) ?? longest[0]);
  }
  return used;
}
