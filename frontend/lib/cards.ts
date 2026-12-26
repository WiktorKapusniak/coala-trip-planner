import { countPlaces, money, plural } from "./format";
import type { Entry, Stage } from "./types";

export const STAGE_NAMES: Record<Stage, string> = {
  ideas: "Kierunki",
  routes: "Trasy",
  proposal: "Loty i noclegi",
  tours: "Wycieczki",
  plan: "Plan dni",
};

/** In the order of planning a trip. */
export const STAGES = Object.keys(STAGE_NAMES) as Stage[];

/** Ideas to choose from. They are about many places, so no single photo stands above them. */
export const isChoice = (stage: Stage | null) => stage === "ideas" || stage === "routes";

/** The stage whose cards the entry holds, or null for a plain message. */
export function stageOf(entry: Entry | undefined): Stage | null {
  return entry && entry.role !== "user" && entry.role !== "assistant" ? entry.role : null;
}

/** One line for the conversation. The cards themselves are shown next to it. */
export function titleOf({ ideas, routes, proposal, tours, plan }: Entry): string {
  if (ideas) return `${countPlaces(ideas.cards.length)} do wyboru`;
  if (routes) {
    const count = plural(routes.cards.length, "trasa", "trasy", "tras");
    return `${count} do wyboru`;
  }
  if (proposal) {
    const { variants } = proposal;
    const lowest = variants.reduce((a, b) => (Number(b.total_price) < Number(a.total_price) ? b : a));
    const count = plural(variants.length, "wariant", "warianty", "wariantów");
    const price = money(lowest.total_price, lowest.currency);
    return `${count}, ${variants.length > 1 ? "od " : ""}${price}`;
  }
  if (tours) {
    return plural(tours.cards.length, "wycieczka", "wycieczki", "wycieczek");
  }
  return plan ? `Plan na ${plural(plan.days.length, "dzień", "dni", "dni")}` : "";
}

/** The parts of the trip for the tabs. Routes and tours are an extra, so they show up with the
 *  first ones, and a trip that begins with routes needs no list of single places. */
export function stagesOf(entries: Entry[], making: Stage | null) {
  const isReady = (stage: Stage) =>
    stage === making || entries.some((entry) => entry.role === stage);
  const extra: Stage[] = isReady("routes") ? ["ideas", "tours"] : ["routes", "tours"];
  return STAGES.map((stage) => ({ stage, ready: isReady(stage) })).filter(
    ({ stage, ready }) => ready || !extra.includes(stage),
  );
}
