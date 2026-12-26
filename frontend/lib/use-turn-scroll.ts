import { useEffect, useLayoutEffect, useRef, type RefObject } from "react";

/** What changes the height of the conversation. */
type Growth = {
  /** The saved conversation, or undefined for a new one. */
  id?: string;
  entries: number;
  pending: string | null;
  draft: string;
  steps: number;
  error: string | null;
};

/**
 * Keeps the newest turn in sight. The conversation goes down as the answer grows, but never past
 * the start of the turn, so its first lines stay on the screen. It stops when the user scrolls up
 * and starts again at the bottom or with the next message.
 */
export function useTurnScroll({ id, entries, pending, draft, steps, error }: Growth) {
  const list = useRef<HTMLDivElement>(null);
  const turn = useRef<HTMLDivElement>(null);
  const following = useRef(true);
  const shown = useRef<string | null>(null);
  const last = useRef(0); // where the list was when it was last looked at

  useEffect(() => {
    const element = list.current;
    if (!element) return;
    const onScroll = () => noticeUser(element, following, last);
    element.addEventListener("scroll", onScroll, { passive: true });
    // A phone shows the conversation or the trip. A hidden list forgets where it was, and gets
    // its height back when it comes into view again.
    let before = element.clientHeight;
    const size = new ResizeObserver(() => {
      if (!before && element.clientHeight) {
        following.current = true;
        element.scrollTo({ top: start(element, turn.current), behavior: "instant" });
      }
      before = element.clientHeight;
    });
    size.observe(element);
    return () => {
      element.removeEventListener("scroll", onScroll);
      size.disconnect();
    };
  }, []);

  // Before the scroll below, so that sending a message always brings the user to it.
  useLayoutEffect(() => {
    if (pending) following.current = true;
  }, [pending]);

  // An answer grows many times a second, and a smooth scroll would start again each time.
  useLayoutEffect(() => {
    if (!list.current) return;
    // The scroll event may still be on its way.
    noticeUser(list.current, following, last);
    if (following.current) down(list.current, turn.current, "instant");
  }, [draft, steps, error]);

  useLayoutEffect(() => {
    if (!list.current || !turn.current) return;
    // A trip that was just opened has nothing to animate from.
    const opened = shown.current !== (id ?? "");
    shown.current = id ?? "";
    if (opened) {
      following.current = true;
      list.current.scrollTo({ top: start(list.current, turn.current), behavior: "instant" });
    } else if (following.current) {
      down(list.current, turn.current, calm() ? "instant" : "smooth");
    }
  }, [id, entries, pending]);

  return { list, turn };
}

/** Going up means that the user reads something above, reaching the bottom that they are back. */
function noticeUser(
  list: HTMLElement,
  following: RefObject<boolean>,
  last: RefObject<number>,
) {
  const left = list.scrollHeight - list.clientHeight - list.scrollTop;
  if (left < 60) following.current = true;
  else if (list.scrollTop < last.current) following.current = false;
  last.current = list.scrollTop;
}

/** Where the list has to be for the turn to start under what lies over its top. */
function start(list: HTMLElement, turn: HTMLElement | null): number {
  if (!turn) return 0;
  const covered = parseFloat(getComputedStyle(list).scrollPaddingTop) || 0;
  const top = turn.getBoundingClientRect().top - list.getBoundingClientRect().top;
  return top + list.scrollTop - covered;
}

// Only down: the user may already be reading further. The browser stops at the end of the list.
function down(list: HTMLElement, turn: HTMLElement | null, behavior: ScrollBehavior) {
  const top = start(list, turn);
  if (top > list.scrollTop) list.scrollTo({ top, behavior });
}

const calm = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
