import { checkedAt, day, money, nights, plural } from "@/lib/format";
import type { Idea, Ideas } from "@/lib/types";

type Props = {
  ideas: Ideas;
  chosen: string | null;
  onChoose?: (name: string) => void;
};

/** Places to go with rough prices. One list, not cards, because here you compare the sums. */
export function DestinationList({ ideas, chosen, onChoose }: Props) {
  return (
    <section aria-label="Pomysły na kierunek" className="flex flex-col gap-3">
      <ul className="divide-y divide-line overflow-hidden rounded-3xl border border-line bg-white">
        {ideas.cards.map((idea) => (
          <Destination
            key={idea.name}
            idea={idea}
            chosen={idea.name === chosen}
            onChoose={onChoose}
          />
        ))}
      </ul>
      <p className="text-sm text-pretty text-muted">
        Ceny orientacyjne, razem dla {plural(ideas.people, "osoby", "osób", "osób")}, sprawdzone{" "}
        {checkedAt(ideas.cards[0].checked_at)}. Nocleg to najtańszy z oceną co najmniej 8. Dokładnie
        porównam ceny, gdy wybierzesz kierunek.
      </p>
    </section>
  );
}

type RowProps = { idea: Idea; chosen: boolean; onChoose?: (name: string) => void };

function Destination({ idea, chosen, onChoose }: RowProps) {
  const [city, country] = idea.name.split(", ");
  return (
    <li
      className={`grid gap-4 p-5 sm:grid-cols-[1fr_auto] sm:gap-8 sm:p-6 ${
        chosen ? "bg-sun-soft" : ""
      }`}
    >
      <div>
        <h2 className="text-2xl font-semibold tracking-tight">
          {city} <span className="text-base font-normal tracking-normal text-muted">{country}</span>
        </h2>
        <p className="mt-1 max-w-prose text-pretty">{idea.why}</p>
        <p className="mt-2 text-sm text-muted">
          {day(idea.departure)} – {day(idea.back)}, {nights(idea.departure, idea.back)}
          {idea.from_airport && `, z ${idea.from_airport} ${stops(idea.stops ?? 0)}`}
        </p>
      </div>
      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3 sm:flex-col sm:text-right">
        <div>
          <p className="text-2xl font-semibold tracking-tight tabular-nums">
            ok. {rough(idea.total_price)}
          </p>
          <p className="text-sm text-muted tabular-nums">
            {idea.flight_price && `lot ${rough(idea.flight_price)}, `}
            nocleg {rough(idea.stay_price)}
          </p>
          {idea.over_budget && <p className="text-sm font-medium">Ponad budżet</p>}
        </div>
        {chosen ? (
          <p className="py-2.5 text-sm font-semibold">Wybrany kierunek</p>
        ) : (
          onChoose && (
            <button
              onClick={() => onChoose(idea.name)}
              className="rounded-2xl bg-sun px-4 py-2.5 text-sm font-semibold hover:bg-[#ffcc00]"
            >
              Sprawdź dokładnie
            </button>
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
