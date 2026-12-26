"use client";

import { useEffect, useState } from "react";
import { listTrips } from "@/lib/api";
import { ago, cityOf, days, day, plural, routeOf } from "@/lib/format";
import type { Photo as PhotoData, TripSummary } from "@/lib/types";
import { usePhoto } from "@/lib/use-photo";
import { Account } from "./account";
import { Button, IconButton } from "./button";
import { Icon } from "./icon";
import { Logo } from "./logo";
import { Photo, PhotoCredit } from "./photo";

type Props = {
  email: string | null;
  current?: string;
  onOpen: (id: string) => void;
  onNew: () => void;
  /** Back to the open trip, when there is one. */
  onBack?: () => void;
};

/** The next trip in a large picture, then the other saved ones, the last used first. */
export function TripList({ email, current, onOpen, onNew, onBack }: Props) {
  const [trips, setTrips] = useState<TripSummary[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [photos, setPhotos] = useState<Record<string, PhotoData>>({});
  const today = new Date().toLocaleDateString("sv");
  const next = trips && nextTrip(trips, today);
  const others = trips?.filter((trip) => trip !== next) ?? [];
  const past = others.filter((trip) => trip.return_date && trip.return_date < today);
  const planned = others.filter((trip) => !past.includes(trip));

  useEffect(() => {
    listTrips().then(setTrips, () => setFailed(true));
  }, []);

  const group = (title: string, list: TripSummary[]) =>
    list.length > 0 && (
      <section aria-label={title} className="mt-7 sm:mt-9">
        <h2 className="mb-3 px-2 text-card font-semibold sm:mb-4.5 sm:px-0 sm:text-head">
          {title}
        </h2>
        <ul className="grid gap-2 sm:grid-cols-[repeat(auto-fill,minmax(16.5rem,1fr))] sm:gap-x-5 sm:gap-y-7">
          {list.map((trip) => (
            <SavedTrip
              key={trip.id}
              trip={trip}
              current={trip.id === current}
              onOpen={() => onOpen(trip.id)}
              onPhoto={(photo) => setPhotos((before) => ({ ...before, [trip.id]: photo }))}
            />
          ))}
        </ul>
      </section>
    );

  return (
    <div className="min-h-dvh pb-12">
      <header className="flex items-center justify-between gap-2 px-4 pt-[max(0.875rem,env(safe-area-inset-top))] sm:px-7">
        <Logo />
        <nav className="flex items-center gap-2">
          {onBack && (
            <Button plain onClick={onBack} className="min-h-11! px-4.5! text-small max-sm:hidden">
              Wróć do rozmowy
            </Button>
          )}
          <Button plain onClick={onNew} className="min-h-11! px-4.5! text-small max-sm:hidden">
            <Icon name="plus" size={18} /> Nowa podróż
          </Button>
          <IconButton
            icon="plus"
            label="Nowa podróż"
            onClick={onNew}
            className="bg-fill sm:hidden"
          />
          {onBack && (
            <IconButton
              icon="close"
              label="Wróć do rozmowy"
              onClick={onBack}
              className="bg-fill sm:hidden"
            />
          )}
          <Account email={email} className="bg-fill" />
        </nav>
      </header>
      <main className="mx-auto max-w-[79rem] px-3 pt-5 sm:px-7 sm:pt-6">
        <h1 className="mb-4 px-2 text-price font-semibold sm:mb-5 sm:px-0 sm:text-[clamp(2.25rem,3vw,3.25rem)] sm:leading-[1.04] sm:tracking-[-0.045em]">
          Moje podróże
        </h1>
        {failed && (
          <p role="alert" className="flex w-fit gap-2 rounded-card bg-fill p-4.5">
            <Icon name="warning" weight={2.2} className="mt-0.5" /> Nie mogę wczytać podróży.
            Spróbuj za chwilę.
          </p>
        )}
        {!trips && !failed && <LoadingTrips />}
        {trips?.length === 0 && (
          <div className="flex flex-col items-start gap-5 px-2 sm:px-0">
            <p className="max-w-[34em] text-pretty text-soft">
              Nie ma tu jeszcze żadnej podróży. Zapisują się same w trakcie rozmowy.
            </p>
            <Button onClick={onNew}>Zaplanuj pierwszą podróż</Button>
          </div>
        )}
        {next && (
          <NextTrip
            trip={next}
            today={today}
            onOpen={() => onOpen(next.id)}
            onPhoto={(photo) => setPhotos((before) => ({ ...before, [next.id]: photo }))}
          />
        )}
        {group(next ? "Pozostałe" : "W trakcie planowania", planned)}
        {group("Minione", past)}
        <PhotoCredit
          photos={unique(Object.values(photos))}
          className="mt-10 px-2 text-muted sm:px-0"
        />
      </main>
    </div>
  );
}

type TripProps = { trip: TripSummary; onOpen: () => void; onPhoto: (photo: PhotoData) => void };

function NextTrip({ trip, today, onOpen, onPhoto }: TripProps & { today: string }) {
  const photo = usePhoto(trip.destination);
  return (
    <section
      aria-label="Najbliższa podróż"
      className="relative isolate flex min-h-85 items-end overflow-hidden rounded-[2rem] text-white sm:min-h-105 sm:rounded-[2.25rem] lg:min-h-[clamp(16rem,38vh,28rem)]"
    >
      <div className="absolute inset-0 -z-10">
        <Photo photo={photo} first sizes="(min-width: 79rem) 76rem, 100vw" onShow={onPhoto} />
      </div>
      <div
        className={`flex w-full flex-wrap items-end justify-between gap-x-6 gap-y-3.5 px-4.5 pb-4.5 sm:px-8 sm:pb-8 ${photo ? "shade" : ""}`}
      >
        <div className="min-w-0">
          <p className="text-small font-medium sm:text-body">{countdown(trip, today)}</p>
          <h2 className="text-title font-semibold break-words">{name(trip)}</h2>
          <p className="mt-1 text-small sm:text-body">{facts(trip)}</p>
        </div>
        <Button onClick={onOpen} className="text-ink outline-white max-sm:w-full">
          Otwórz podróż
        </Button>
      </div>
    </section>
  );
}

function SavedTrip({ trip, current, onOpen, onPhoto }: TripProps & { current: boolean }) {
  const photo = usePhoto(trip.destination);
  return (
    <li>
      <button
        type="button"
        onClick={onOpen}
        aria-current={current || undefined}
        className="press flex w-full items-center gap-3.5 rounded-card p-2 text-left hover:bg-fill max-sm:min-h-23 sm:-m-2 sm:block sm:w-[calc(100%+1rem)]"
      >
        <span className="relative block size-19 shrink-0 overflow-hidden rounded-[1.25rem] sm:h-52 lg:h-40 sm:w-full sm:rounded-card">
          {photo === null ? (
            <span className="grid size-full place-items-center bg-fill text-muted">
              <Icon name="pin" size={28} weight={1.6} />
            </span>
          ) : (
            <Photo photo={photo} sizes="(min-width: 40rem) 24rem, 5rem" onShow={onPhoto} />
          )}
        </span>
        <span className="block min-w-0 flex-1 sm:mt-3.5 sm:px-1">
          <span className="line-clamp-2 font-semibold break-words sm:text-card">{name(trip)}</span>
          <span className="block text-small text-soft sm:mt-0.5">{facts(trip)}</span>
          <span className="block text-note text-muted sm:text-small">
            {current ? "Otwarta teraz" : `Ostatnia zmiana: ${ago(trip.updated_at)}`}
          </span>
        </span>
        <Icon name="right" size={18} className="text-muted sm:hidden" />
      </button>
    </li>
  );
}

function LoadingTrips() {
  return (
    <div role="status" className="animate-wait">
      <span className="sr-only">Wczytuję podróże</span>
      <div className="h-85 rounded-[2rem] bg-[#ececf0] sm:h-105 sm:rounded-[2.25rem] lg:h-[clamp(16rem,38vh,28rem)]" />
      <div className="mt-9 grid gap-5 sm:grid-cols-3">
        {[1, 2, 3].map((card) => (
          <div key={card} className="h-19 rounded-card bg-[#ececf0] sm:h-52 lg:h-40" />
        ))}
      </div>
    </div>
  );
}

function facts(trip: TripSummary): string {
  const { departure_date: start, return_date: end, people } = trip;
  const when = start && end ? days(start, end) : start ? `od ${day(start)}` : "Bez dat";
  return [when, people && plural(people, "osoba", "osoby", "osób"), trip.chosen && "wybrane loty i nocleg"]
    .filter(Boolean)
    .join(", ");
}

const name = (trip: TripSummary) =>
  trip.route.length ? routeOf(trip.route) : trip.destination ? cityOf(trip.destination) : (trip.title ?? "Rozmowa bez tytułu");

/** The nearest trip that has a chosen variant and is not over. Dates compare as text. */
function nextTrip(trips: TripSummary[], today: string): TripSummary | undefined {
  return trips
    .filter((trip) => trip.chosen && trip.departure_date && (trip.return_date ?? "") >= today)
    .sort((a, b) => a.departure_date!.localeCompare(b.departure_date!))[0];
}

function countdown(trip: TripSummary, today: string): string {
  const left = Math.round((Date.parse(trip.departure_date!) - Date.parse(today)) / 86_400_000);
  if (left < 0) return "Trwa";
  if (left < 2) return left ? "Jutro" : "Dzisiaj";
  return `Za ${plural(left, "dzień", "dni", "dni")}`;
}

/** Two trips to one place have the same photo. */
const unique = (photos: PhotoData[]) => [...new Map(photos.map((p) => [p.page, p])).values()];
