import { checkedAt, day, money, nights, plural } from "@/lib/format";
import type { Idea, Ideas } from "@/lib/types";
import { Button } from "./button";
import { differentPictures, Scene, type Picture } from "./scene";

type Props = {
  ideas: Ideas;
  chosen: string | null;
  /** An answer is being written, so the buttons wait. */
  busy: boolean;
  onChoose?: (name: string) => void;
};

/** Places to go with rough prices. On a phone the cards lie in one row to swipe. */
export function DestinationList({ ideas, chosen, busy, onChoose }: Props) {
  const pictures = differentPictures(ideas.cards.map((card) => card.name));
  return (
    <section aria-label="Pomysły na kierunek" className="flex flex-col gap-4">
      <ul
        className={`swipe -mx-4 grid scroll-px-4 auto-cols-[min(84%,21rem)] grid-flow-col gap-4 px-4 py-1 sm:-mx-5 sm:scroll-px-5 sm:px-5 ${
          ideas.cards.length > 4
            ? "lg:grid-flow-row lg:grid-cols-3"
            : "lg:auto-cols-[minmax(0,26rem)]"
        }`}
      >
        {ideas.cards.map((idea, index) => (
          <Destination
            key={idea.name}
            idea={idea}
            picture={pictures[index]}
            chosen={idea.name === chosen}
            busy={busy}
            onChoose={onChoose}
          />
        ))}
      </ul>
      <p className="max-w-prose text-[0.9375rem] text-pretty text-muted">
        Ceny orientacyjne, razem dla {plural(ideas.people, "osoby", "osób", "osób")}, sprawdzone{" "}
        {checkedAt(ideas.cards[0].checked_at)}. Nocleg to najtańszy z oceną co najmniej 8. Dokładnie
        porównam ceny, gdy wybierzesz kierunek.
      </p>
    </section>
  );
}

type CardProps = {
  idea: Idea;
  picture: Picture;
  chosen: boolean;
  busy: boolean;
  onChoose?: (name: string) => void;
};

function Destination({ idea, picture, chosen, busy, onChoose }: CardProps) {
  const [city, country] = idea.name.split(", ");
  return (
    <li
      className={`relative flex flex-col justify-end overflow-hidden rounded-[2.125rem] bg-[#d3dbe5] p-2.5 pt-52 ring-ink ${
        chosen ? "ring-2" : ""
      }`}
    >
      <Scene
        place={idea.name}
        picture={picture}
        className="absolute inset-x-0 top-0 aspect-4/3 min-h-72 w-full mask-b-from-75%"
      />
      <div className="glass-panel relative flex flex-1 flex-col gap-2.5 rounded-[1.625rem] p-4.5">
        <h2 className="text-[1.6875rem] leading-[1.1] font-semibold tracking-[-0.03em] break-words">
          {city}{" "}
          <span className="text-base font-normal tracking-normal text-muted">{country}</span>
        </h2>
        <div>
          <p className="text-[1.3125rem] tabular-nums">ok. {rough(idea.total_price)}</p>
          <p className="text-[0.9375rem] text-muted tabular-nums">
            {idea.flight_price && `lot ${rough(idea.flight_price)}, `}
            nocleg {rough(idea.stay_price)}
          </p>
          {idea.over_budget && (
            <p className="mt-1.5 w-fit rounded-lg bg-white/85 px-2 py-0.5 text-[0.9375rem] font-medium">
              Ponad budżet
            </p>
          )}
        </div>
        <p className="text-[0.9375rem] text-pretty">{idea.why}</p>
        <p className="text-[0.9375rem] text-pretty text-muted">
          {day(idea.departure)} – {day(idea.back)}, {nights(idea.departure, idea.back)}
          {idea.from_airport && `, z ${idea.from_airport} ${stops(idea.stops ?? 0)}`}
        </p>
        {chosen ? (
          <p className="mt-auto py-3 text-center font-semibold">Wybrany kierunek</p>
        ) : (
          onChoose && (
            <Button disabled={busy} onClick={() => onChoose(idea.name)} className="mt-auto">
              {idea.flight_price ? "Pokaż loty i noclegi" : "Pokaż noclegi"}
              <span className="sr-only">, {city}</span>
            </Button>
          )
        )}
      </div>
    </li>
  );
}

/** A rough price should not look exact: 1337 -> 1340 zł. */
const rough = (price: string) => money(Math.round(Number(price) / 10) * 10);

const stops = (count: number) =>
  count ? `z ${count === 1 ? "przesiadką" : `${count} przesiadkami`}` : "bez przesiadek";
