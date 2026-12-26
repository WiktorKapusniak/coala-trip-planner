import { day, duration, plural, time } from "@/lib/format";
import type { FlightOffer, Segment, Wait } from "@/lib/types";

/** Both ways as two time lines. `full` adds the airlines and every wait between the flights. */
export function Legs({ flight, full = false }: { flight: FlightOffer; full?: boolean }) {
  return (
    <div className="flex flex-col gap-3">
      <Leg segments={flight.outbound} waits={flight.outbound_waits} full={full} />
      {flight.inbound.length > 0 && (
        <Leg segments={flight.inbound} waits={flight.inbound_waits} full={full} />
      )}
    </div>
  );
}

function Leg({ segments, waits, full }: { segments: Segment[]; waits: Wait[]; full: boolean }) {
  const first = segments[0];
  const last = segments[segments.length - 1];
  const stops = segments.length - 1;
  const nextDay = last.arrival.slice(0, 10) > first.departure.slice(0, 10);
  const carriers = [...new Set(segments.map((segment) => segment.carrier))].join(", ");
  return (
    <div>
      <p className="flex items-center gap-2 font-semibold tabular-nums">
        {time(first.departure)}
        <Line />
        <span className="text-note font-normal whitespace-nowrap text-muted">
          {stops ? plural(stops, "przesiadka", "przesiadki", "przesiadek") : "bez przesiadek"}
        </span>
        <Line />
        {time(last.arrival)}
      </p>
      <p className="mt-px grid grid-cols-[1fr_auto_1fr] gap-2 text-note text-muted">
        <span>{first.from_airport}</span>
        <span>{day(first.departure)}</span>
        <span className="text-right">
          {last.to_airport}
          {nextDay && `, ${day(last.arrival)}`}
        </span>
      </p>
      {full && (
        <p className="mt-1 text-small text-soft">
          {[carriers, ...waits.map(describeWait)].join(". ")}
        </p>
      )}
    </div>
  );
}

const Line = () => <span aria-hidden className="h-px min-w-2 flex-1 bg-ink/20" />;

export const isTiring = (wait: Wait) => wait.overnight || wait.airport !== wait.next_airport;

export function describeWait(wait: Wait): string {
  const length = duration(wait.minutes);
  if (wait.airport !== wait.next_airport)
    return `Zmiana lotniska ${wait.airport} na ${wait.next_airport}, ${length}${wait.overnight ? ", w nocy" : ""}`;
  return `${wait.overnight ? "Noc na lotnisku" : "Czekanie w"} ${wait.airport}, ${length}`;
}
