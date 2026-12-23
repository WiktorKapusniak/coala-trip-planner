import { checkedAt, day, duration, money, nights, plural, safeUrl, time } from "@/lib/format";
import type { Kind, Proposal, Segment, StayOffer, Variant, Wait } from "@/lib/types";

const NAMES = { cheapest: "Najtańszy", sensible: "Rozsądny", comfortable: "Wygodny" };

type Props = {
  proposal: Proposal;
  chosen?: Kind;
  onChoose?: (message: string, choice: Kind) => void;
};

export function ProposalCards({ proposal, chosen, onChoose }: Props) {
  const airbnb = safeUrl(proposal.airbnb_url);
  return (
    <section aria-label="Propozycje podróży" className="flex flex-col gap-3">
      <div className="grid gap-4 md:grid-cols-3">
        {proposal.variants.map((variant) => (
          <VariantCard
            key={variant.kind}
            variant={variant}
            chosen={variant.kind === chosen}
            onChoose={onChoose}
          />
        ))}
      </div>
      <div className="text-sm text-muted">
        <p>
          Ceny za wszystkich razem, sprawdzone {checkedAt(proposal.checked_at)}. U sprzedawcy mogą
          się zmienić.
        </p>
        {proposal.warnings.map((warning) => (
          <p key={warning}>{warning}.</p>
        ))}
        {airbnb && (
          <a href={airbnb} target="_blank" rel="noreferrer" className="underline">
            Porównaj z Airbnb na te same daty
          </a>
        )}
      </div>
    </section>
  );
}

type CardProps = { variant: Variant; chosen: boolean; onChoose?: (message: string, choice: Kind) => void };

function VariantCard({ variant, chosen, onChoose }: CardProps) {
  const { flight, stay } = variant;
  return (
    <article
      className={`flex flex-col overflow-hidden rounded-3xl border bg-white ${
        chosen ? "border-ink ring-1 ring-ink" : "border-line"
      }`}
    >
      <StayPhoto stay={stay} />
      <div className="flex flex-1 flex-col gap-4 p-5">
        <header>
          <h2 className="font-medium">{NAMES[variant.kind]}</h2>
          <p className="text-3xl font-semibold tracking-tight tabular-nums">
            {money(variant.total_price, variant.currency)}
          </p>
          {variant.over_budget && (
            <p className="text-sm">
              {money(variant.over_budget, variant.currency)} ponad budżet
            </p>
          )}
          <p className="mt-2 text-sm text-pretty text-muted">{variant.why}</p>
        </header>

        {flight && (
          <div className="flex flex-col gap-2 border-t border-line pt-4 text-sm">
            <Leg segments={flight.outbound} waits={flight.outbound_waits} />
            {flight.inbound.length > 0 && (
              <Leg segments={flight.inbound} waits={flight.inbound_waits} />
            )}
            <AirlineLinks links={variant.airline_links} />
          </div>
        )}

        <div className="border-t border-line pt-4 text-sm">
          <h3 className="text-base font-medium">{stay.name}</h3>
          <p className="text-muted">
            {day(stay.check_in)} – {day(stay.check_out)}, {nights(stay.check_in, stay.check_out)}
          </p>
          <p className="text-muted">{[rating(stay), stay.location_hint].filter(Boolean).join(", ")}</p>
        </div>

        <div className="mt-auto flex flex-col gap-2">
          {flight &&
            (flight.tickets.length ? (
              flight.tickets.map((ticket) => (
                <OfferLink
                  key={ticket.route}
                  label={`Bilet ${ticket.route}`}
                  offer={{ ...ticket, seller: flight.seller, currency: flight.currency }}
                />
              ))
            ) : (
              <OfferLink label="Zobacz lot" offer={flight} />
            ))}
          <OfferLink label="Zobacz nocleg" offer={stay} />
          {chosen ? (
            <p className="py-3 text-center text-sm font-semibold">Wybrany wariant</p>
          ) : (
            onChoose && (
              <button
                onClick={() =>
                  onChoose(`Wybieram wariant ${NAMES[variant.kind].toLowerCase()}`, variant.kind)
                }
                className="rounded-2xl bg-sun px-4 py-3 text-sm font-semibold hover:bg-[#ffcc00]"
              >
                Wybieram
              </button>
            )
          )}
        </div>
      </div>
    </article>
  );
}

