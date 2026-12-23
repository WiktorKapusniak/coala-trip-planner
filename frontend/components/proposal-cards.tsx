import { checkedAt, day, duration, money, nights, plural, safeUrl, time } from "@/lib/format";
import type {
  ChatView,
  FlightOffer,
  Kind,
  Proposal,
  Segment,
  StayOffer,
  StayType,
  Variant,
  Wait,
} from "@/lib/types";
import { Button } from "./button";
import { OfferLink } from "./offer-link";
import { PdfButton } from "./pdf-button";

const NAMES = { cheapest: "Najtańszy", sensible: "Rozsądny", comfortable: "Wygodny" };

const TYPES: Record<StayType, string> = {
  hotel: "hotel",
  aparthotel: "aparthotel",
  apartment: "apartament",
  guesthouse: "pensjonat",
  hostel: "hostel",
  resort: "ośrodek wypoczynkowy",
};

type Props = {
  /** The conversation, for the PDF of the chosen variant. */
  trip: string;
  proposal: Proposal;
  chosen?: ChatView["chosen"];
  /** Day tours in the trip. They belong to the chosen variant. */
  outings: ChatView["outings"];
  onChoose?: (message: string, choice: Kind) => void;
};

export function ProposalCards({ trip, proposal, chosen, outings, onChoose }: Props) {
  const airbnb = safeUrl(proposal.airbnb_url);
  return (
    <section aria-label="Propozycje podróży" className="flex flex-col gap-4">
      {/* One sheet of glass. The shared rows keep the same facts next to each other. */}
      <div className="glass-panel swipe grid w-fit max-w-full scroll-px-2.5 auto-cols-[min(88%,21rem)] grid-flow-col grid-rows-[repeat(4,auto)] rounded-[2.25rem] p-2.5 lg:auto-cols-[minmax(0,24rem)]">
        {proposal.variants.map((variant) => (
          <VariantCard
            key={variant.kind}
            trip={trip}
            variant={variant}
            chosen={variant.kind === chosen?.kind ? chosen : undefined}
            outings={outings}
            onChoose={onChoose}
          />
        ))}
      </div>
      <div className="max-w-prose text-[0.9375rem] text-pretty text-muted">
        <p>
          Ceny za wszystkich razem, sprawdzone {checkedAt(proposal.checked_at)}. U sprzedawcy mogą
          się zmienić.
        </p>
        {proposal.warnings.map((warning) => (
          <p key={warning}>{warning}.</p>
        ))}
        {airbnb && (
          <a href={airbnb} target="_blank" rel="noreferrer" className="inline-block py-2 text-ink underline decoration-1 underline-offset-4">
            Porównaj z Airbnb na te same daty
          </a>
        )}
      </div>
    </section>
  );
}

type CardProps = {
  trip: string;
  variant: Variant;
  chosen?: Props["chosen"];
  outings: Props["outings"];
  onChoose?: Props["onChoose"];
};

function VariantCard({ trip, variant, chosen, outings, onChoose }: CardProps) {
  const { flight, stay, after, tour } = variant;
  return (
    <article
      className={`row-span-full grid grid-rows-subgrid rounded-[1.75rem] px-4 pt-5 pb-4 ring-ink sm:px-5.5 ${
        variant.kind === "sensible" ? "bg-white shadow-[0_26px_44px_-28px_rgb(84_66_0/0.45)]" : ""
      } ${chosen ? "ring-2" : ""}`}
    >
      <header className="pb-4">
        <h2 className="text-[1.6875rem] leading-[1.1] font-semibold tracking-[-0.03em]">
          {NAMES[variant.kind]}
        </h2>
        <p className="mt-1 text-[2.625rem] leading-[1.1] font-semibold tracking-[-0.04em] tabular-nums">
          {money(variant.total_price, variant.currency)}
        </p>
        {variant.over_budget && (
          <p className="mt-1.5 w-fit rounded-lg bg-sun-soft px-2 py-0.5 text-[0.9375rem] font-medium">
            {money(variant.over_budget, variant.currency)} ponad budżet
          </p>
        )}
        <p className="mt-2.5 text-[0.9375rem] text-pretty">{variant.why}</p>
        <ExtraMoney variant={variant} />
      </header>

      {/* Stays empty without a flight, so that the rows below still match. */}
      <div className={flight ? "flex flex-col gap-3 border-t border-line py-4" : ""}>
        {flight && (
          <>
            <Leg segments={flight.outbound} waits={flight.outbound_waits} />
            {flight.inbound.length > 0 && (
              <Leg segments={flight.inbound} waits={flight.inbound_waits} />
            )}
            <OtherAirport flight={flight} />
            <AirlineLinks links={variant.airline_links} />
          </>
        )}
      </div>

      <div className="border-t border-line py-4">
        <StayPhoto kind={variant.kind} stay={stay} />
        <Stay stay={stay} />
        {tour && (
          <div className="mt-3">
            <h3 className="font-medium text-pretty">{tour.name}</h3>
            <p className="text-[0.9375rem] text-muted">
              {tour.start && `od ${day(tour.start)}, `}
              {plural(tour.days, "dzień", "dni", "dni")}
            </p>
            {tour.extra && (
              <p className="text-[0.9375rem] text-pretty text-muted">Nie w cenie: {tour.extra}</p>
            )}
          </div>
        )}
        {after && (
          <div className="mt-3">
            <Stay stay={after} />
          </div>
        )}
      </div>

      <div className="flex flex-col">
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
        <OfferLink label={after ? "Pierwszy nocleg" : "Zobacz nocleg"} offer={stay} />
        {tour && <OfferLink label="Zobacz wycieczkę" offer={tour} />}
        {after && <OfferLink label="Drugi nocleg" offer={after} />}
        {chosen &&
          outings.cards.map((card) => (
            <OfferLink key={card.number} label={card.name} offer={card} />
          ))}
        <div className="mt-auto flex flex-col pt-3">
          {chosen ? (
            <>
              {outings.cards.length > 0 && (
                <p className="flex flex-wrap justify-between gap-x-3 rounded-xl bg-sun-soft px-3 py-2 font-medium">
                  <span>Razem z wycieczkami</span>
                  <span className="tabular-nums">
                    {money(chosen.total_price, variant.currency)}
                  </span>
                  {chosen.over_budget && (
                    <span className="w-full text-[0.9375rem] font-normal">
                      {money(chosen.over_budget, variant.currency)} ponad budżet
                    </span>
                  )}
                </p>
              )}
              <p className="py-3 text-center font-semibold">Wybrany wariant</p>
              <PdfButton id={trip} plain />
            </>
          ) : (
            onChoose && (
              <Button
                plain={variant.kind !== "sensible"}
                onClick={() =>
                  onChoose(`Wybieram wariant ${NAMES[variant.kind].toLowerCase()}`, variant.kind)
                }
              >
                Wybieram
              </Button>
            )
          )}
        </div>
      </div>
    </article>
  );
}

