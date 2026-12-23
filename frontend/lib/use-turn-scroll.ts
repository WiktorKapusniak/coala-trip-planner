import { useEffect, useLayoutEffect, useRef, type RefObject } from "react";

/** What changes the height of the conversation. */
type Growth = {
  /** The saved conversation, or undefined for a new one. */
  id?: string;
  hidden: boolean;
  entries: number;
  pending: string | null;
  draft: string;
  steps: number;
  error: string | null;
};

/**
 * Keeps the newest turn in sight. The page goes down as the answer grows, but never past the
 * start of the turn, so its first lines and the prices on the cards stay on the screen. It stops
 * when the user scrolls up and starts again at the bottom or with the next message.
 */
export function useTurnScroll({ id, hidden, entries, pending, draft, steps, error }: Growth) {
  const header = useRef<HTMLElement>(null);
  const turn = useRef<HTMLDivElement>(null);
  const following = useRef(true);
  const shown = useRef<string | null>(null);
  const last = useRef(0); // where the page was when it was last looked at

  useEffect(() => {
    const onScroll = () => noticeUser(following, last);
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  // Before the scroll below, so that sending a message always brings the user to it.
  useLayoutEffect(() => {
    if (pending) following.current = true;
  }, [pending]);

  // An answer grows many times a second, and a smooth scroll would start again each time.
  useLayoutEffect(() => {
    // The scroll event may still be on its way.
    noticeUser(following, last);
    if (!hidden && following.current) down(turn.current, header.current, "instant");
  }, [hidden, draft, steps, error]);

  useLayoutEffect(() => {
    if (hidden) {
      shown.current = null;
      return;
    }
    if (!turn.current) return;
    // A trip that was just opened has nothing to animate from.
    const opened = shown.current !== (id ?? "");
    shown.current = id ?? "";
    if (opened) {
      following.current = true;
      window.scrollTo({ top: start(turn.current, header.current), behavior: "instant" });
    } else if (following.current) {
      down(turn.current, header.current, calm() ? "instant" : "smooth");
    }
  }, [id, hidden, entries, pending]);

  return { header, turn };
}

/** Going up means that the user reads something above, reaching the bottom that they are back. */
function noticeUser(following: RefObject<boolean>, last: RefObject<number>) {
  const left = document.documentElement.scrollHeight - window.innerHeight - window.scrollY;
  if (left < 80) following.current = true;
  else if (window.scrollY < last.current) following.current = false;
  last.current = window.scrollY;
}

/** Where the page has to be for the turn to start right under the header. */
function start(turn: HTMLElement | null, header: HTMLElement | null): number {
  if (!turn || !header) return 0;
  return turn.getBoundingClientRect().top + window.scrollY - header.offsetHeight - 16;
}

// Only down: the user may already be reading further. The browser stops at the end of the page.
function down(turn: HTMLElement | null, header: HTMLElement | null, behavior: ScrollBehavior) {
  const top = start(turn, header);
  if (top > window.scrollY) window.scrollTo({ top, behavior });
}

const calm = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