function StayPhoto({ stay }: { stay: StayOffer }) {
  const source = safeUrl(stay.image_url);
  return (
    <div className="h-36 bg-sun-soft">
      {source && (
        // A plain img: the photos live on the booking site and next/image would copy them here.
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={source}
          alt=""
          loading="lazy"
          referrerPolicy="no-referrer"
          className="size-full object-cover"
        />
      )}
    </div>
  );
}

/** The airline's own site is sometimes cheaper, so let the user compare with one click. */
function AirlineLinks({ links }: { links: Variant["airline_links"] }) {
  if (!links.length) return null;
  return (
    <p className="text-muted">
      Porównaj u przewoźnika:{" "}
      {links.map((link, index) => (
        <span key={index}>
          {index > 0 && ", "}
          <a
            href={safeUrl(link.url)}
            target="_blank"
            rel="noreferrer"
            className="whitespace-nowrap underline"
          >
            {link.airline} {link.route}
          </a>
        </span>
      ))}
    </p>
  );
}

function Leg({ segments, waits }: { segments: Segment[]; waits: Wait[] }) {
  const first = segments[0];
  const last = segments[segments.length - 1];
  const stops = segments.length - 1;
  const carriers = [...new Set(segments.map((s) => s.carrier))].join(", ");
  const nextDay = last.arrival.slice(0, 10) > first.departure.slice(0, 10);
  return (
    <div>
      <p className="font-medium tabular-nums">
        {day(first.departure)}, {time(first.departure)} {first.from_airport} – {time(last.arrival)}{" "}
        {last.to_airport}
        {nextDay && <span className="font-normal text-muted"> ({day(last.arrival)})</span>}
      </p>
      <p className="text-muted">
        {stops ? plural(stops, "przesiadka", "przesiadki", "przesiadek") : "Bez przesiadek"},{" "}
        {carriers}
      </p>
      {waits.map((wait, index) => (
        <p key={index} className={isTiring(wait) ? "font-medium" : "text-muted"}>
          {describeWait(wait)}
        </p>
      ))}
    </div>
  );
}

const isTiring = (wait: Wait) => wait.overnight || wait.airport !== wait.next_airport;

function describeWait(wait: Wait): string {
  const change =
    wait.airport === wait.next_airport
      ? `Czekanie w ${wait.airport}`
      : `Zmiana lotniska ${wait.airport} na ${wait.next_airport}`;
  return `${change}, ${duration(wait.minutes)}${wait.overnight ? ", w nocy" : ""}`;
}

function rating(stay: StayOffer): string {
  const parts = [];
  if (stay.stars) parts.push(plural(stay.stars, "gwiazdka", "gwiazdki", "gwiazdek"));
  if (stay.rating) parts.push(`ocena ${stay.rating.toLocaleString("pl-PL")}`);
  return parts.join(", ");
}

type Linked = { url: string; seller: string; total_price: string; currency: string };

function OfferLink({ label, offer }: { label: string; offer: Linked }) {
  return (
    <a
      href={safeUrl(offer.url)}
      target="_blank"
      rel="noreferrer"
      className="flex items-baseline justify-between gap-3 rounded-2xl bg-mist px-4 py-3 text-sm hover:bg-line"
    >
      <span>
        <span className="font-semibold">{label}</span> {offer.seller}
      </span>
      <span className="shrink-0 tabular-nums">{money(offer.total_price, offer.currency)}</span>
    </a>
  );
}