/** The code finds the differences, so the card never promises what is not in the offer. */
function ExtraMoney({ variant }: { variant: Variant }) {
  if (!Number(variant.extra_price) || !variant.gains.length) return null;
  return (
    <div className="mt-2.5 text-[0.9375rem]">
      <p className="font-medium">
        Za {money(variant.extra_price!, variant.currency)} więcej niż najtańszy
      </p>
      <ul className="mt-0.5 list-disc pl-4.5 text-muted">
        {variant.gains.map((gain) => (
          <li key={gain}>{gain}</li>
        ))}
      </ul>
    </div>
  );
}

function Stay({ stay }: { stay: StayOffer }) {
  return (
    <>
      <h3 className="font-medium text-pretty">{stay.name}</h3>
      <p className="text-[0.9375rem] text-muted">
        {day(stay.check_in)} – {day(stay.check_out)}, {nights(stay.check_in, stay.check_out)}
      </p>
      <p className="text-[0.9375rem] text-muted">
        {[describe(stay), stay.location_hint, beach(stay)].filter(Boolean).join(", ")}
      </p>
      {stay.conditions.length > 0 && (
        <p className="text-[0.9375rem] text-muted">{sentence(stay.conditions)}</p>
      )}
    </>
  );
}

/** A drawn house stands in when the seller sent no photo. */
function StayPhoto({ kind, stay }: { kind: Kind; stay: StayOffer }) {
  const source = safeUrl(stay.image_url);
  return (
    <div
      className="mb-3 h-36 overflow-hidden rounded-[1.125rem] bg-mist bg-cover bg-center"
      style={source ? undefined : { backgroundImage: `url(/scenes/stay-${kind}.svg)` }}
    >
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
    <p className="text-[0.9375rem] text-muted">
      Porównaj u przewoźnika:{" "}
      {links.map((link, index) => (
        <span key={index}>
          {index > 0 && ", "}
          <a
            href={safeUrl(link.url)}
            target="_blank"
            rel="noreferrer"
            className="inline-block whitespace-nowrap underline decoration-1 underline-offset-4"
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
        {nextDay && <>
            {" "}
            <span className="font-normal whitespace-nowrap text-muted">({day(last.arrival)})</span>
          </>}
      </p>
      <p className="text-[0.9375rem] text-muted">
        {stops ? plural(stops, "przesiadka", "przesiadki", "przesiadek") : "Bez przesiadek"},{" "}
        {carriers}
      </p>
      {waits.map((wait, index) => (
        <p key={index} className={`text-[0.9375rem] ${isTiring(wait) ? "font-medium" : "text-muted"}`}>
          {describeWait(wait)}
        </p>
      ))}
    </div>
  );
}

/** Somebody who leaves a car at the first airport has to know this before choosing. */
function OtherAirport({ flight }: { flight: FlightOffer }) {
  const start = flight.outbound[0].from_airport;
  const end = flight.inbound.at(-1)?.to_airport;
  if (!end || end === start) return null;
  return (
    <p className="text-[0.9375rem] font-medium">
      Wylot z {start}, a powrót na {end}
    </p>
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

function describe(stay: StayOffer): string {
  const parts = [];
  if (stay.stay_type) parts.push(TYPES[stay.stay_type]);
  if (stay.stars) parts.push(plural(stay.stars, "gwiazdka", "gwiazdki", "gwiazdek"));
  parts.push(stay.rating ? `ocena ${stay.rating.toLocaleString("pl-PL")}` : "bez ocen gości");
  const text = parts.join(", ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** A line on the map is shorter than a walk, so it is rounded and called approximate. */
function beach({ beach_m: metres }: StayOffer): string | null {
  if (metres == null) return null;
  if (metres < 1000) return `ok. ${Math.max(50, Math.round(metres / 50) * 50)} m do plaży`;
  const km = (metres / 1000).toLocaleString("pl-PL", { maximumFractionDigits: 1 });
  return `ok. ${km} km do plaży`;
}

/** "Bez śniadania" and "Oferta bezzwrotna" become "Bez śniadania, oferta bezzwrotna". */
function sentence(parts: string[]): string {
  return parts.map((p, i) => (i ? p[0].toLowerCase() + p.slice(1) : p)).join(", ");
}
