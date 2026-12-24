import { checkedAt as checked, day, money, nights, plural, safeUrl } from "@/lib/format";
import { describeStay, whereabouts } from "@/lib/stay";
import type { StayOffer, Tour, Variant } from "@/lib/types";
import { Dialog } from "./dialog";
import { Legs } from "./legs";
import { OfferLink } from "./offer-link";
import { SellerPhoto } from "./seller-photo";
import { ExtraMoney, Facts, NAMES, Rating } from "./variant-parts";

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
  const { flight, stay, after, tour } = variant;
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

        <Stay stay={stay} />
        <Facts variant={variant} />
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
                  offer={{ ...ticket, seller: flight.seller, currency: flight.currency }}
                />
              ))
            ) : (
              <OfferLink label="Zobacz lot" offer={flight} />
            ))}
          <OfferLink label={after ? "Pierwszy nocleg" : "Zobacz nocleg"} offer={stay} />
          {tour && <OfferLink label="Zobacz wycieczkę" offer={tour} />}
          {after && <OfferLink label="Drugi nocleg" offer={after} />}
          {outings.map((card) => (
            <OfferLink key={card.number} label={card.name} offer={card} />
          ))}
        </div>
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

function Stay({ stay }: { stay: StayOffer }) {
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
        {day(stay.check_in)} – {day(stay.check_out)}, {nights(stay.check_in, stay.check_out)}
      </p>
    </div>
  );
}

/** The airline's own site is sometimes cheaper, so let the user compare with one click. */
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
