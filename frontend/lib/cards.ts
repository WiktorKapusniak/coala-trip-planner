import { countPlaces, countRoutes, money, plural, roughMoney } from "./format";
import type { Entry, Stage, Transport } from "./types";

const STAGE_NAMES: Record<Stage, string> = {
  ideas: "Kierunki",
  routes: "Trasy",
  proposal: "Loty i noclegi",
  savings: "Zbij cenę",
  tours: "Wycieczki",
  plan: "Plan dni",
};

const VARIANTS: Record<Transport, string> = {
  plane: STAGE_NAMES.proposal,
  car: "Droga i noclegi",
  camper: "Droga i kempingi",
  own: "Noclegi",
};

/** The variants are named after what they hold, and a trip by car has no flights. */
export const nameOfStage = (stage: Stage, transport: Transport = "plane") =>
  stage === "proposal" ? VARIANTS[transport] : STAGE_NAMES[stage];

/** In the order of planning a trip. */
export const STAGES = Object.keys(STAGE_NAMES) as Stage[];

/** Things to choose from. They are about many places or changes, so no photo stands above them. */
export const isChoice = (stage: Stage | null) =>
  stage === "ideas" || stage === "routes" || stage === "savings";

/** The columns for cards side by side, for the class of their `@container` list. One or two cards get
 *  wider, or most of a large screen would stay empty. */
export function columnsFor(count: number): string {
  if (count === 1) return "@4xl:grid-cols-[minmax(0,50rem)]";
  return `@2xl:grid-cols-2 ${count === 2 ? "@4xl:grid-cols-[repeat(2,minmax(0,42rem))]" : "@4xl:grid-cols-[repeat(3,minmax(0,37rem))]"}`;
}

/** The stage whose cards the entry holds, or null for a plain message. */
export function stageOf(entry: Entry | undefined): Stage | null {
  return entry && entry.role !== "user" && entry.role !== "assistant" ? entry.role : null;
}

/** One line for the conversation. The cards themselves are shown next to it. */
export function titleOf({ ideas, routes, proposal, savings, tours, plan }: Entry): string {
  if (ideas) return `${countPlaces(ideas.cards.length)} do wyboru`;
  if (routes) {
    return `${countRoutes(routes.cards.length)} do wyboru`;
  }
  if (proposal) {
    const { variants } = proposal;
    const lowest = variants.reduce((a, b) => (Number(b.total_price) < Number(a.total_price) ? b : a));
    const count = plural(variants.length, "wariant", "warianty", "wariantów");
    const price = money(lowest.total_price, lowest.currency);
    return `${count}, ${variants.length > 1 ? "od " : ""}${price}`;
  }
  if (savings) {
    const most = Math.max(...savings.cards.map((card) => Number(card.saved)));
    return `Jak zbić cenę, taniej do ok. ${roughMoney(most)}`;
  }
  if (tours) {
    return plural(tours.cards.length, "wycieczka", "wycieczki", "wycieczek");
  }
  return plan ? `Plan na ${plural(plan.days.length, "dzień", "dni", "dni")}` : "";
}

/** The parts of the trip for the tabs. Routes, savings and tours are an extra, so they show up with
 *  the first ones, and a trip that begins with routes needs no list of single places. */
export function stagesOf(entries: Entry[], making: Stage | null) {
  const isReady = (stage: Stage) =>
    stage === making || entries.some((entry) => entry.role === stage);
  const extra: Stage[] = [isReady("routes") ? "ideas" : "routes", "savings", "tours"];
  return STAGES.map((stage) => ({ stage, ready: isReady(stage) })).filter(
    ({ stage, ready }) => ready || !extra.includes(stage),
  );
}
