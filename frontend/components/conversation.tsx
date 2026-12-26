import type { Entry } from "@/lib/types";
import { stageOf, titleOf } from "@/lib/cards";
import type { useChat } from "@/lib/use-chat";
import { useTurnScroll } from "@/lib/use-turn-scroll";
import { Button } from "./button";
import { Icon } from "./icon";
import { NextSteps } from "./next-steps";
import { Steps } from "./steps";

type Props = {
  chat: ReturnType<typeof useChat>;
  /** The entry whose cards are open next to the conversation. */
  open: Entry | null;
  onOpen: (index: number) => void;
  className?: string;
};

/** What was said, with one line in place of every set of cards. */
export function Conversation({ chat, open, onOpen, className = "" }: Props) {
  const { view, pending, draft, steps, error, canRetry, busy, loading, retry } = chat;
  const entries = view?.entries ?? [];
  const { list, turn } = useTurnScroll({
    id: view?.id,
    entries: entries.length,
    pending,
    draft,
    steps: steps.length,
    error,
  });
  const newest = pending ? -1 : Math.max(0, entries.findLastIndex((e) => e.role === "user"));
  return (
    <div
      ref={list}
      // The keyboard scrolls only what can have the focus.
      tabIndex={0}
      role="log"
      aria-label="Rozmowa"
      aria-busy={busy}
      className={`flex flex-col gap-4 overflow-y-auto overscroll-contain [scrollbar-width:thin] ${className}`}
    >
      {/* Pushes a short conversation down to the message box. */}
      <div aria-hidden className="mt-auto" />
      {loading && <LoadingConversation />}
      {entries.map((entry, index) => {
        const cards = stageOf(entry);
        return (
          <div
            key={entry.proposal?.id ?? index}
            ref={index === newest ? turn : undefined}
            className="flex shrink-0 flex-col"
          >
            {cards ? (
              <button
                type="button"
                onClick={() => onOpen(index)}
                aria-current={entry === open || undefined}
                className="press flex min-h-13 items-center justify-between gap-3 rounded-row bg-fill py-2 pr-3 pl-4 text-left text-small font-semibold ring-ink aria-current:ring-2 lg:bg-white"
              >
                {titleOf(entry)}
                <Icon name="right" size={18} className="text-muted" />
              </button>
            ) : (
              <Bubble mine={entry.role === "user"} text={entry.text} />
            )}
          </div>
        );
      })}
      {pending && (
        <div ref={turn} className="flex shrink-0 flex-col">
          <Bubble mine text={pending} />
        </div>
      )}
      {draft && <Bubble text={draft} />}
      <NextSteps chat={chat} />
      {busy && !draft && <Steps steps={steps} />}
      {error && (
        <div
          role="alert"
          className="flex shrink-0 flex-col items-start gap-3 rounded-card bg-fill p-4.5 text-small lg:bg-white"
        >
          <p className="flex gap-2 text-pretty">
            <Icon name="warning" size={18} weight={2.2} className="mt-px" /> {error}
          </p>
          {canRetry && (
            <Button plain onClick={retry}>
              Spróbuj ponownie
            </Button>
          )}
        </div>
      )}
    </div>
  );
}

export function Bubble({ text, mine = false }: { text: string; mine?: boolean }) {
  return (
    <p
      className={`shrink-0 text-pretty break-words whitespace-pre-wrap lg:text-small ${
        mine
          ? "max-w-[88%] self-end rounded-[1.25rem] bg-ink/7 px-4 py-2.5"
          : "max-w-[38em]"
      }`}
    >
      {mine && <span className="sr-only">Ty: </span>}
      {text}
    </p>
  );
}

function LoadingConversation() {
  return (
    <div role="status" className="flex animate-wait flex-col gap-4">
      <span className="sr-only">Wczytuję rozmowę</span>
      <div className="h-11 w-3/5 self-end rounded-[1.25rem] bg-ink/8" />
      <div className="h-4 w-11/12 rounded-full bg-ink/8" />
      <div className="h-4 w-4/5 rounded-full bg-ink/8" />
      <div className="h-4 w-1/2 rounded-full bg-ink/8" />
    </div>
  );
}

