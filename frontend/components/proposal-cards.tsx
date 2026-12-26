"use client";

import { useState } from "react";
import { checkedAt, money, plural, safeUrl, sentence } from "@/lib/format";
import { describeStays, nameOf, staysOf } from "@/lib/route";
import { whereabouts } from "@/lib/stay";
import type { ChatView, Kind, Proposal, Variant } from "@/lib/types";
import { Button } from "./button";
import { Icon } from "./icon";
import { Legs } from "./legs";
import { PdfButton } from "./pdf-button";
import { RouteStays } from "./route-line";
import { VariantDetails } from "./variant-details";
import { ExtraMoney, Facts, NAMES, Rating, Warnings } from "./variant-parts";

type Props = {
  /** The conversation, for the PDF of the chosen variant. */
  trip: string;
  proposal: Proposal;
  chosen?: ChatView["chosen"];
  /** Day tours in the trip. They belong to the chosen variant. */
  outings: ChatView["outings"];
  /** An answer is being written, so the buttons wait. */
  busy: boolean;
  /** The variant whose button was just pressed and is not saved yet. */
  pressed?: Kind;
  onChoose?: (message: string, choice: Kind) => void;
};

/**
 * The variants side by side where there is room for them. In a narrow place each one is a short
 * row, so that all the prices are on the screen at once and the button works for the marked one.
 */
export function ProposalCards(props: Props) {
  const { trip, proposal, chosen, outings, busy, pressed, onChoose } = props;
  const { variants } = proposal;
  const selected = pressed ?? chosen?.kind;
  const recommended = variants.find((variant) => variant.kind === "sensible") ?? variants[0];
  // With one card there is nothing to recommend it over.
  const advised = variants.length > 1 && recommended.kind === "sensible" ? recommended : null;
  const [marked, setMarked] = useState(selected ?? recommended.kind);
  const [detailed, setDetailed] = useState<Kind>();
  const current = variants.find((variant) => variant.kind === marked) ?? recommended;
  const shown = variants.find((variant) => variant.kind === detailed);
  const airbnb = safeUrl(proposal.airbnb_url);

  const choose = (kind: Kind) => onChoose?.(`Wybieram wariant ${NAMES[kind].toLowerCase()}`, kind);

  const choice = (variant: Variant, main: boolean) => {
    if (chosen?.kind === variant.kind && !pressed)
      return (
        <>
          <p className="flex min-h-8 items-center justify-center gap-2 font-semibold">
            <Icon name="check" weight={2.6} /> Wybrany wariant
          </p>
          <PdfButton id={trip} plain={chosen.has_plan} />
        </>
      );
    if (!onChoose) return null;
    return (
      <Button
        // One yellow button on the screen: the recommended variant until one is chosen.
        plain={!main || Boolean(chosen)}
        disabled={busy}
        onClick={() => choose(variant.kind)}
        className="w-full"
      >
        {pressed === variant.kind
          ? "Zapisuję wybór…"
          : `Wybierz ${NAMES[variant.kind].toLowerCase()}`}
      </Button>
    );
  };

  const withTours = (variant: Variant) =>
    chosen?.kind === variant.kind &&
    outings.cards.length > 0 && <WithTours chosen={chosen} currency={variant.currency} />;

  return (
    <section aria-label="Propozycje podróży" className="flex flex-col gap-4">
      <div className="hidden gap-4 @4xl:grid @4xl:grid-cols-[repeat(3,minmax(0,30rem))] @4xl:grid-rows-[repeat(5,auto)]">
        {variants.map((variant) => (
          <article
            key={variant.kind}
            className={`row-span-full grid grid-rows-subgrid gap-0 rounded-card bg-fill p-5 pb-2.5 ring-ink ${
              variant.kind === (selected ?? recommended.kind) ? "ring-2" : ""
            }`}
          >
            <header className="pb-4">
              <Name variant={variant} recommended={advised === variant} />
              <Price variant={variant} className="mt-1 text-price" />
              <p className="mt-1.5 text-small text-pretty text-soft">{variant.why}</p>
              <ExtraMoney variant={variant} />
            </header>
            {/* Stays empty without a flight, so that the rows below still match. */}
            <div className={variant.flight ? "border-t border-line py-3.5" : ""}>
              {variant.flight && <Legs flight={variant.flight} />}
            </div>
            <Stays variant={variant} />
            <Facts variant={variant} />
            <div className="flex flex-col justify-end gap-0.5">
              {withTours(variant)}
              {choice(variant, variant === recommended)}
              <button
                type="button"
                onClick={() => setDetailed(variant.kind)}
                className="min-h-11 rounded-full text-small font-medium hover:bg-ink/5"
              >
                Szczegóły i linki
                <span className="sr-only">, wariant {NAMES[variant.kind].toLowerCase()}</span>
              </button>
            </div>
          </article>
        ))}
      </div>

      <div className="flex flex-col gap-2.5 @4xl:hidden">
        {variants.map((variant) => (
          <button
            key={variant.kind}
            type="button"
            onClick={() => setMarked(variant.kind)}
            aria-pressed={variant === current}
            className="press rounded-card bg-fill px-4.5 py-4 text-left ring-ink aria-pressed:ring-2"
          >
            <span className="flex items-start justify-between gap-3">
              <Name variant={variant} recommended={advised === variant} small />
              <Price variant={variant} className="text-card" />
            </span>
            <span className="mt-2.5 flex items-center gap-3">
              {!variant.more.length && <Rating stay={variant.stay} />}
              <span className="min-w-0 text-small">
                <span className="block font-semibold text-pretty">
                  {variant.more.length ? describeStays(staysOf(variant)) : variant.stay.name}
                </span>
                <span className="block text-pretty text-soft">{inShort(variant)}</span>
              </span>
            </span>
            <Warnings variant={variant} />
          </button>
        ))}
        {withTours(current)}
        <div className="mt-1 flex items-end gap-2">
          <Button plain onClick={() => setDetailed(current.kind)} className="px-5!">
            Szczegóły
          </Button>
          <div className="flex min-w-0 flex-1 flex-col">{choice(current, true)}</div>
        </div>
      </div>

      <div className="max-w-[60em] px-1 text-note text-pretty text-muted">
        <p>
          Ceny za wszystkich razem, sprawdzone {checkedAt(proposal.checked_at)}. U sprzedawcy mogą
          się zmienić.{" "}
          {proposal.warnings.map((warning) => `${warning}.`).join(" ")}
        </p>
        {airbnb && (
          <a
            href={airbnb}
            target="_blank"
            rel="noreferrer"
            className="inline-flex min-h-11 items-center gap-1.5 text-small font-medium text-ink underline decoration-ink/30 underline-offset-4 hover:decoration-ink"
          >
            Porównaj z Airbnb na te same daty <Icon name="out" size={15} />
          </a>
        )}
      </div>

      {shown && (
        <VariantDetails
          variant={shown}
          outings={chosen?.kind === shown.kind ? outings.cards : []}
          checkedAt={proposal.checked_at}
          onClose={() => setDetailed(undefined)}
        >
          {choice(shown, true)}
        </VariantDetails>
      )}
    </section>
  );
}

