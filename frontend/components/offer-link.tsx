import { money, safeUrl } from "@/lib/format";

type Linked = { url: string; seller: string; total_price: string; currency: string };

/** Opens the page of the seller. */
export function OfferLink({ label, offer }: { label: string; offer: Linked }) {
  return (
    <a
      href={safeUrl(offer.url)}
      target="_blank"
      rel="noreferrer"
      className="-mx-2 flex min-h-11 items-center justify-between gap-3 rounded-xl px-2 py-1.5 hover:bg-ink/5"
    >
      <span>
        <span className="font-medium underline decoration-1 underline-offset-4">{label}</span>{" "}
        <span className="text-[0.9375rem] text-muted">{offer.seller}</span>
      </span>
      <span className="shrink-0 tabular-nums">{money(offer.total_price, offer.currency)}</span>
    </a>
  );
}
