"use client";

import { useState } from "react";
import { columnsFor } from "@/lib/cards";
import { checkedAt, money, plural, safeUrl, sentence } from "@/lib/format";
import { isFromHome } from "@/lib/road";
import { describeStays, nameOf, staysOf } from "@/lib/route";
import { whereabouts } from "@/lib/stay";
import type { ChatView, Kind, Proposal, Variant } from "@/lib/types";
import { Button } from "./button";
import { HireLine } from "./hire";
import { Icon } from "./icon";
import { Legs } from "./legs";
import { PdfButton } from "./pdf-button";
import { CampsiteSource, RoadLine, RoadSource } from "./road";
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

  const isChosen = (variant: Variant) => chosen?.kind === variant.kind && !pressed;

  const badge = (variant: Variant) =>
    isChosen(variant) ? "Wybrany" : advised === variant ? "Polecany" : undefined;

  /** `named` when the card already says at the top that it is the chosen one. */
  const choice = (variant: Variant, main: boolean, named = false) => {
    if (chosen && isChosen(variant))
      return (
        <>
          {!named && (
            <p className="flex min-h-8 items-center justify-center gap-2 font-semibold">
              <Icon name="check" weight={2.6} /> Wybrany wariant
            </p>
          )}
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
        className="w-full px-3!"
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
    <section aria-label="Propozycje podróży" className="flex flex-col gap-4 lg:gap-3">
      <div 
        className={`hidden gap-3 @4xl:grid @4xl:grid-rows-[repeat(4,auto)_calc(var(--buttons)+var(--alert,0rem))] @min-[66rem]:[--buttons:4rem] has-[[role=alert]]:[--alert:5rem] ${
          variants.length > 2 ? "[--buttons:7rem]" : "[--buttons:4rem]"
        } ${columnsFor(variants.length)}`}
      >
        {variants.map((variant) => (
          <article
            key={variant.kind}
            className={`row-span-full grid grid-rows-subgrid gap-0 rounded-card bg-fill p-4.5 pb-3 ring-ink ${
              variant.kind === (selected ?? recommended.kind) ? "ring-2" : ""
            }`}
          >
            <header className="col-start-1 row-start-1 pb-3">
              <div className="flex items-baseline justify-between gap-3">
                <Name variant={variant} badge={badge(variant)} />
                <Price variant={variant} className="text-price" />
              </div>
              <p className="mt-1.5 text-small text-pretty text-soft">{variant.why}</p>
              <ExtraMoney variant={variant} />
            </header>
            {/* Stays empty when nobody knows how they travel, so that the rows below still match. */}
            <div className={`col-start-1 row-start-2 ${variant.flight || variant.road ? "border-t border-line py-3" : ""}`}>
              {variant.flight && <Legs flight={variant.flight} />}
              {variant.hire && <HireLine hire={variant.hire} />}
              {variant.road && <RoadLine road={variant.road} />}
            </div>
            <div className="col-start-1 row-start-3 grid">
              <Stays variant={variant} />
            </div>
            <div className="col-start-1 row-start-4 flex flex-col justify-between">
              <Facts variant={variant} />
              {withTours(variant)}
            </div>
            {/* Over all the rows, because a sticky element never leaves its own cell. In a low window
                the button of a long card stays in sight. The last row keeps the room for it, more
                where the two buttons don't fit side by side or the PDF has failed. */}
            <div className="sticky -bottom-4 col-start-1 row-span-full -mx-1 -mb-2 flex flex-wrap items-end gap-1 self-end bg-fill px-1 pt-2 pb-3">
              <div className="flex min-w-0 grow basis-42 flex-col empty:hidden">
                {choice(variant, variant === recommended, true)}
              </div>
              <button
                type="button"
                onClick={() => setDetailed(variant.kind)}
                className="min-h-12 grow rounded-full px-2.5 text-small font-medium hover:bg-ink/5"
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
              <Name variant={variant} badge={badge(variant)} small />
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
          {proposal.warnings.map((warning) => `${warning}.`).join(" ")}{" "}
          {variants.some((variant) => variant.stay.price_estimated) && (
            <CampsiteSource stays={variants.flatMap(staysOf)} />
          )}{" "}
          {variants.some((variant) => variant.road) && <RoadSource />}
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

type NameProps = { variant: Variant; badge?: string; small?: boolean };

function Name({ variant, badge, small = false }: NameProps) {
  const Tag = small ? "span" : "h2";
  return (
    <span className="flex min-h-7 flex-wrap items-center gap-x-2 gap-y-1 @max-4xl:justify-between">
      <Tag className={`font-semibold ${small ? "" : "text-card"}`}>{NAMES[variant.kind]}</Tag>
      {badge && (
        <span className="rounded-full bg-ink px-2.5 py-0.5 text-note font-semibold text-white">
          {badge}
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
function inShort({ flight, stay, more, rides, road, hire }: Variant): string {
  const drive = road
    ? `${road.vehicle === "camper" ? "kamperem" : "autem"} ${road.km} km ${isFromHome(road) ? "w obie strony" : "między miejscami"}`
    : hire && "z wynajętym autem";
  if (more.length) return drive ? upper(drive) : sentence(rides.map(nameOf));
  const stops = flight && Math.max(flight.outbound.length, flight.inbound.length) - 1;
  const way = stops ? plural(stops, "przesiadka", "przesiadki", "przesiadek") : "bez przesiadek";
  const text = [flight && way, drive, whereabouts(stay)].filter(Boolean).join(", ");
  return upper(text);
}

const upper = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

type ToursProps = { chosen: NonNullable<ChatView["chosen"]>; currency: string };

function WithTours({ chosen, currency }: ToursProps) {
  return (
    <p className="mb-1 @4xl:mb-3 flex flex-wrap justify-between gap-x-3 rounded-tile bg-white px-3.5 py-2.5 text-small font-semibold">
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
