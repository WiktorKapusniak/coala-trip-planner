import { cityOf, day, days, money, nights, plural, routeOf } from "./format";
import { describeCamper, describeCar } from "./road";
import type { Brief, Stop } from "./types";

export type FactKey = "transport" | "origins" | "destination" | "dates" | "people" | "budget";

/** One thing the trip note holds. Without a value it is still to be settled. */
export type Fact = { key: FactKey; name: string; value: string | null };

export function facts(brief: Brief): Fact[] {
  const { origins } = brief;
  const list: Fact[] = [
    { key: "destination", name: "Dokąd", value: placeOf(brief) },
    { key: "dates", name: "Kiedy", value: when(brief) },
    { key: "people", name: "Ile osób", value: people(brief) },
    { key: "budget", name: "Budżet", value: budgetOf(brief) },
  ];
  list.push({ key: "transport", name: "Czym", value: transportOf(brief) });
  // When they get there on their own, the start does not matter.
  if (brief.transport !== "own")
    list.unshift({
      key: "origins",
      name: "Skąd",
      value: origins.length ? `Z: ${origins.join(", ")}` : null,
    });
  return list;
}

function transportOf({ transport, car, camper, hired_car: hired }: Brief): string {
  if (transport === "plane" && hired !== "no")
    return `Samolotem, na miejscu ${hired === "automatic" ? "auto z automatem" : "auto"}`;
  if (transport === "plane") return "Samolotem";
  if (transport === "camper") return `Kamperem: ${describeCamper(camper)}`;
  return transport === "car" ? `Autem: ${describeCar(car)}` : "Dojazd we własnym zakresie";
}

/** "Bergen", or "Kopenhaga – Oslo – Bergen" for a trip through several places. */
export function placeOf({ destination, route }: Pick<Brief, "destination" | "route">): string | null {
  if (route.length) return routeOf(route.map((stop) => stop.city));
  return destination && cityOf(destination);
}

/** The town of the longest stay, for the photo. The first stop may be only a night on the way. */
export function mainPlace({ destination, route }: Pick<Brief, "destination" | "route">): string | null {
  if (!route.length) return destination;
  return route.reduce((best, stop) => (stop.nights > best.nights ? stop : best)).city;
}

/** Whether both are about the same places in the same order. */
export const samePlaces = (one: Stop[], other: Stop[]) =>
  one.map((stop) => stop.city).join() === other.map((stop) => stop.city).join();

export function when(brief: Brief): string | null {
  const { period, departure_date: start, return_date: end, flex_days: flex } = brief;
  if (period && (flex || !start)) {
    const length = brief.nights ? `, ${plural(brief.nights, "noc", "noce", "nocy")}` : "";
    return days(period.first, period.last) + length;
  }
  if (!start) return null;
  if (!end) return `od ${day(start)}`;
  return days(start, end) + (flex ? ` ±${flex}` : "");
}

export function people({ adults, children_ages: children }: Brief): string | null {
  const count = (adults ?? 0) + children.length;
  return count ? plural(count, "osoba", "osoby", "osób") : null;
}

const budgetOf = ({ budget, budget_per_person: each }: Brief) =>
  budget ? `do ${money(budget)}${each ? " na osobę" : ""}` : null;

/** Under the name of the place: "8–15 maja, 7 nocy, 2 osoby, do 3000 zł". */
export function summary(brief: Brief): string {
  const { departure_date: start, return_date: end } = brief;
  const exact = start && end && !(brief.period && brief.flex_days);
  return [when(brief), exact && nights(start, end), people(brief), budgetOf(brief)]
    .filter(Boolean)
    .join(", ");
}
