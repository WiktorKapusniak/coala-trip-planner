import { checkedAt, cityOf, days, nights, plural, roughMoney, routeOf } from "@/lib/format";
import type { Saving, SavingKind, Savings } from "@/lib/types";
import { Button } from "./button";
import { Icon, type IconName } from "./icon";

const TITLES: Record<SavingKind, string> = {
  when: "Inny termin",
  airport: "Inne lotnisko",
  shorter: "Krótsza podróż",
};

type Props = {
  savings: Savings;
  /** An answer is being written, so the buttons wait. */
  busy: boolean;
  /** The number of the card whose button was just pressed. */
  pressed: string | null;
  /** Missing on older cards: their prices are for another trip. */
  onChoose?: (message: string, card: Saving) => void;
};

/** What would make a trip that is too dear cheaper, and by how much. The biggest saving is first,
 *  and time in the school year last. */
export function SavingsCards({ savings, busy, pressed, onChoose }: Props) {
  const { cards, useless, unknown } = savings;
  // One yellow button on the screen: the smallest change that is enough, or the biggest saving.
  // Not one that costs lessons when another does not.
  const least = Math.min(...cards.map((card) => card.lessons_lost ?? 0));
  const main =
    cards.findLast(
      (card) => savings.budget && !card.over_budget && (card.lessons_lost ?? 0) <= least,
    ) ?? cards[0];
  return (
    <section aria-label="Sposoby na niższą cenę" className="flex flex-col gap-4 lg:gap-3">
      <ul
        className={`grid gap-4 lg:gap-3 @2xl:grid-cols-2 ${
          cards.length > 3
            ? "@4xl:grid-cols-4"
            : "@4xl:grid-cols-[repeat(3,minmax(0,37rem))]"
        }`}
      >
        {cards.map((card) => (
          <li
            key={card.number}
            className="row-span-3 grid grid-rows-subgrid gap-0 rounded-card bg-fill p-5 lg:p-4.5"
          >
            <header className="pb-4 lg:pb-3">
              <h2 className="text-small font-semibold">{titleOf(card)}</h2>
              <p className="mt-1 text-head font-semibold tabular-nums @4xl:text-price">
                <span className="block text-small font-medium tracking-normal text-soft">
                  taniej o ok.
                </span>
                {roughMoney(card.saved)}
              </p>
            </header>
            <Facts card={card} savings={savings} />
            <div className="flex flex-col pt-4 lg:pt-3">
              <p className="font-semibold tabular-nums">Razem ok. {roughMoney(card.total_price)}</p>
              {savings.budget && (
                <p className="flex items-center gap-2 text-small text-soft tabular-nums">
                  <Icon name={card.over_budget ? "warning" : "check"} size={16} weight={2.4} />
                  {card.over_budget
                    ? `Dalej ok. ${roughMoney(card.over_budget)} ponad budżet`
                    : "Mieści się w budżecie"}
                </p>
              )}
              {onChoose && (
                <Button
                  plain={card !== main}
                  disabled={busy}
                  onClick={() => onChoose(messageOf(card), card)}
                  className="mt-4 w-full px-3! lg:mt-3"
                >
                  {pressed === card.number ? "Zmieniam podróż…" : actionOf(card)}
                </Button>
              )}
            </div>
          </li>
        ))}
      </ul>
      <div className="flex max-w-[60em] flex-col gap-1 px-1 text-note text-pretty text-muted">
        {useless.length > 0 && (
          <p>Też sprawdzone, ale bez wyraźnej oszczędności: {listOf(useless)}.</p>
        )}
        {unknown.length > 0 && (
          <p>Źródła cen nie odpowiedziały, więc nie wiem, ile da: {listOf(unknown)}.</p>
        )}
        <p>
          Ceny orientacyjne, razem dla {plural(savings.people, "osoby", "osób", "osób")}, sprawdzone{" "}
          {checkedAt(savings.checked_at)}. Obecna podróż i każda zmiana są liczone tak samo: najtańszy
          dobry lot i noclegi z oceną co najmniej 8
          {cards.some((card) => card.route.length > 0) &&
            ", a przejazdy między miastami po cenach z obecnego terminu"}
          . Najtańszy wariant bywa tańszy, bo bierze też słabiej oceniane noclegi. Dokładnie porównam
          ceny, gdy wybierzesz zmianę.
        </p>
      </div>
    </section>
  );
}

type Fact = { icon: IconName; text: string };

function Facts({ card, savings }: { card: Saving; savings: Savings }) {
  const { kinds, departure, back, route, left_out, city, airport, km, guessed_ride, lessons_lost } =
    card;
  const facts: Fact[] = [];
  if (kinds.includes("when") || kinds.includes("shorter"))
    facts.push({
      icon: "moon",
      text: `${days(departure, back)}, ${nights(departure, back)} zamiast: ${days(savings.departure, savings.back)}, ${nights(savings.departure, savings.back)}`,
    });
  if (lessons_lost)
    facts.push({
      icon: "warning",
      text: `W roku szkolnym, ok. ${plural(lessons_lost, "dzień", "dni", "dni")} lekcji${
        card.winter_break ? ", chyba że to ferie w Waszym województwie" : ""
      }`,
    });
  if (left_out)
    facts.push({
      icon: "pin",
      text: `Bez miejsca: ${cityOf(left_out)}. Zostaje ${routeOf(route.map((stop) => stop.city))}`,
    });
  if (city && km !== null) {
    const code = city === airport ? "" : ` (${airport})`;
    facts.push({ icon: "plane", text: `Wylot i powrót: ${city}${code}` });
    facts.push({
      icon: "warning",
      text: `To ok. ${Math.round(km / 10) * 10} km od domu w linii prostej. Dojazdu nie ma w cenie`,
    });
  }
  if (guessed_ride)
    facts.push({
      icon: "warning",
      text: `Przejazd ${guessed_ride} jest w sumie szacunkowo, bo nikt nie podaje jego ceny`,
    });
  return (
    <ul className="flex flex-col gap-2 border-y border-line py-4 text-small lg:py-3">
      {facts.map(({ icon, text }) => (
        <li key={text} className="flex gap-2.5 text-pretty">
          <Icon name={icon} size={18} weight={1.8} className="mt-px" /> {text}
        </li>
      ))}
    </ul>
  );
}

const titleOf = ({ kinds }: Saving) =>
  kinds.length > 1 ? "Wszystkie zmiany naraz" : TITLES[kinds[0]];

function actionOf({ kinds, city }: Saving): string {
  if (kinds.length > 1) return "Zmień wszystko";
  if (kinds[0] === "when") return "Zmień termin";
  return kinds[0] === "airport" ? `Wylot: ${city}` : "Skróć podróż";
}

/** What the conversation shows after the button. */
function messageOf({ kinds, departure, back, city, left_out }: Saving): string {
  const parts = [];
  if (kinds.includes("when")) parts.push(`termin ${days(departure, back)}`);
  if (kinds.includes("airport")) parts.push(`wylot: ${city}`);
  if (kinds.includes("shorter"))
    parts.push(left_out ? `bez miejsca: ${cityOf(left_out)}` : nights(departure, back));
  return `Zbijam cenę: ${parts.join(", ")}`;
}

const listOf = (kinds: SavingKind[]) => kinds.map((kind) => TITLES[kind].toLowerCase()).join(", ");
