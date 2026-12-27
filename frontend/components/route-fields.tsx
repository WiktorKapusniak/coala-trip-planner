import { useState } from "react";
import { day, plural } from "@/lib/format";
import { isByRoad } from "@/lib/road";
import type { Brief, NoteEdit, Stop } from "@/lib/types";
import { Button, IconButton } from "./button";
import { Field, Stepper } from "./fields";

const MAX_STOPS = 8;
const MAX_NIGHTS = 30;

type Props = { brief: Brief; onChange: (edit: NoteEdit) => void };

/** One city, or the cities of a route in order with the nights in each of them. */
export function RouteFields({ brief, onChange }: Props) {
  const [stops, setStops] = useState(() => stopsOf(brief));
  const several = stops.length > 1;
  const total = stops.reduce((sum, stop) => sum + stop.nights, 0);
  const start = exactStart(brief);

  function update(next: Stop[]) {
    setStops(next);
    onChange(toEdit(brief, next));
  }

  const change = (index: number, stop: Partial<Stop>) =>
    update(stops.with(index, { ...stops[index], ...stop }));

  function rename(index: number, city: string) {
    // The way that was agreed led to and from the old city.
    update(
      stops.map((stop, other) => ({
        ...stop,
        city: other === index ? city : stop.city,
        by: other === index || other === index + 1 ? null : stop.by,
      })),
    );
  }

  function add() {
    // The new city takes nights from the longest stay, so the trip does not get longer by itself.
    const longest = stops.findIndex((s) => s.nights === Math.max(...stops.map((x) => x.nights)));
    const taken = Math.floor(stops[longest].nights / 2);
    const shorter = stops.with(longest, {
      ...stops[longest],
      nights: stops[longest].nights - taken,
    });
    update([...shorter, { city: "", nights: Math.max(1, taken), by: null }]);
  }

  const remove = (index: number) =>
    update(
      stops
        .map((stop, other) => (other === index + 1 ? { ...stop, by: null } : stop))
        .filter((_, other) => other !== index),
    );

  return (
    <div className="flex flex-col gap-4">
      <ol className="flex flex-col gap-5">
        {stops.map((stop, index) => (
          <li key={index} className="flex flex-col gap-1">
            <div className="flex items-end gap-1">
              <Field
                label={several ? `${index + 1}. miasto` : "Miasto"}
                autoFocus={index === stops.length - 1}
                required
                minLength={2}
                maxLength={100}
                value={stop.city}
                onChange={(event) => rename(index, event.target.value)}
              />
              {several && (
                <IconButton
                  icon="close"
                  label={`Usuń z trasy: ${stop.city || `${index + 1}. miasto`}`}
                  size={18}
                  onClick={() => remove(index)}
                  className="hover:bg-fill"
                />
              )}
            </div>
            {several && (
              <Stepper
                label="Noce"
                value={stop.nights}
                min={1}
                max={MAX_NIGHTS}
                onChange={(nights) => change(index, { nights })}
              />
            )}
          </li>
        ))}
      </ol>
      {several && (
        <p className="text-small text-pretty text-soft">
          Razem {plural(total, "noc", "noce", "nocy")}
          {start && `, powrót ${day(shift(start, total))}`}.{" "}
          {isByRoad(brief.transport)
            ? "Drogę liczę z domu do pierwszego miasta i z ostatniego do domu."
            : "Przylot do pierwszego miasta, powrót z ostatniego."}
        </p>
      )}
      {stops.length < MAX_STOPS && (
        <Button type="button" plain onClick={add}>
          Dodaj kolejne miasto
        </Button>
      )}
    </div>
  );
}

/** What is sent when the user changes nothing. */
export function toEdit(brief: Brief, stops: Stop[] = stopsOf(brief)): NoteEdit {
  const route = stops.map((stop) => ({ ...stop, city: stop.city.trim() }));
  if (route.length === 1 && !brief.route.length) return { destination: route[0].city };
  const start = exactStart(brief);
  // One city left is still sent as a route: the server makes a plain destination of it.
  if (route.length === 1 || !start) return { route };
  const total = route.reduce((sum, stop) => sum + stop.nights, 0);
  return { route, departure_date: start, return_date: shift(start, total) };
}

function stopsOf({ route, destination, departure_date, return_date, nights }: Brief): Stop[] {
  if (route.length) return route;
  const length =
    departure_date && return_date
      ? Math.round((Date.parse(return_date) - Date.parse(departure_date)) / DAY)
      : (nights ?? 3);
  return [{ city: destination ?? "", nights: Math.min(length, MAX_NIGHTS), by: null }];
}

/** The first day, when the days are settled and the nights decide about the way back. */
const exactStart = ({ period, departure_date, return_date }: Brief) =>
  !period && departure_date && return_date ? departure_date : null;

const DAY = 86_400_000;
const shift = (date: string, days: number) =>
  new Date(Date.parse(date) + days * DAY).toISOString().slice(0, 10);
