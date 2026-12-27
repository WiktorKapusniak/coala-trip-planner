import { day, duration, nights, cityOf, roughMoney } from "@/lib/format";
import { hoursOf, MODES, noPrice, priceOf } from "@/lib/route";
import { whereabouts } from "@/lib/stay";
import type { RideMode, RideOffer, RouteCard, StayOffer } from "@/lib/types";
import { Icon } from "./icon";
import { Rating } from "./variant-parts";

/** The stays of a route with the way between them, from the first town to the last. */
export function RouteStays({ stays, rides }: { stays: StayOffer[]; rides: RideOffer[] }) {
  return (
    <ol className="flex flex-col">
      {stays.map((stay, index) => (
        <li key={stay.id + index}>
          {rides[index - 1] && (
            <Move
              mode={rides[index - 1].mode}
              text={`${MODES[rides[index - 1].mode]}, ${hoursOf(rides[index - 1])}`}
              price={`${day(rides[index - 1].day)}, ${priceOf(rides[index - 1])}`}
            />
          )}
          <div className="flex items-center gap-3">
            <Rating stay={stay} />
            <div className="min-w-0">
              <h3 className="font-semibold text-pretty">
                {cityOf(stay.city ?? "")}, {nights(stay.check_in, stay.check_out)}
              </h3>
              <p className="text-small text-pretty break-words text-soft">
                {[stay.name, whereabouts(stay)].filter(Boolean).join(", ")}
              </p>
            </div>
          </div>
        </li>
      ))}
    </ol>
  );
}

type MoveProps = { mode: RideMode; text: string; price: string };

/** One ride, on the line that joins two stops. */
export function Move({ mode, text, price }: MoveProps) {
  return (
    <p className="flex min-h-11 items-stretch gap-3 lg:min-h-9 text-small text-soft">
      <span aria-hidden className="flex w-12 shrink-0 flex-col items-center gap-1 text-ink">
        <span className="w-px flex-1 bg-ink/20" />
        <Icon name={mode} size={18} weight={1.8} />
        <span className="w-px flex-1 bg-ink/20" />
      </span>
      <span className="flex min-w-0 flex-1 flex-wrap items-center justify-between gap-x-3 py-2 lg:py-1">
        <span>{text}</span>
        <span className="tabular-nums">{price}</span>
      </span>
    </p>
  );
}

/** The same line for a rough idea: only how long it takes and what it costs. */
export const roughly = ({ mode, minutes, price, in_road }: RouteCard["rides"][number]) => ({
  text: `ok. ${duration(minutes)}`,
  price: in_road ? "" : price ? `ok. ${roughMoney(price)}` : noPrice(mode),
});