type NameProps = { variant: Variant; recommended: boolean; small?: boolean };

function Name({ variant, recommended, small = false }: NameProps) {
  const Tag = small ? "span" : "h2";
  return (
    <span className="flex min-h-7 flex-wrap items-center justify-between gap-x-2 gap-y-1">
      <Tag className={`font-semibold ${small ? "" : "text-card"}`}>{NAMES[variant.kind]}</Tag>
      {recommended && (
        <span className="rounded-full bg-ink px-2.5 py-0.5 text-note font-semibold text-white">
          Polecany
        </span>
      )}
    </span>
  );
}

function Price({ variant, className }: { variant: Variant; className: string }) {
  return (
    <span className={`block font-semibold whitespace-nowrap tabular-nums ${className}`}>
      {money(variant.total_price, variant.currency)}
    </span>
  );
}

function Stays({ variant }: { variant: Variant }) {
  const { stay, after, tour, more, rides } = variant;
  if (more.length)
    return (
      <div className="border-t border-line py-3.5">
        <RouteStays stays={staysOf(variant)} rides={rides} />
      </div>
    );
  return (
    <div className="flex flex-col gap-3 border-t border-line py-3.5">
      {[stay, ...(after ? [after] : [])].map((one, index) => (
        <div key={one.id + index} className="flex items-center gap-3">
          <Rating stay={one} />
          <div className="min-w-0">
            <h3 className="font-semibold text-pretty">{one.name}</h3>
            <p className="text-small text-pretty text-soft">{whereabouts(one)}</p>
          </div>
        </div>
      ))}
      {tour && (
        <p className="text-small text-pretty">
          <span className="font-semibold">{tour.name}</span>,{" "}
          {plural(tour.days, "dzień", "dni", "dni")}
        </p>
      )}
    </div>
  );
}

/** "Bez przesiadek, 300 m od centrum" or, on a route, "Prom Kopenhaga – Oslo, pociąg Oslo – Bergen" */
function inShort({ flight, stay, more, rides }: Variant): string {
  if (more.length) return sentence(rides.map(nameOf));
  const stops = flight && Math.max(flight.outbound.length, flight.inbound.length) - 1;
  const way = stops ? plural(stops, "przesiadka", "przesiadki", "przesiadek") : "bez przesiadek";
  const text = [flight && way, whereabouts(stay)].filter(Boolean).join(", ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

type ToursProps = { chosen: NonNullable<ChatView["chosen"]>; currency: string };

function WithTours({ chosen, currency }: ToursProps) {
  return (
    <p className="mb-1 flex flex-wrap justify-between gap-x-3 rounded-tile bg-white px-3.5 py-2.5 text-small font-semibold">
      <span>Razem z wycieczkami</span>
      <span className="tabular-nums">{money(chosen.total_price, currency)}</span>
      {chosen.over_budget && (
        <span className="w-full font-normal text-soft">
          {money(chosen.over_budget, currency)} ponad budżet
        </span>
      )}
    </p>
  );
}
