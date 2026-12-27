import type { Brief } from "./types";
import type { useChat } from "./use-chat";

/** A button under the last words: what it says and what it sends. */
export type NextStep = { label: string; text: string };

/** Answers ready to press, or the way on after the user changed the note. */
export function nextSteps(chat: ReturnType<typeof useChat>): NextStep[] {
  const { view, pending, draft, error, busy, changed } = chat;
  if (!view || pending || draft || error) return [];
  const answers = view.answers.map((text) => ({ label: text, text }));
  if (busy || !view.entries.length) return answers;
  if (view.search_needed) return [...answers, searchAgain(view.brief)];
  if (changed) return [{ label: "Uwzględnij zmianę", text: "Notatka się zmieniła, uwzględnij to" }];
  return answers;
}

export function searchAgain({ transport }: Brief): NextStep {
  const label = {
    plane: "Sprawdź loty i noclegi",
    car: "Policz drogę i sprawdź noclegi",
    camper: "Policz drogę i znajdź kempingi",
    own: "Sprawdź noclegi",
  }[transport];
  return { label, text: `${label} dla danych z notatki` };
}
