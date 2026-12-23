import { day, money, plural } from "@/lib/format";
import type { Brief } from "@/lib/types";

/** The trip note in one line. Grey parts are still unknown and turn yellow during the chat. */
export function TripStrip({ brief }: { brief: Brief }) {
  const { origins, destination, departure_date: start, return_date: end, adults } = brief;
  const people = (adults ?? 0) + brief.children_ages.length;
  const parts = [
    brief.transport === "plane" && { empty: "Skąd", value: origins.join(", ") },
    { empty: "Dokąd", value: destination },
    {
      empty: "Kiedy",
      value: start && `${day(start)} – ${end ? day(end) : "?"}${flex(brief.flex_days)}`,
    },
    { empty: "Ile osób", value: people > 0 && plural(people, "osoba", "osoby", "osób") },
    { empty: "Budżet", value: brief.budget && `do ${money(brief.budget)}${brief.budget_per_person ? " na osobę" : ""}` },
  ];
  return (
    <ul aria-label="Notatka podróży" className="order-last flex w-full gap-1.5 overflow-x-auto text-sm md:order-none md:w-auto">
      {parts.map(
        (part) =>
          part && (
            <li
              key={part.empty}
              className={`shrink-0 rounded-full px-3 py-1.5 whitespace-nowrap ${
                part.value ? "bg-sun font-medium" : "bg-mist text-muted"
              }`}
            >
              {part.value || part.empty}
            </li>
          ),
      )}
    </ul>
  );
}

const flex = (days: number) => (days ? ` ±${days}` : "");
