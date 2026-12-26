"use client";

import { useRef } from "react";
import { summary, when } from "@/lib/brief";
import { STAGE_NAMES, stagesOf } from "@/lib/cards";
import { cityOf } from "@/lib/format";
import type { ChatView, Stage } from "@/lib/types";
import type { useChat } from "@/lib/use-chat";
import { IconButton } from "./button";
import { Icon } from "./icon";
import { Koala } from "./logo";
import { TripNote } from "./trip-note";

type Props = {
  chat: ReturnType<typeof useChat>;
  view: ChatView | null;
  cards: { making: Stage | null; stage: Stage | null };
  /** The trip is on the screen, not the conversation. */
  trip: boolean;
  onPick: (stage: Stage) => void;
  onTalk: () => void;
  onNew: () => void;
  onTrips: () => void;
};

/** Floats over the photo. The pill in the middle is the way between the conversation and the trip. */
export function PhoneHeader(props: Props) {
  const { chat, view, cards, trip, onPick, onTalk, onNew, onTrips } = props;
  const menu = useRef<HTMLDivElement>(null);
  const brief = view?.brief;
  const title = brief && [brief.destination && cityOf(brief.destination), when(brief)];
  const stages = stagesOf(view?.entries ?? [], cards.making).filter(({ ready }) => ready);
  const choose = (action: () => void) => {
    menu.current?.hidePopover();
    action();
  };
  return (
    <header className="absolute inset-x-3 top-[max(0.75rem,env(safe-area-inset-top))] z-20 flex items-center gap-2 lg:hidden">
      {/* What scrolls under the buttons fades out before it reaches the clock. */}
      {(!trip || cards.stage === "ideas") && (
        <div
          aria-hidden
          className="pointer-events-none absolute -inset-x-3 -top-15 -z-10 h-35 bg-linear-to-b from-white from-60% to-transparent"
        />
      )}
      <button
        type="button"
        onClick={onNew}
        aria-label="Coala, nowa podróż"
        className="glass press grid size-12 shrink-0 place-items-center rounded-full"
      >
        <Koala size={34} />
      </button>
      <button
        type="button"
        popoverTarget="trip-menu"
        className="glass press flex h-12 min-w-0 flex-1 items-center justify-center gap-1.5 rounded-full px-4 text-small font-semibold"
      >
        <span className="truncate">{title?.filter(Boolean).join(", ") || "Twoja podróż"}</span>
        <Icon name="down" size={16} weight={2.4} />
      </button>
      <IconButton icon="list" label="Moje podróże" onClick={onTrips} className="glass size-12!" />
      <div
        ref={menu}
        id="trip-menu"
        popover="auto"
        className="inset-x-3 top-[calc(max(0.75rem,env(safe-area-inset-top))+3.5rem)] bottom-auto m-0 w-auto rounded-card bg-white p-2 text-ink shadow-[0_0_0_0.5px_rgb(0_0_0/0.14),0_18px_50px_rgb(0_0_0/0.28)] lg:hidden"
      >
        <MenuItem current={!trip} onClick={() => choose(onTalk)}>
          Rozmowa
        </MenuItem>
        {stages.map(({ stage }) => (
          <MenuItem
            key={stage}
            current={trip && stage === cards.stage}
            onClick={() => choose(() => onPick(stage))}
          >
            {STAGE_NAMES[stage]}
          </MenuItem>
        ))}
        {brief && (
          <div className="mt-2 border-t border-line p-3 pb-2">
            <p className="mb-2.5 text-small text-soft">
              {summary(brief) ? "Co już wiadomo" : "Co jest do ustalenia"}
            </p>
            <TripNote brief={brief} chat={chat} />
          </div>
        )}
      </div>
    </header>
  );
}

type ItemProps = { current: boolean; onClick: () => void; children: React.ReactNode };

function MenuItem({ current, onClick, children }: ItemProps) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-current={current || undefined}
      className="flex min-h-12 w-full items-center justify-between rounded-row px-3.5 text-left font-medium hover:bg-fill aria-current:font-semibold"
    >
      {children}
      {current && <Icon name="check" weight={2.6} />}
    </button>
  );
}
