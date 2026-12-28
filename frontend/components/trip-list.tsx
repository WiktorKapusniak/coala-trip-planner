"use client";

import { useEffect, useState } from "react";
import { listTrips } from "@/lib/api";
import { ago, cityOf, days, day, plural, routeOf } from "@/lib/format";
import { photoOfTheDay } from "@/lib/start-photos";
import type { Photo as PhotoData, TripSummary } from "@/lib/types";
import { usePhoto } from "@/lib/use-photo";
import { Account } from "./account";
import { Button, IconButton } from "./button";
import { Icon } from "./icon";
import { Logo } from "./logo";
import { Photo, PhotoCredit } from "./photo";
import { StartPhoto, StartPhotoCredit } from "./start-photo";

type Props = {
  email: string | null;
  current?: string;
  onOpen: (id: string) => void;
  onNew: () => void;
  /** Back to the open trip, when there is one. */
  onBack?: () => void;
};

/** The nearest trip fills the screen with its photo, and the other saved ones lie on a sheet under it,
 *  the last used first. The photo takes all the room that a short list leaves. */
export function TripList({ email, current, onOpen, onNew, onBack }: Props) {
  const [trips, setTrips] = useState<TripSummary[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [photos, setPhotos] = useState<Record<string, PhotoData>>({});
  const today = new Date().toLocaleDateString("sv");
  const next = trips && nextTrip(trips, today);
  const others = trips?.filter((trip) => trip !== next) ?? [];
  const past = others.filter((trip) => trip.return_date && trip.return_date < today);
  const planned = others.filter((trip) => !past.includes(trip));
  const loading = !trips && !failed;

  useEffect(() => {
    listTrips().then(setTrips, () => setFailed(true));
  }, []);

  const group = (title: string, list: TripSummary[]) =>
    list.length > 0 && (
      <section aria-label={title}>
        <h2 className="mb-2 px-2 text-card font-semibold sm:mb-3.5 sm:px-0 sm:text-head">{title}</h2>
        <ul className={GRID}>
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
    <div className="relative flex min-h-dvh flex-col bg-fill">
      <header
        className={`absolute inset-x-0 top-0 z-10 flex items-center justify-between gap-2 pt-[max(0.875rem,env(safe-area-inset-top))] ${WIDTH}`}
      >
        {next || loading ? (
          <h1 className={`${PILL} whitespace-nowrap`}>
            <Logo size={30} name="Moje podróże" />
          </h1>
        ) : (
          <span className={PILL}>
            <Logo size={30} />
          </span>
        )}
        <nav className="flex items-center gap-1.5 sm:gap-2">
          {onBack && (
            <button type="button" onClick={onBack} className={`${ACTION} max-sm:hidden`}>
              Wróć do rozmowy
            </button>
          )}
          <button type="button" onClick={onNew} className={`${ACTION} max-sm:hidden`}>
            <Icon name="plus" size={18} /> Nowa podróż
          </button>
          <IconButton
            icon="plus"
            label="Nowa podróż"
            onClick={onNew}
            className="glass sm:hidden"
          />
          {onBack && (
            <IconButton
              icon="close"
              label="Wróć do rozmowy"
              onClick={onBack}
              className="glass sm:hidden"
            />
          )}
          <Account email={email} className="glass" />
        </nav>
      </header>
      <main className="flex flex-1 flex-col">
        <div
          // The sheet covers its last 2rem, and the shade has to reach under the round corners.
          className={`relative isolate flex min-h-[27rem] flex-1 flex-col justify-end overflow-clip pt-20 text-white sm:min-h-[max(19rem,54vh)] ${
            others.length || loading ? "[--under:2rem]" : ""
          }`}
        >
          {next && <NextTrip trip={next} today={today} onOpen={() => onOpen(next.id)} />}
          {loading && <div className="absolute inset-0 -z-10 animate-wait bg-photo" />}
          {!next && !loading && (
            <Cover>
              {failed ? (
                <p role="alert" className="mt-2 flex gap-2 font-medium">
                  <Icon name="warning" weight={2.2} className="mt-0.5" /> Nie mogę wczytać podróży.
                  Spróbuj za chwilę.
                </p>
              ) : (
                trips?.length === 0 && (
                  <>
                    <p className="mt-2 max-w-[30em] font-medium text-pretty">
                      Nie ma tu jeszcze żadnej podróży. Zapisują się same w trakcie rozmowy.
                    </p>
                    <Button onClick={onNew} className="mt-5 text-ink outline-white max-sm:w-full">
                      Zaplanuj pierwszą podróż
                    </Button>
                  </>
                )
              )}
            </Cover>
          )}
        </div>
        {(others.length > 0 || loading) && (
          <div className="relative -mt-8 rounded-t-[2.25rem] bg-fill pt-6 pb-10 sm:pt-7">
            <div className={`flex flex-col gap-8 sm:gap-9 ${WIDTH}`}>
              {loading && <LoadingTrips />}
              {group(next ? "Pozostałe" : "W trakcie planowania", planned)}
              {group("Minione", past)}
              <PhotoCredit photos={Object.values(photos)} className="px-2 text-muted sm:px-0" />
            </div>
          </div>
        )}
      </main>
    </div>
  );
}

/** The header, the text on the photo and the list begin at the same line. */
const WIDTH = "mx-auto w-full max-w-[110rem] px-3 sm:px-7";
const GRID =
  "grid gap-1 sm:grid-cols-[repeat(auto-fill,minmax(16.5rem,1fr))] sm:gap-x-5 sm:gap-y-7";
const PILL = "glass rounded-full pr-3.5 pl-2 sm:pr-4.5 sm:pl-2.5";
const ACTION =
  "glass press flex min-h-11 items-center gap-2 rounded-full px-4.5 text-small font-semibold hover:bg-white";
const BOTTOM = "pb-[calc(1.625rem+var(--under,0rem))]";
/** On a phone the button lies under the text, so the shade is as wide as the photo. Elsewhere it belongs
 *  to the text: dark under all of it, however long, and gone 26rem further, so that a bright sun in the
 *  middle of the photo does not turn grey. */
const SHADE_ROW = "max-sm:shade";
const SHADE_TEXT =
  "sm:shade sm:[--bottom:calc(-1.625rem-var(--under,0rem))] sm:[--left:-50vw] sm:[--right:-26rem] sm:[--fade:linear-gradient(to_left,transparent,rgb(0_0_0/0.15)_7rem,rgb(0_0_0/0.5)_14rem,rgb(0_0_0/0.85)_21rem,black_26rem)]";
const TITLE = "text-[clamp(2.75rem,4.5vw,5rem)] leading-[1.02] font-semibold tracking-[-0.045em]";

type NextProps = { trip: TripSummary; today: string; onOpen: () => void };

function NextTrip({ trip, today, onOpen }: NextProps) {
  const photo = usePhoto(trip.destination);
  const [start] = useState(photoOfTheDay);
  const title = name(trip);
  const long = title.length > LONG;
  return (
    <section aria-label="Najbliższa podróż">
      <div className="absolute inset-0 -z-10 overflow-hidden">
        {photo === null ? (
          <StartPhoto photo={start} low />
        ) : (
          <Photo photo={photo} first sizes="100vw" />
        )}
      </div>
      <div className={`${BOTTOM} ${photo === undefined ? "" : SHADE_ROW}`}>
        <div
          className={`flex flex-wrap items-end justify-between gap-x-6 gap-y-4 max-sm:px-5 ${WIDTH}`}
        >
          <div className={`min-w-0 ${photo === undefined ? "" : SHADE_TEXT}`}>
            <h2
              className={`break-words ${long ? "text-title font-semibold" : TITLE}`}
            >
              {title}
            </h2>
            <p className="mt-2 font-medium text-pretty">
              {countdown(trip, today)}, {facts(trip)}
            </p>
          </div>
          <div className="flex flex-col gap-2.5 max-sm:w-full sm:items-end">
            {/* Or a photo of another place would pass for this one. */}
            {photo === null && <StartPhotoCredit photo={start} className="max-sm:order-last" />}
            <PhotoCredit
              photos={[photo]}
              className="max-sm:order-last sm:glass-dark sm:rounded-full sm:px-3.5 sm:py-1.5"
            />
            <Button onClick={onOpen} className="text-ink outline-white">
              Otwórz podróż
            </Button>
          </div>
        </div>
      </div>
    </section>
  );
}

/** Longer titles are smaller. */
const LONG = 16;

/** With no trip ahead there is the photo from the start screen. */
function Cover({ children }: { children: React.ReactNode }) {
  const [photo] = useState(photoOfTheDay);
  return (
    <>
      <div className="absolute inset-0 -z-10 overflow-hidden">
        <StartPhoto photo={photo} low />
      </div>
      <div className={`${BOTTOM} ${SHADE_ROW}`}>
        <div className={`relative max-sm:px-5 ${WIDTH}`}>
          <div className={`w-fit max-sm:w-full ${SHADE_TEXT}`}>
            <h1 className={TITLE}>Moje podróże</h1>
            {children}
          </div>
          <StartPhotoCredit photo={photo} className="absolute right-7 bottom-1 max-sm:hidden" />
        </div>
      </div>
    </>
  );
}

type SavedProps = {
  trip: TripSummary;
  current: boolean;
  onOpen: () => void;
  onPhoto: (photo: PhotoData) => void;
};

function SavedTrip({ trip, current, onOpen, onPhoto }: SavedProps) {
  const photo = usePhoto(trip.destination);
  return (
    <li>
      <button
        type="button"
        onClick={onOpen}
        aria-current={current || undefined}
        className="press flex w-full items-center gap-3.5 rounded-card p-2 text-left hover:bg-white max-sm:min-h-23 sm:-m-2 sm:block sm:w-[calc(100%+1rem)]"
      >
        <span className="relative block size-19 shrink-0 overflow-hidden rounded-[1.25rem] sm:h-52 sm:w-full lg:h-40">
          {photo === null ? (
            <span className="grid size-full place-items-center bg-[#e6e6ea] text-muted">
              <Icon name="pin" size={28} weight={1.6} />
            </span>
          ) : (
            <Photo photo={photo} sizes="(min-width: 40rem) 24rem, 5rem" onShow={onPhoto} />
          )}
        </span>
        <span className="block min-w-0 flex-1 sm:mt-3 sm:px-1">
          <span className="line-clamp-2 font-semibold break-words sm:text-card">{name(trip)}</span>
          <span className="block text-small text-soft sm:mt-0.5">
            {facts(trip)}
            {trip.chosen && ", wybrany wariant"}
          </span>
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
      <div className="mb-3.5 h-7 w-44 rounded-lg bg-[#e6e6ea]" />
      <div className={GRID}>
        {[1, 2, 3].map((card) => (
          <div key={card} className="h-19 rounded-[1.25rem] bg-[#e6e6ea] sm:h-52 lg:h-40" />
        ))}
      </div>
    </div>
  );
}

function facts(trip: TripSummary): string {
  const { departure_date: start, return_date: end, people } = trip;
  const when = start && end ? days(start, end) : start ? `od ${day(start)}` : "Bez dat";
  return [when, people && plural(people, "osoba", "osoby", "osób")].filter(Boolean).join(", ");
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
