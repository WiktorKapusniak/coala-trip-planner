"use client";

import { useState } from "react";
import { checkedAt, cityOf, days, duration, nights, plural, roughMoney } from "@/lib/format";
import type { Idea, Ideas, Photo as PhotoData } from "@/lib/types";
import { usePhoto } from "@/lib/use-photo";
import { Button, IconButton } from "./button";
import { Icon } from "./icon";
import { Photo, PhotoCredit } from "./photo";
import { ESTIMATES, RoadSource } from "./road";

type Props = {
  ideas: Ideas;
  chosen: string | null;
  /** An answer is being written, so the buttons wait. */
  busy: boolean;
  /** Only for the newest cards: older ones answer an older question. */
  onChoose?: (name: string) => void;
  onSend?: (text: string) => void;
};

/** By the number of cards, so that no column stays empty. */
const COLUMNS: Record<number, string> = {
  1: "",
  2: "@xl:grid-cols-2 @4xl:grid-cols-[2fr_1fr]",
  3: "@xl:grid-cols-2 @4xl:grid-cols-[2fr_1fr_1fr]",
};

/** Places to go with rough prices. One is open, and a press on another opens that one. */
export function DestinationList({ ideas, chosen, busy, onChoose, onSend }: Props) {
  const { cards } = ideas;
  const [open, setOpen] = useState(chosen ?? cards[0].name);
  const [rejected, setRejected] = useState<string[]>([]);
  const [photos, setPhotos] = useState<Record<string, PhotoData>>({});
  const left = cards.filter((idea) => !rejected.includes(idea.name));
  const main = left.find((idea) => idea.name === open) ?? left[0];
  const last = cards.findLast((idea) => idea !== main);

  function toggle(name: string) {
    setRejected((before) =>
      before.includes(name) ? before.filter((other) => other !== name) : [...before, name],
    );
  }

  return (
    <section aria-label="Pomysły na kierunek" className="flex flex-1 flex-col gap-4 lg:gap-3">
      <ul
        // On a computer the cards share what is left of the window.
        className={`grid gap-3 lg:max-h-[62rem] lg:flex-1 @4xl:auto-rows-[minmax(13rem,1fr)] ${COLUMNS[cards.length] ?? COLUMNS[3]}`}
      >
        {cards.map((idea) => (
          <Destination
            key={idea.name}
            idea={idea}
            open={idea === main}
            tall={cards.length > 3}
            wide={cards.length === 4 && idea === last}
            chosen={idea.name === chosen}
            rejected={rejected.includes(idea.name)}
            busy={busy}
            onOpen={() => setOpen(idea.name)}
            onChoose={onChoose}
            onReject={onSend && !chosen ? () => toggle(idea.name) : undefined}
            onPhoto={(photo) => setPhotos((before) => ({ ...before, [idea.name]: photo }))}
          />
        ))}
      </ul>
      {rejected.length > 0 && onSend && (
        <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3 rounded-card bg-fill p-4 pl-5">
          <p className="text-pretty">
            Odrzucasz: <span className="font-semibold">{rejected.map(cityOf).join(", ")}</span>
          </p>
          <Button
            plain
            disabled={busy}
            onClick={() =>
              onSend(`Nie dla mnie: ${rejected.map(cityOf).join(", ")}. Pokaż coś innego.`)
            }
          >
            Pokaż inne miejsca
          </Button>
        </div>
      )}
      <div className="flex flex-col gap-1 px-1 text-note text-muted">
        <p className="max-w-[60em] text-pretty">
          Ceny orientacyjne, razem dla {plural(ideas.people, "osoby", "osób", "osób")}, sprawdzone{" "}
          {checkedAt(cards[0].checked_at)}.{" "}
          {!cards.some((idea) => idea.camper) && "Nocleg to najtańszy z oceną co najmniej 8. "}Dokładnie
          porównam ceny, gdy wybierzesz miejsce. {cards.some((idea) => idea.camper) && ESTIMATES}{" "}
          {cards.some((idea) => idea.road_price) && <RoadSource />}
        </p>
        <PhotoCredit photos={cards.map((idea) => photos[idea.name])} />
      </div>
    </section>
  );
}

type CardProps = {
  idea: Idea;
  open: boolean;
  /** The open card is as high as two rows of the others. */
  tall: boolean;
  /** The last of four cards takes the place of the missing fifth one. */
  wide: boolean;
  chosen: boolean;
  rejected: boolean;
  busy: boolean;
  onOpen: () => void;
  onChoose?: (name: string) => void;
  onReject?: () => void;
  onPhoto: (photo: PhotoData) => void;
};

