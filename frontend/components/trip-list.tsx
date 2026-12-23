"use client";

import { useEffect, useState } from "react";
import { listTrips } from "@/lib/api";
import { checkedAt, day } from "@/lib/format";
import type { TripSummary } from "@/lib/types";

type Props = { current?: string; onOpen: (id: string) => void };

/** Saved trips, the last used one first. */
export function TripList({ current, onOpen }: Props) {
  const [trips, setTrips] = useState<TripSummary[] | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    listTrips().then(setTrips, () => setFailed(true));
  }, []);

  return (
    <section aria-labelledby="trips" className="flex flex-col gap-4">
      <h1 id="trips" className="text-3xl font-semibold tracking-tight">
        Moje podróże
      </h1>
      {failed && <p role="alert">Nie mogę wczytać podróży. Spróbuj za chwilę.</p>}
      {trips?.length === 0 && (
        <p className="text-muted">Nie ma tu jeszcze żadnej podróży. Zapisują się same w trakcie rozmowy.</p>
      )}
      <ul className="flex flex-col divide-y divide-line">
        {trips?.map((trip) => (
          <li key={trip.id}>
            <button
              onClick={() => onOpen(trip.id)}
              aria-current={trip.id === current || undefined}
              className="flex w-full flex-col gap-1 rounded-2xl px-3 py-4 text-left hover:bg-mist aria-current:bg-sun-soft"
            >
              <span className="flex flex-wrap items-center gap-2 font-semibold">
                {trip.destination ?? trip.title ?? "Rozmowa bez tytułu"}
                {trip.chosen && (
                  <span className="rounded-full bg-sun px-2.5 py-0.5 text-xs">wybrana</span>
                )}
              </span>
              <span className="text-sm text-muted">
                {trip.departure_date &&
                  trip.return_date &&
                  `${day(trip.departure_date)} – ${day(trip.return_date)} · `}
                ostatnio {checkedAt(trip.updated_at)}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
