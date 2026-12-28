import { plural, sentence } from "./format";
import type { StayOffer, StayType } from "./types";

const TYPES: Record<StayType, string> = {
  hotel: "hotel",
  aparthotel: "aparthotel",
  apartment: "apartament",
  guesthouse: "pensjonat",
  hostel: "hostel",
  resort: "ośrodek wypoczynkowy",
  campsite: "kemping",
};

/** "2,4 km od centrum, ok. 1,8 km do plaży" */
export function whereabouts(stay: StayOffer): string {
  // A number stays in one line with its unit.
  const centre = stay.location_hint?.replace(/(\d) (k?m)\b/g, "$1\u00a0$2");
  return [centre, beach(stay)].filter(Boolean).join(", ");
}

/** "Aparthotel, 3 gwiazdki, 874 opinie" */
export function describeStay(stay: StayOffer): string {
  const parts = [
    stay.stopover ? "postój dla kamperów" : stay.stay_type && TYPES[stay.stay_type],
    stay.stars && plural(stay.stars, "gwiazdka", "gwiazdki", "gwiazdek"),
    // Nobody rates campsites in our sources, so that says nothing about this one.
    stay.stay_type === "campsite" ? null : stay.rating ? stay.reviews && plural(stay.reviews, "opinia", "opinie", "opinii") : "bez ocen gości",
  ].filter((part): part is string => Boolean(part));
  const text = sentence(parts);
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** "Bez śniadania" and "Oferta bezzwrotna", but not "Bezpłatne anulowanie". */
export const isDrawback = (condition: string) => /^bez\s|bezzwrotn|^zapytaj|nie odpowiada/i.test(condition);

/** A line on the map is shorter than a walk, so it is rounded and called approximate. */
function beach({ beach_m: metres }: StayOffer): string | null {
  if (metres == null) return null;
  if (metres < 1000)
    return `ok.\u00a0${Math.max(50, Math.round(metres / 50) * 50)}\u00a0m do plaży`;
  const km = (metres / 1000).toLocaleString("pl-PL", { maximumFractionDigits: 1 });
  return `ok.\u00a0${km}\u00a0km do plaży`;
}
