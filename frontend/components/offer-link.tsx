import { money, safeUrl } from "@/lib/format";
import { Icon } from "./icon";

type Linked = {
  url: string;
  seller: string;
  total_price: string;
  currency: string;
  price_estimated?: boolean;
};

type Props = {
  label: string;
  offer: Linked;
  /** In place of the price of the offer, when nobody knows it. */
  price?: string;
};

/** Opens the page of the seller. */
export function OfferLink({ label, offer, price }: Props) {
  return (
    <div>
      <a
        href={safeUrl(offer.url)}
        target="_blank"
        rel="noreferrer"
        className="-mx-2.5 flex min-h-15 items-center justify-between gap-3 rounded-tile px-2.5 py-2 hover:bg-fill"
      >
        <span className="min-w-0">
          <span className="block text-pretty">{label}</span>
          <span className="block text-note text-muted">{offer.seller}</span>
        </span>
        <span className="flex shrink-0 items-center gap-2 font-semibold tabular-nums">
          {offer.price_estimated && "ok. "}
          {price ?? money(offer.total_price, offer.currency)}
          <Icon name="out" size={16} className="text-muted" />
        </span>
      </a>
    </div>
  );
}
