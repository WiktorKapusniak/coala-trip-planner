import { checkedAt, day, money, nights, plural, safeUrl, time } from "@/lib/format";
import type { Proposal, Segment, StayOffer, Variant } from "@/lib/types";

const NAMES = { cheapest: "Najtańszy", sensible: "Rozsądny", comfortable: "Wygodny" };

export function ProposalCards({ proposal }: { proposal: Proposal }) {
  const airbnb = safeUrl(proposal.airbnb_url);
  return (
    <section aria-label="Propozycje podróży" className="flex flex-col gap-3">
      <div className="grid gap-4 md:grid-cols-3">
        {proposal.variants.map((variant) => (
          <VariantCard key={variant.kind} variant={variant} />
        ))}
      </div>
      <div className="text-sm text-muted">
        <p>
          Ceny za wszystkich razem, sprawdzone {checkedAt(proposal.created_at)}. U sprzedawcy mogą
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

function VariantCard({ variant }: { variant: Variant }) {
  const { flight, stay } = variant;
  return (
    <article className="flex flex-col overflow-hidden rounded-3xl border border-line bg-white">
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
            <Leg segments={flight.outbound} />
            {flight.inbound.length > 0 && <Leg segments={flight.inbound} />}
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
          {flight && <OfferLink label="Zobacz lot" offer={flight} />}
          <OfferLink label="Zobacz nocleg" offer={stay} />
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

function Leg({ segments }: { segments: Segment[] }) {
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
    </div>
  );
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
      className="flex items-baseline justify-between gap-3 rounded-2xl bg-sun px-4 py-3 text-sm hover:bg-[#ffcc00]"
    >
      <span>
        <span className="font-semibold">{label}</span> {offer.seller}
      </span>
      <span className="shrink-0 tabular-nums">{money(offer.total_price, offer.currency)}</span>
    </a>
  );
}
