"use client";

import { useState } from "react";
import { day, plural, safeUrl, weekday } from "@/lib/format";
import type { Plan, PlanItem } from "@/lib/types";
import { PdfButton } from "./pdf-button";
import { Scene } from "./scene";

/** `trip` is the conversation, given only with the plan that its PDF contains. */
type Props = { plan: Plan; place: string | null; trip?: string };

/** One day at a time. The sun crosses the picture as the trip goes on. */
export function DayPlan({ plan, place, trip }: Props) {
  const [chosen, setChosen] = useState(0);
  const { days } = plan;
  // A shorter plan may replace a longer one.
  const index = Math.min(chosen, days.length - 1);
  const one = days[index];
  if (!one) return null;
  return (
    <section aria-label="Plan dni">
      <div className="relative h-80 overflow-hidden rounded-[2.125rem] ring-1 ring-ink/5 sm:h-105 sm:rounded-[2.5rem]">
        <Scene
          place={place}
          className="absolute inset-0"
          sun={`${68 + (22 * index) / Math.max(1, days.length - 1)}%`}
        />
        <div className="relative p-5 sm:p-8">
          <h2 className="text-[clamp(2.5rem,6.4vw,4.25rem)] leading-none font-semibold tracking-[-0.045em]">
            Plan dni
          </h2>
          <p className="mt-2.5">
            {day(days[0].day)} – {day(days[days.length - 1].day)},{" "}
            {plural(days.length, "dzień", "dni", "dni")}
          </p>
        </div>
      </div>

      <div className="glass-panel relative -mt-18 rounded-[1.75rem] p-4.5 sm:mx-6 sm:-mt-28 sm:rounded-4xl sm:p-6">
        <div
          role="group"
          aria-label="Dni podróży"
          className="-mx-2 -mt-2 mb-4 flex gap-1 overflow-x-auto p-1 [scrollbar-width:none]"
        >
          {days.map((other, number) => (
            <button
              key={other.day}
              onClick={() => setChosen(number)}
              aria-pressed={number === index}
              aria-label={weekday(other.day)}
              className="min-h-14.5 min-w-15 flex-[1_0_auto] rounded-[1.25rem] text-[0.9375rem] leading-tight hover:bg-ink/6 aria-pressed:bg-sun sm:min-w-18"
            >
              <strong className="block text-lg font-semibold">{Number(other.day.slice(8))}</strong>
              {shortWeekday(other.day)}
            </button>
          ))}
        </div>
        <h3 className="text-[1.75rem] leading-[1.15] font-semibold tracking-[-0.03em] text-pretty">
          {one.title}
        </h3>
        <p className="mt-1 text-muted">{weekday(one.day)}</p>
        <ol className="mt-3 divide-y divide-line">
          {one.items.map((item, number) => (
            <Item key={number} item={item} />
          ))}
        </ol>
        <p className="mt-3 mb-4 text-[0.9375rem] text-pretty text-muted">
          Miejsca pochodzą z wiedzy AI. Przed wyjściem sprawdź godziny otwarcia i bilety.
        </p>
        {trip && (
          <div className="sm:w-fit">
            <PdfButton id={trip} />
          </div>
        )}
      </div>
    </section>
  );
}

function Item({ item }: { item: PlanItem }) {
  const map = safeUrl(item.map_url);
  return (
    <li className="grid grid-cols-[3.25rem_minmax(0,1fr)] gap-x-3 py-3.5 sm:grid-cols-[4rem_minmax(0,1fr)]">
      <span className="font-semibold tabular-nums">{item.hour}</span>
      <div className="max-w-prose">
        <p className="text-pretty">{item.what}</p>
        {item.note && <p className="text-[0.9375rem] text-muted">{item.note}</p>}
        {map && (
          <a
            href={map}
            target="_blank"
            rel="noreferrer"
            className="inline-flex min-h-11 items-center text-[0.9375rem] underline decoration-1 underline-offset-4"
          >
            {item.place} na mapie
          </a>
        )}
      </div>
    </li>
  );
}

/** "2027-05-02" -> "niedz." */
const shortWeekday = (date: string) =>
  new Date(`${date}T12:00:00`).toLocaleDateString("pl-PL", { weekday: "short" });
