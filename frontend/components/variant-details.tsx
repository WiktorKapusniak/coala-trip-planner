import { Fragment } from "react";
import {
  checkedAt as checked,
  cityOf,
  day,
  days,
  duration,
  money,
  nights,
  plural,
  safeUrl,
  weekday,
} from "@/lib/format";
import { hoursOf, nameOf, priceOf, staysOf } from "@/lib/route";
import { describeStay, whereabouts } from "@/lib/stay";
import type { RideOffer, StayOffer, Tour, Variant } from "@/lib/types";
import { Dialog } from "./dialog";
import { HireDetails } from "./hire";
import { Icon } from "./icon";
import { Legs } from "./legs";
import { OfferLink } from "./offer-link";
import { RoadDetails } from "./road";
import { SellerPhoto } from "./seller-photo";
import { Conditions, ExtraMoney, Facts, NAMES, Rating } from "./variant-parts";

type Props = {
  variant: Variant;
  /** Day tours in the trip, when this variant is the chosen one. */
  outings: Tour[];
  checkedAt: string;
  onClose: () => void;
  /** The button that chooses the variant. */
  children: React.ReactNode;
};

/** Everything about one variant, with the links to the sellers. */
export function VariantDetails({ variant, outings, checkedAt, onClose, children }: Props) {
  const { flight, stay, after, tour, rides, road, hire } = variant;
  const stays = staysOf(variant);
  const name = NAMES[variant.kind];
  return (
    <Dialog label={`Wariant ${name.toLowerCase()}`} onClose={onClose}>
      <div className="min-h-0 overflow-y-auto overscroll-contain px-5 pt-5 pb-3 sm:px-7 sm:pt-6">
        <h2 className="pr-14 text-card font-semibold">{name}</h2>
        <p className="mt-0.5 text-price font-semibold tabular-nums">
          {money(variant.total_price, variant.currency)}
        </p>
        <p className="mt-1.5 text-small text-pretty text-soft">{variant.why}</p>
        <ExtraMoney variant={variant} />

        {flight && (
          <div className="mt-4 rounded-[1.375rem] bg-fill p-4">
            <Legs flight={flight} full />
          </div>
        )}

        {hire && <HireDetails hire={hire} />}

        {road && <RoadDetails road={road} />}

        {stays.length ? (
          <>
            <div className="pt-4">
              <Facts variant={variant} />
            </div>
            {stays.map((one, index) => (
              <Fragment key={index}>
                {rides[index - 1] && <Ride ride={rides[index - 1]} />}
                <Stay stay={one} withConditions />
              </Fragment>
            ))}
          </>
        ) : (
          <>
            <Stay stay={stay} />
            <Facts variant={variant} />
          </>
        )}
        {tour && (
          <div className="border-t border-line py-4">
            <h3 className="font-semibold text-pretty">{tour.name}</h3>
            <p className="text-small text-pretty text-soft">
              {tour.start && `Od ${day(tour.start)}, `}
              {plural(tour.days, "dzień", "dni", "dni")}
              {tour.extra && `. Nie w cenie: ${tour.extra}`}
            </p>
          </div>
        )}
        {after && <Stay stay={after} />}

        <div className="divide-y divide-line border-t border-line">
          {flight &&
            (flight.tickets.length ? (
              flight.tickets.map((ticket) => (
                <OfferLink
                  key={ticket.route}
                  label={`Bilet ${ticket.route}`}
                  offer={{
                    ...ticket,
                    seller: ticket.seller || flight.seller,
                    currency: flight.currency,
                  }}
                />
              ))
            ) : (
              <OfferLink label="Zobacz lot" offer={flight} />
            ))}
          {hire && <OfferLink label={`Wynajem auta ${hire.name}`} offer={hire} />}
          {stays.map((one, index) => (
            <Fragment key={index}>
              {rides[index - 1] && !rides[index - 1].in_road && (
                <OfferLink
                  label={nameOf(rides[index - 1])}
                  offer={rides[index - 1]}
                  price={priceOf(rides[index - 1])}
                />
              )}
              <OfferLink label={`Nocleg ${cityOf(one.city ?? one.name)}`} offer={one} />
            </Fragment>
          ))}
          {!stays.length && (
            <OfferLink label={after ? "Pierwszy nocleg" : "Zobacz nocleg"} offer={stay} />
          )}
          {tour && <OfferLink label="Zobacz wycieczkę" offer={tour} />}
          {after && <OfferLink label="Drugi nocleg" offer={after} />}
          {outings.map((card) => (
            <OfferLink key={card.number} label={card.name} offer={card} />
          ))}
        </div>
        <OtherPrices prices={variant.other_prices} currency={variant.currency} />
        <AirlineLinks links={variant.airline_links} />
        <p className="py-2 text-note text-pretty text-muted">
          Sprawdzone {checked(checkedAt)}. U sprzedawcy cena może się zmienić.
        </p>
      </div>
      <div className="flex flex-col gap-1 border-t border-line p-4 empty:hidden sm:px-7">
        {children}
      </div>
    </Dialog>
  );
}