function Destination(props: CardProps) {
  const { idea, open, tall, wide, chosen, rejected, busy, onOpen, onChoose, onReject, onPhoto } = props;
  const [city, country] = idea.name.split(", ");
  const photo = usePhoto(idea.name);
  return (
    <li
      className={`relative isolate flex flex-col justify-end overflow-hidden rounded-[2rem] text-white ring-ink ring-offset-2 @4xl:rounded-card ${
        open
          ? `min-h-93 lg:min-h-80 @xl:order-first @xl:col-span-full @4xl:col-span-1 ${tall ? "@4xl:row-span-2" : ""} @4xl:col-start-1 @4xl:row-start-1`
          : `min-h-57 lg:min-h-48 ${wide ? "@4xl:col-span-2" : ""}`
      } ${chosen ? "ring-2" : ""}`}
    >
      <div className={`absolute inset-0 -z-10 transition-opacity ${rejected ? "opacity-35" : ""}`}>
        <Photo
          photo={photo}
          first={open}
          sizes="(min-width: 64rem) 45vw, 100vw"
          onShow={onPhoto}
        />
      </div>
      {rejected && <div className="absolute inset-0 -z-10 bg-ink/60" />}
      <div className={`px-4.5 pb-4.5 ${photo ? "shade" : ""} ${open ? "@4xl:px-5.5 @4xl:pb-5.5" : ""}`}>
        <h2
          className={`font-semibold break-words ${
            open ? "text-head @4xl:text-price" : "text-head @4xl:text-card"
          }`}
        >
          {/* The whole closed card opens it, and the heading is the name of that button. Its area
              begins at the bottom of the card and is cut by the card at the top. */}
          {open || rejected ? (
            city
          ) : (
            <button
              type="button"
              onClick={onOpen}
              className="text-left outline-white after:absolute after:inset-x-0 after:bottom-0 after:h-dvh"
            >
              {city}
            </button>
          )}{" "}
          <span
            className={`text-body font-medium tracking-[-0.014em] ${open ? "@4xl:text-card" : ""}`}
          >
            {country}
          </span>
        </h2>
        {rejected ? (
          <p>Nie dla Ciebie</p>
        ) : (
          <>
            <p className="mt-0.5 flex flex-wrap items-baseline gap-x-2 font-medium tabular-nums">
              <span className={open ? "text-card font-semibold @4xl:hidden" : ""}>
                ok. {roughMoney(idea.total_price)}
              </span>
              <OldPrice idea={idea} className={open ? "@4xl:hidden" : ""} />
            </p>
            {idea.over_budget && (
              <p className="flex items-center gap-1.5 text-small font-semibold">
                <Icon name="warning" size={16} /> Ponad budżet
              </p>
            )}
            <div className={open ? "" : "@4xl:hidden"}>
              <p className="mt-1.5 max-w-[28em] text-small text-pretty @4xl:text-body">{idea.why}</p>
            </div>
            {open && <Details idea={idea} chosen={chosen} busy={busy} onChoose={onChoose} />}
          </>
        )}
      </div>
      {onReject && (
        <IconButton
          icon={rejected ? "undo" : "close"}
          label={rejected ? `${city}: jednak tak` : `${city}: nie dla mnie`}
          size={18}
          onClick={onReject}
          className="glass-dark absolute! top-3 right-3 outline-white"
        />
      )}
    </li>
  );
}

function Details({ idea, chosen, busy, onChoose }: Pick<CardProps, "idea" | "chosen" | "busy" | "onChoose">) {
  return (
    <>
      <p className="mt-1.5 text-small">
        {days(idea.departure, idea.back)}, {nights(idea.departure, idea.back)}
        {idea.road_minutes && `, ${idea.camper ? "drogą" : "autem"} ok. ${duration(idea.road_minutes)} w jedną stronę`}
        {idea.from_airport && `, z ${idea.from_airport} ${stops(idea.stops ?? 0)}`}
      </p>
      <div className="mt-3 flex flex-wrap items-end justify-between gap-x-4 gap-y-3">
        <div>
          <p className="hidden flex-wrap items-baseline gap-x-2.5 text-head font-semibold tabular-nums @4xl:flex">
            ok. {roughMoney(idea.total_price)} <OldPrice idea={idea} />
          </p>
          <p className="text-small tabular-nums">
            {idea.flight_price && `lot ${roughMoney(idea.flight_price)}, `}
            {idea.hire_price && `${idea.camper ? "kamper" : "auto na miejscu"} ${roughMoney(idea.hire_price)}, `}
            {idea.road_price && `paliwo i opłaty ${roughMoney(idea.road_price)}, `}
            {idea.camper ? "kemping" : "nocleg"} {roughMoney(idea.stay_price)}
            {idea.hire_missing && ", bez wynajmu auta"}
          </p>
          {idea.cautions?.map((text) => (
            <p key={text} className="flex items-start gap-1.5 text-small font-semibold text-pretty">
              <Icon name="warning" size={16} className="mt-0.5 shrink-0" />
              {text.charAt(0).toUpperCase() + text.slice(1)}
            </p>
          ))}
        </div>
        {chosen ? (
          <p className="flex min-h-12 items-center gap-2 font-semibold">
            <Icon name="check" weight={2.6} /> Wybrane miejsce
          </p>
        ) : (
          onChoose && (
            <Button
              disabled={busy}
              onClick={() => onChoose(idea.name)}
              className="text-ink outline-white disabled:bg-white/80 max-sm:w-full"
            >
              {idea.flight_price
                ? "Pokaż loty i noclegi"
                : idea.road_price
                  ? "Pokaż drogę i noclegi"
                  : "Pokaż noclegi"}
            </Button>
          )
        )}
      </div>
    </>
  );
}

/** What the same place cost before the user changed the dates, the airport or the people. */
function OldPrice({ idea, className = "" }: { idea: Idea; className?: string }) {
  if (!idea.old_price || Number(idea.old_price) <= Number(idea.total_price)) return null;
  return (
    <s className={`text-small font-normal tabular-nums ${className}`}>
      <span className="sr-only">wcześniej </span>
      {roughMoney(idea.old_price)}
    </s>
  );
}

const stops = (count: number) =>
  count ? `z ${count === 1 ? "przesiadką" : `${count} przesiadkami`}` : "bez przesiadek";
