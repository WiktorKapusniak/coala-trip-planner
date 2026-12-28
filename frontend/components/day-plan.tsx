"use client";

import { useState } from "react";
import { cityOf, safeUrl, weekday } from "@/lib/format";
import type { Plan, PlanItem } from "@/lib/types";
import { usePhoto } from "@/lib/use-photo";
import { Icon } from "./icon";
import { PdfButton } from "./pdf-button";
import { Photo, PhotoCredit } from "./photo";

type Props = {
  plan: Plan;
  /** The city as on the cards, such as "Katania, Włochy". */
  place: string | null;
  /** The conversation, given only with the plan that its PDF contains. */
  trip?: string;
};

/** One day at a time: the days on the left, or above the plan where there is little room. */
export function DayPlan({ plan, place, trip }: Props) {
  const [chosen, setChosen] = useState(0);
  const { days } = plan;
  // A shorter plan may replace a longer one.
  const index = Math.min(chosen, days.length - 1);
  const one = days[index];
  // On a route every day has its own town.
  const near = one?.town ?? place;
  const photo = usePhoto(one?.sight ?? null, near ?? undefined);
  if (!one) return null;
  const withPhoto = Boolean(one.sight) && photo !== null;
  return (
    <section
      aria-label="Plan dni"
      className="flex flex-1 flex-col gap-4 @3xl:flex-row @3xl:items-start @3xl:gap-5"
    >
      <div
        role="group"
        aria-label="Dni podróży"
        className="sticky top-3 z-10 hidden w-[clamp(15rem,30%,20rem)] shrink-0 flex-col gap-1 @3xl:flex"
      >
        {days.map((day, number) => (
          <button
            key={day.day}
            type="button"
            onClick={() => setChosen(number)}
            aria-pressed={number === index}
            className="press group flex min-h-13 items-center gap-3 rounded-row px-3.5 py-1.5 text-left hover:bg-fill aria-pressed:bg-ink aria-pressed:text-white"
          >
            <DayNumber date={day.day} />
            <span className="font-medium text-pretty">{day.title}</span>
          </button>
        ))}
      </div>

      <div
        role="group"
        aria-label="Dni podróży"
        className="flex gap-0.5 overflow-x-auto rounded-card bg-fill p-1 [scrollbar-width:none] @3xl:hidden"
      >
        {days.map((day, number) => (
          <button
            key={day.day}
            type="button"
            onClick={() => setChosen(number)}
            aria-pressed={number === index}
            aria-label={weekday(day.day)}
            className="press group min-h-14 min-w-10.5 flex-1 rounded-[1.375rem] text-center aria-pressed:bg-ink aria-pressed:text-white"
          >
            <DayNumber date={day.day} small />
          </button>
        ))}
      </div>

      <div className="flex min-w-0 flex-1 flex-col">
        <div
          className={`relative isolate flex shrink-0 flex-col justify-end overflow-hidden rounded-card ${
            withPhoto ? "h-59 text-white lg:h-[clamp(9rem,19vh,15rem)] lg:[--reach:2rem] lg:[--rise:3rem]" : "bg-fill"
          }`}
        >
          {withPhoto && (
            <div className="absolute inset-0 -z-10">
              <Photo photo={photo} sizes="(min-width: 64rem) 50vw, 100vw" />
            </div>
          )}
          <div className={`px-5 pb-5 lg:pb-3.5 ${photo ? "shade" : "pt-5"}`}>
            <p className="text-small font-medium">
              {weekday(one.day)}
              {one.town && `, ${cityOf(one.town)}`}
            </p>
            <h2 className="mt-0.5 text-head font-semibold text-pretty">
              {one.title}
            </h2>
          </div>
        </div>
        <ol className="divide-y divide-line px-1 pt-1.5">
          {one.items.map((item, number) => (
            <Item key={`${index}-${number}`} item={item} />
          ))}
        </ol>
        <div className="mt-auto flex flex-wrap items-center justify-between gap-x-6 gap-y-4 border-t border-line px-1 pt-4 lg:pt-3">
          <div className="max-w-[32em] text-note text-pretty text-muted">
            <p>Miejsca podpowiada AI. Przed wyjściem sprawdź godziny otwarcia i bilety.</p>
            {withPhoto && <PhotoCredit photos={[photo]} />}
          </div>
          {trip && <PdfButton id={trip} className="max-sm:w-full" />}
        </div>
      </div>
      <span className="sr-only" aria-live="polite">
        {near && cityOf(near)}, {weekday(one.day)}: {one.title}
      </span>
    </section>
  );
}

function DayNumber({ date, small = false }: { date: string; small?: boolean }) {
  return (
    <span className={small ? "block" : "w-10.5 shrink-0"}>
      <span
        className={`block font-semibold tabular-nums ${small ? "leading-5.5" : "text-card leading-5.5"}`}
      >
        {Number(date.slice(8))}
      </span>
      <span
        className={`block text-muted group-aria-pressed:text-white/80 ${small ? "text-xs" : "text-note"}`}
      >
        {shortWeekday(date)}
      </span>
    </span>
  );
}

function Item({ item }: { item: PlanItem }) {
  const map = safeUrl(item.map_url);
  return (
    <li className="flex items-start gap-3.5 py-3.5 sm:gap-5 lg:py-2.5">
      <span className="w-12 shrink-0 font-semibold tabular-nums sm:w-14">{item.hour}</span>
      <div className="min-w-0 flex-1">
        <p className="flex max-w-[40em] gap-2 text-pretty">
          {item.ride && <Icon name={item.ride} weight={1.8} className="mt-0.5" />}
          {item.what}
        </p>
        {item.place && <p className="text-small text-soft">{item.place}</p>}
        {item.note && <p className="text-small text-pretty text-soft">{item.note}</p>}
      </div>
      {map && (
        <a
          href={map}
          target="_blank"
          rel="noreferrer"
          aria-label={`${item.place} na mapie`}
          title="Pokaż na mapie"
          className="press grid size-11 shrink-0 place-items-center rounded-full bg-fill hover:bg-ink/10"
        >
          <Icon name="pin" weight={1.8} />
        </a>
      )}
    </li>
  );
}

/** "2027-05-02" -> "niedz." */
const shortWeekday = (date: string) =>
  new Date(`${date}T12:00:00`).toLocaleDateString("pl-PL", { weekday: "short" });
