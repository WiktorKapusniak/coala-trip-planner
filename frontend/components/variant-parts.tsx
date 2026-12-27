import { money } from "@/lib/format";
import { withoutPrice } from "@/lib/route";
import { isDrawback } from "@/lib/stay";
import type { StayOffer, Variant } from "@/lib/types";
import { Icon, type IconName } from "./icon";
import { describeWait, isTiring } from "./legs";

/** What a card of a variant and its details have in common. */
export const NAMES = { cheapest: "Najtańszy", sensible: "Rozsądny", comfortable: "Wygodny" };

/** The code finds the differences, so the card never promises what is not in the offer. */
export function ExtraMoney({ variant }: { variant: Variant }) {
  if (!Number(variant.extra_price) || !variant.gains.length) return null;
  return (
    <p className="mt-1.5 text-small text-pretty text-soft">
      <span className="font-medium text-ink">
        {money(variant.extra_price!, variant.currency)} więcej niż najtańszy:
      </span>{" "}
      {variant.gains.join(", ")}
    </p>
  );
}

export function Rating({ stay }: { stay: StayOffer }) {
  return (
    <span className="grid size-12 shrink-0 place-items-center rounded-tile bg-white text-[1.1875rem] font-semibold tracking-[-0.02em] tabular-nums shadow-[0_0_0_0.5px_rgb(0_0_0/0.14)]">
      {stay.stay_type === "campsite" ? (
        <Icon name="tent" size={26} weight={1.8} />
      ) : (
        <Score rating={stay.rating} />
      )}
    </span>
  );
}

function Score({ rating }: Pick<StayOffer, "rating">) {
  return (
    <>
      <span className="sr-only">{rating ? "Ocena gości" : "Bez ocen gości"}</span>
      {rating ? rating.toLocaleString("pl-PL") : <span aria-hidden>–</span>}
    </>
  );
}

const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

type Fact = { icon: IconName; text: string; strong?: boolean };

/** What somebody would be cross about if they learned it after paying. */
function warningsOf(variant: Variant): Fact[] {
  const { flight, over_budget, currency, cautions } = variant;
  const found: Fact[] = [];
  if (over_budget)
    found.push({ icon: "warning", text: `${money(over_budget, currency)} ponad budżet` });
  for (const wait of [...(flight?.outbound_waits ?? []), ...(flight?.inbound_waits ?? [])])
    if (isTiring(wait))
      found.push({ icon: wait.overnight ? "moon" : "warning", text: describeWait(wait) });
  // Somebody who leaves a car at the first airport has to know this before choosing.
  const start = flight?.outbound[0].from_airport;
  const end = flight?.inbound.at(-1)?.to_airport;
  if (end && end !== start)
    found.push({ icon: "warning", text: `Wylot z ${start}, a powrót na ${end}` });
  const unpriced = withoutPrice(variant);
  if (unpriced) found.push({ icon: "warning", text: unpriced });
  const serious = found.map((fact) => ({ ...fact, strong: true }));
  return [...serious, ...cautions.map((text): Fact => ({ icon: "warning", text: capital(text) }))];
}

export function Facts({ variant }: { variant: Variant }) {
  // On a route every stay has its own conditions, and only the details have room for them.
  const conditions = variant.more.length ? [] : conditionsOf(variant.stay);
  return <FactList facts={[...warningsOf(variant), ...conditions]} className="pb-3" />;
}

export const Conditions = ({ stay }: { stay: StayOffer }) => (
  <FactList facts={conditionsOf(stay)} className="mt-2.5" />
);

const conditionsOf = (stay: StayOffer): Fact[] =>
  stay.conditions.map((text) => ({ icon: isDrawback(text) ? "close" : "check", text }));

export function Warnings({ variant }: { variant: Variant }) {
  const facts = warningsOf(variant);
  return facts.length > 0 && <FactList facts={facts} className="mt-2.5" />;
}

function FactList({ facts, className }: { facts: Fact[]; className: string }) {
  return (
    <span role="list" className={`flex flex-col gap-1.5 text-small ${className}`}>
      {facts.map(({ icon, text, strong }) => (
        <span role="listitem" key={text} className={`flex gap-2 ${strong ? "font-semibold" : ""}`}>
          <Icon name={icon} size={18} weight={2.2} className="mt-px" />
          {text}
        </span>
      ))}
    </span>
  );
}
