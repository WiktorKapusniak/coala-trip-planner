import { columnsFor } from "@/lib/cards";
import { checkedAt, duration, money, plural, safeUrl } from "@/lib/format";
import type { Pressed, Tour } from "@/lib/types";
import { Button } from "./button";
import { Icon } from "./icon";
import { SellerPhoto } from "./seller-photo";

type Props = {
  cards: Tour[];
  /** Offers that are already in the trip. */
  added: (string | undefined)[];
  /** An answer is being written, so the buttons wait. */
  busy: boolean;
  onPress?: (message: string, pressed: Pressed) => void;
};

/** Tours and activities at the destination. */
export function TourCards({ cards, added, busy, onPress }: Props) {
  return (
    <section aria-label="Wycieczki na miejscu" className="flex flex-col gap-4 lg:gap-3">
      <ul className={`grid gap-4 lg:gap-3 ${columnsFor(cards.length)}`}>
        {cards.map((card) => (
          <TourCard
            key={card.number}
            card={card}
            added={added.includes(card.offer_id)}
            busy={busy}
            onPress={onPress}
          />
        ))}
      </ul>
      <p className="max-w-[60em] px-1 text-note text-pretty text-muted">
        Ceny to najtańsze opcje, sprawdzone {checkedAt(cards[0].checked_at)}. Zależą od dnia i
        wielkości grupy. Wolne miejsca i godzinę potwierdzisz u sprzedawcy.
      </p>
    </section>
  );
}

type CardProps = Pick<Props, "busy" | "onPress"> & { card: Tour; added: boolean };

function TourCard({ card, added, busy, onPress }: CardProps) {
  const each = card.price_per_person !== card.total_price;
  return (
    <li
      className={`row-span-3 grid grid-rows-subgrid gap-0 rounded-card bg-fill p-2.5 ring-ink ${added ? "ring-2" : ""}`}
    >
      <header>
        <SellerPhoto url={card.image_url} className="aspect-3/2 w-full rounded-2xl lg:aspect-5/2 bg-ink/8">
          {null}
        </SellerPhoto>
        <h2 className="mt-3 px-2.5 text-card font-semibold text-pretty">{card.name}</h2>
        <p className="mt-1 px-2.5 text-small text-pretty text-soft">{facts(card)}</p>
        <p className="mt-2 px-2.5 text-small text-pretty">{card.why}</p>
      </header>

      <div className="flex flex-col gap-1.5 px-2.5 py-2.5 text-small">
        {card.extra && (
          <p className="flex gap-2 text-pretty">
            <Icon name="close" size={18} weight={2.2} className="mt-px" /> Nie w cenie: {card.extra}
          </p>
        )}
        {card.warnings.map((warning) => (
          <p key={warning} className="flex gap-2 font-semibold text-pretty">
            <Icon name="warning" size={18} weight={2.2} className="mt-px" /> {warning}
          </p>
        ))}
        {card.excluded.length > 0 && (
          <details className="text-soft">
            <summary className="flex min-h-11 w-fit items-center gap-1.5 font-medium text-ink">
              Słowami organizatora <Icon name="down" size={16} />
            </summary>
            <ul className="list-disc pl-5 break-words">
              {card.excluded.map((text, index) => (
                <li key={index}>{text}</li>
              ))}
            </ul>
          </details>
        )}
      </div>

      <div className="flex flex-col border-t border-line px-2.5 pt-2.5">
        <div className="flex flex-wrap items-center justify-between gap-x-3">
          <div>
            <p className="text-head font-semibold tabular-nums">
              od {money(card.total_price, card.currency)}
            </p>
            {each && (
              <p className="text-small text-soft tabular-nums">
                {money(card.price_per_person, card.currency)} za osobę
              </p>
            )}
          </div>
          <a
            href={safeUrl(card.url)}
            target="_blank"
            rel="noreferrer"
            className="flex min-h-11 items-center gap-1.5 text-small font-medium underline decoration-ink/30 underline-offset-4 hover:decoration-ink"
          >
            Zobacz na {card.seller} <Icon name="out" size={15} />
          </a>
        </div>
        <div className="mt-auto flex flex-col gap-1 py-2">
          {added && (
            <p className="flex min-h-8 items-center justify-center gap-2 font-semibold">
              <Icon name="check" weight={2.6} /> W Twojej podróży
            </p>
          )}
          {onPress && (
            <Button
              plain
              disabled={busy}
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
