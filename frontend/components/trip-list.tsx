"use client";

import { useEffect, useState } from "react";
import { listTrips } from "@/lib/api";
import { checkedAt, day } from "@/lib/format";
import type { TripSummary } from "@/lib/types";
import { Button } from "./button";
import { Scene } from "./scene";

type Props = { current?: string; onOpen: (id: string) => void; onNew: () => void };

/** The next trip in a large picture, then the other saved ones, the last used first. */
export function TripList({ current, onOpen, onNew }: Props) {
  const [trips, setTrips] = useState<TripSummary[] | null>(null);
  const [failed, setFailed] = useState(false);
  const next = trips && nextTrip(trips);
  const others = trips?.filter((trip) => trip !== next) ?? [];

  useEffect(() => {
    listTrips().then(setTrips, () => setFailed(true));
  }, []);

  return (
    <section aria-labelledby="trips" className="flex flex-col gap-6">
      <h1
        id="trips"
        className="text-[clamp(2.5rem,6.4vw,4.25rem)] leading-none font-semibold tracking-[-0.045em]"
      >
        Moje podróże
      </h1>
      {failed && (
        <p role="alert" className="glass-panel w-fit rounded-3xl px-5 py-4">
          Nie mogę wczytać podróży. Spróbuj za chwilę.
        </p>
      )}
      {!trips && !failed && (
        <div role="status" className="flex animate-pulse flex-col gap-6">
          <span className="sr-only">Wczytuję podróże</span>
          <div className="h-100 rounded-[2.125rem] bg-ink/5 sm:rounded-[2.5rem]" />
          <div className="h-28 rounded-4xl bg-ink/5" />
        </div>
      )}
      {trips?.length === 0 && (
        <div className="flex flex-col items-start gap-5">
          <p className="text-lg text-pretty text-muted">
            Nie ma tu jeszcze żadnej podróży. Zapisują się same w trakcie rozmowy.
          </p>
          <Button onClick={onNew}>Zaplanuj pierwszą podróż</Button>
        </div>
      )}

      {next && (
        <button
          onClick={() => onOpen(next.id)}
          aria-current={next.id === current || undefined}
          className="group relative flex min-h-100 items-end overflow-hidden rounded-[2.125rem] p-2.5 text-left ring-1 ring-ink/5 sm:rounded-[2.5rem] sm:p-4"
        >
          <Scene place={next.destination} className="absolute inset-0" />
          <span className="glass-panel relative flex w-full flex-col gap-2 rounded-[1.625rem] p-5 sm:w-100">
            <span className="text-[0.9375rem] text-muted">Najbliższa podróż</span>
            <span className="text-[1.6875rem] leading-[1.1] font-semibold tracking-[-0.03em]">
              {name(next)}
            </span>
            <Dates trip={next} />
            <span className="mt-2 flex min-h-12 items-center justify-center rounded-full bg-sun font-semibold group-hover:bg-sun-deep">
              Otwórz
            </span>
          </span>
        </button>
      )}

      {others.length > 0 && (
        <ul className="glass-panel divide-y divide-line rounded-4xl p-2">
          {others.map((trip) => (
            <li key={trip.id} className="py-1">
              <button
                onClick={() => onOpen(trip.id)}
                aria-current={trip.id === current || undefined}
                className="grid w-full grid-cols-[4.75rem_minmax(0,1fr)] items-center gap-4 rounded-3xl p-2.5 text-left hover:bg-ink/5 aria-current:bg-sun-soft sm:grid-cols-[7.25rem_minmax(0,1fr)] sm:gap-5"
              >
                <Scene
                  place={trip.destination}
                  className="relative h-19 rounded-2xl ring-1 ring-ink/5 sm:h-21"
                />
                <span className="flex flex-col gap-0.5">
                  <span className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-xl leading-tight font-semibold tracking-tight">
                    <span className="min-w-0 break-words">{name(trip)}</span>
                    {trip.chosen && (
                      <span className="rounded-full bg-sun px-2.5 py-1 text-sm leading-none tracking-normal">
                        wybrana
                      </span>
                    )}
                  </span>
                  <Dates trip={trip} />
                  <span className="text-[0.9375rem] text-muted">
                    Ostatnio {checkedAt(trip.updated_at)}
                  </span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Dates({ trip }: { trip: TripSummary }) {
  if (!trip.departure_date || !trip.return_date) return null;
  return (
    <span className="tabular-nums">
      {day(trip.departure_date)} – {day(trip.return_date)}
    </span>
  );
}

const name = (trip: TripSummary) => trip.destination ?? trip.title ?? "Rozmowa bez tytułu";

/** The nearest trip that has a chosen variant and is not over. Dates compare as text. */
function nextTrip(trips: TripSummary[]): TripSummary | undefined {
  const today = new Date().toLocaleDateString("sv");
  return trips
    .filter((trip) => trip.chosen && trip.departure_date && (trip.return_date ?? "") >= today)
    .sort((a, b) => a.departure_date!.localeCompare(b.departure_date!))[0];
}
