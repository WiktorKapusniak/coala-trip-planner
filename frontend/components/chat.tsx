"use client";

import { useEffect, useState } from "react";
import { readAiStatus } from "@/lib/api";
import { stageOf } from "@/lib/cards";
import type { AiStatus, Stage } from "@/lib/types";
import { useChat } from "@/lib/use-chat";
import { IconButton } from "./button";
import { Composer } from "./composer";
import { Conversation } from "./conversation";
import { Logo } from "./logo";
import { PhoneHeader } from "./phone-header";
import { StandInNote } from "./stand-in-note";
import { StartScreen } from "./start-screen";
import { TripList } from "./trip-list";
import { TripPanel } from "./trip-panel";

/**
 * The conversation on the left and the trip on the right. A phone shows one of them at a time.
 * `email` is empty when the app runs without login on somebody's own computer.
 */
export function Chat({ email }: { email: string | null }) {
  const chat = useChat();
  const { view, pending, making, pressed, asked, busy, loading, error, send, open, reset } = chat;
  const [ai, setAi] = useState<AiStatus | null>(null);
  const [listing, setListing] = useState(false);
  // What the user opened. It holds until the agent brings something newer.
  const [picked, setPicked] = useState<{ moment: string; index: number }>();
  const [side, setSide] = useState<{ turn: string; trip: boolean }>();

  useEffect(() => {
    readAiStatus().then(setAi, () => setAi(null));
  }, []);

  const entries = view?.entries ?? [];
  const cards = entries.flatMap((entry, index) => (stageOf(entry) ? [index] : []));
  const lastAsk = entries.findLastIndex((entry) => entry.role === "user");
  const newest = cards.at(-1) ?? -1;

  const moment = `${view?.id} ${cards.length} ${making}`;
  const chosen = picked?.moment === moment ? picked.index : null;
  const index = chosen ?? (making ? -1 : newest);
  const stage = stageOf(entries[index]) ?? making;

  // On a phone cards come forward when they are new, and the conversation when it goes on in words.
  const turn = `${view?.id} ${pending ? "sending" : lastAsk} ${making}`;
  const fresh = !pending && newest > lastAsk;
  const trip =
    loading ||
    (stage !== null &&
      (side?.turn === turn ? side.trip : Boolean(making || pressed || fresh || !asked)));

  const show = (index: number) => {
    setPicked({ moment, index });
    setSide({ turn, trip: true });
  };
  const pick = (stage: Stage) => {
    if (stage === making) {
      setPicked(undefined);
      setSide({ turn, trip: true });
    } else show(entries.findLastIndex((entry) => entry.role === stage));
  };
  const startAnew = () => {
    reset();
    setListing(false);
  };

  const standIn = ai?.stand_in ?? false;
  const empty = !entries.length && !pending && !loading;
  const header = { view, cards: { making, stage }, onPick: pick };

  return (
    <>
      {listing && (
        <TripList
          email={email}
          current={view?.id}
          onOpen={(id) => {
            setListing(false);
            open(id);
          }}
          onNew={startAnew}
          onBack={empty ? undefined : () => setListing(false)}
        />
      )}
      {empty && !listing && (
        <StartScreen
          email={email}
          standIn={standIn}
          problem={error}
          onSend={send}
          onTrips={() => setListing(true)}
        />
      )}
      {!empty && (
        // Only hidden, so an answer being written and an unsent message are still there.
        <div hidden={listing} className="relative h-dvh overflow-hidden lg:flex [&[hidden]]:hidden">
          <PhoneHeader
            {...header}
            trip={trip}
            onTalk={() => setSide({ turn, trip: false })}
            onNew={startAnew}
            onTrips={() => setListing(true)}
          />
          <section
            aria-label="Rozmowa z Coalą"
            className="max-lg:contents lg:my-3 lg:ml-3 lg:flex lg:w-[clamp(20rem,27vw,23.75rem)] lg:shrink-0 lg:flex-col lg:rounded-photo lg:bg-fill"
          >
            <div className="hidden items-center justify-between pt-3 pr-2.5 pb-1 pl-4.5 lg:flex">
              <Logo size={34} />
              <span className="flex">
                <IconButton
                  icon="list"
                  label="Moje podróże"
                  onClick={() => setListing(true)}
                  className="hover:bg-ink/7"
                />
                <IconButton
                  icon="plus"
                  label="Nowa podróż"
                  onClick={startAnew}
                  className="hover:bg-ink/7"
                />
              </span>
            </div>
            <Conversation
              chat={chat}
              open={entries[index] ?? null}
              onOpen={show}
              className={`scroll-pt-28 px-5 pt-28 pb-30 max-lg:h-full lg:min-h-0 lg:flex-1 lg:scroll-pt-3 lg:pt-3 lg:pb-4.5 ${
                trip ? "max-lg:hidden" : ""
              }`}
            />
            {/* What goes under the message box of a phone fades out instead of peeking from below. */}
            <div
              aria-hidden
              className="pointer-events-none absolute inset-x-0 bottom-0 z-10 h-32 bg-linear-to-t from-white from-35% to-transparent lg:hidden"
            />
            {standIn && <StandInNote className="mx-2.5 mb-2.5 max-lg:hidden" />}
            <Composer
              busy={busy || loading}
              hint={busy ? "Poczekaj na odpowiedź" : "Odpowiedz albo coś zmień"}
              onSend={send}
              className="rounded-[1.75rem] max-lg:glass max-lg:absolute max-lg:inset-x-3 max-lg:bottom-[max(0.75rem,env(safe-area-inset-bottom))] max-lg:z-20 max-lg:p-1.5 lg:mx-2.5 lg:mb-2.5 lg:rounded-[1.4375rem] lg:bg-white lg:p-[0.3125rem] lg:shadow-[0_0_0_0.5px_rgb(0_0_0/0.18)]"
            />
          </section>
          <TripPanel
            {...header}
            chat={chat}
            index={index}
            onTalk={() => setSide({ turn, trip: false })}
            className={trip ? "" : "max-lg:hidden"}
          />
        </div>
      )}
    </>
  );
}
