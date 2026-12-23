import { checkedAt, duration, money, plural, safeUrl } from "@/lib/format";
import type { Pressed, Tour } from "@/lib/types";
import { Button } from "./button";
import { Scene } from "./scene";

type Props = {
  place: string | null;
  cards: Tour[];
  /** Offers that are already in the trip. */
  added: (string | undefined)[];
  onPress?: (message: string, pressed: Pressed) => void;
};

/** Tours and activities at the destination. On a phone the cards lie in one row to swipe. */
export function TourCards({ place, cards, added, onPress }: Props) {
  return (
    <section aria-label="Wycieczki na miejscu" className="flex flex-col gap-4">
      <ul className="glass-panel swipe grid w-fit max-w-full scroll-px-2.5 auto-cols-[min(88%,21rem)] grid-flow-col grid-rows-[repeat(3,auto)] gap-x-2.5 rounded-[2.25rem] p-2.5 lg:auto-cols-[minmax(0,22rem)]">
        {cards.map((card) => (
          <TourCard
            key={card.number}
            card={card}
            place={place}
            added={added.includes(card.offer_id)}
            onPress={onPress}
          />
        ))}
      </ul>
      <p className="max-w-prose text-[0.9375rem] text-pretty text-muted">
        Ceny to najtańsze opcje, sprawdzone {checkedAt(cards[0].checked_at)}. Zależą od dnia i
        wielkości grupy. Wolne miejsca i godzinę potwierdzisz u sprzedawcy.
      </p>
    </section>
  );
}

type CardProps = Pick<Props, "place" | "onPress"> & { card: Tour; added: boolean };

function TourCard({ card, place, added, onPress }: CardProps) {
  const image = safeUrl(card.image_url);
  const each = card.price_per_person !== card.total_price;
  return (
    <li
      className={`row-span-full grid grid-rows-subgrid rounded-[1.75rem] bg-white/70 px-4 pt-4 pb-4 ring-ink ${
        added ? "ring-2" : ""
      }`}
    >
      <header className="pb-4">
        {image ? (
          // A plain img: the photos live on the seller's site and next/image would copy them here.
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={image}
            alt=""
            loading="lazy"
            referrerPolicy="no-referrer"
            className="mb-3 h-40 w-full rounded-[1.125rem] bg-mist object-cover"
          />
        ) : (
          <div className="relative mb-3 h-40 overflow-hidden rounded-[1.125rem] bg-mist">
            <Scene place={place} className="absolute inset-0" />
          </div>
        )}
        <h2 className="text-[1.375rem] leading-[1.15] font-semibold tracking-[-0.02em] text-pretty">
          {card.name}
        </h2>
        <p className="mt-1 text-[0.9375rem] text-muted">{facts(card)}</p>
        <p className="mt-2.5 text-[0.9375rem] text-pretty">{card.why}</p>
      </header>

      <div className="border-t border-line py-4 text-[0.9375rem]">
        {card.extra && (
          <p className="text-pretty">
            <span className="font-medium">Nie w cenie:</span> {card.extra}
          </p>
        )}
        {card.warnings.map((warning) => (
          <p key={warning} className="mt-1.5 w-fit rounded-lg bg-sun-soft px-2 py-0.5 text-pretty">
            {warning}
          </p>
        ))}
        {card.excluded.length > 0 && (
          <details className="mt-1.5 text-muted">
            <summary className="w-fit cursor-pointer py-1 underline decoration-1 underline-offset-4">
              Słowami organizatora
            </summary>
            <ul className="list-disc pl-5 break-words">
              {card.excluded.map((text, index) => (
                <li key={index}>{text}</li>
              ))}
            </ul>
          </details>
        )}
      </div>

      <div className="flex flex-col">
        <p className="text-[1.6875rem] leading-tight font-semibold tracking-[-0.03em] tabular-nums">
          od {money(card.total_price, card.currency)}
        </p>
        {each && (
          <p className="text-[0.9375rem] text-muted tabular-nums">
            {money(card.price_per_person, card.currency)} za osobę
          </p>
        )}
        <a
          href={safeUrl(card.url)}
          target="_blank"
          rel="noreferrer"
          className="-mx-2 flex min-h-11 items-center gap-1.5 rounded-xl px-2 py-1.5 hover:bg-ink/5"
        >
          <span className="font-medium underline decoration-1 underline-offset-4">
            Zobacz wycieczkę
          </span>
          <span className="text-[0.9375rem] text-muted">{card.seller}</span>
        </a>
        <div className="mt-auto flex flex-col pt-3">
          {added && <p className="py-3 text-center font-semibold">W Twojej podróży</p>}
          {onPress && (
            <Button
              plain={added}
              onClick={() =>
                added
                  ? onPress(`Usuń wycieczkę: ${card.name}`, { drop_tour: card.number })
                  : onPress(`Dodaj wycieczkę: ${card.name}`, { tour: card.number })
              }
            >
              {added ? "Usuń" : "Dodaj do podróży"}
            </Button>
          )}
        </div>
      </div>
    </li>
  );
}

function facts(card: Tour): string {
  const length =
    card.days > 1
      ? plural(card.days, "dzień", "dni", "dni")
      : card.minutes && `do ${duration(card.minutes)}`;
  const rating =
    card.rating &&
    `ocena ${card.rating.toLocaleString("pl-PL")} (${plural(card.reviews ?? 0, "opinia", "opinie", "opinii")})`;
  return [
    length,
    rating,
    card.pickup && "odbiór z hotelu",
    card.free_cancellation && "darmowe odwołanie",
  ]
    .filter(Boolean)
    .join(", ");
}