function Ride({ ride }: { ride: RideOffer }) {
  const about = [
    hoursOf(ride),
    ride.departure && duration(ride.minutes),
    ride.changes != null &&
      (ride.changes
        ? plural(ride.changes, "przesiadka", "przesiadki", "przesiadek")
        : "bez przesiadek"),
    ride.seller,
  ];
  return (
    <div className="flex gap-3 rounded-[1.375rem] bg-fill p-4">
      <Icon name={ride.mode} size={24} weight={1.8} />
      <div className="min-w-0 flex-1 text-small">
        <h3 className="text-body font-semibold text-pretty">{nameOf(ride)}</h3>
        <p className="text-pretty text-soft">
          {[weekday(ride.day), ...about].filter(Boolean).join(", ")}
        </p>
        {(ride.from_place || ride.to_place) && (
          <p className="text-pretty text-soft">
            {[ride.from_place, ride.to_place].filter(Boolean).join(" – ")}
          </p>
        )}
        <p className="mt-1 font-semibold tabular-nums">{priceOf(ride)}</p>
      </div>
    </div>
  );
}

function Stay({ stay, withConditions = false }: { stay: StayOffer; withConditions?: boolean }) {
  return (
    <div className="pt-4 pb-3">
      <SellerPhoto url={stay.image_url} className="mb-4 aspect-video w-full rounded-[1.375rem] bg-fill">
        {null}
      </SellerPhoto>
      <div className="flex items-center gap-3">
        <Rating stay={stay} />
        <div className="min-w-0">
          <h3 className="font-semibold text-pretty">{stay.name}</h3>
          <p className="text-small text-pretty text-soft">
            {[describeStay(stay), whereabouts(stay)].filter(Boolean).join(", ")}
          </p>
        </div>
      </div>
      <p className="mt-2.5 text-small text-soft">
        {withConditions && stay.city && `${cityOf(stay.city)}, `}
        {days(stay.check_in, stay.check_out)}, {nights(stay.check_in, stay.check_out)}
      </p>
      {withConditions && <Conditions stay={stay} />}
    </div>
  );
}

/** The airline's own site is sometimes cheaper, so let the user compare with one click. */
function OtherPrices({
  prices,
  currency,
}: {
  prices: Variant["other_prices"];
  currency: string;
}) {
  if (!prices.length) return null;
  return (
    <div className="border-t border-line py-2">
      <h3 className="text-note text-muted">Te same loty gdzie indziej</h3>
      {prices.map((price) => (
        <a
          key={`${price.seller} ${price.route}`}
          href={safeUrl(price.url)}
          target="_blank"
          rel="noreferrer"
          className="-mx-2.5 flex min-h-11 items-center justify-between gap-3 rounded-tile px-2.5 py-2 hover:bg-fill"
        >
          <span className="min-w-0 text-pretty">
            {price.seller}
            {price.route && <span className="text-muted"> {price.route}</span>}
          </span>
          <span className="flex shrink-0 items-center gap-2 tabular-nums">
            {price.total_price ? money(price.total_price, currency) : "Sprawdź cenę"}
            <Icon name="out" size={16} className="text-muted" />
          </span>
        </a>
      ))}
    </div>
  );
}

function AirlineLinks({ links }: { links: Variant["airline_links"] }) {
  if (!links.length) return null;
  return (
    <p className="border-t border-line pt-1.5 text-small text-soft">
      Porównaj u przewoźnika:{" "}
      {links.map((link, index) => (
        <span key={index}>
          {index > 0 && ", "}
          <a
            href={safeUrl(link.url)}
            target="_blank"
            rel="noreferrer"
            className="inline-flex min-h-11 items-center whitespace-nowrap text-ink underline decoration-ink/30 underline-offset-4 hover:decoration-ink"
          >
            {link.airline} {link.route}
          </a>
        </span>
      ))}
    </p>
  );
}
