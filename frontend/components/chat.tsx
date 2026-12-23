"use client";

import { useEffect, useState } from "react";
import { readAiStatus } from "@/lib/api";
import { signOut } from "@/lib/auth";
import type { AiStatus, Entry, Step } from "@/lib/types";
import { useChat } from "@/lib/use-chat";
import { useTurnScroll } from "@/lib/use-turn-scroll";
import { Button } from "./button";
import { Composer } from "./composer";
import { DayPlan } from "./day-plan";
import { DestinationList } from "./destination-list";
import { Koala } from "./koala";
import { ProposalCards } from "./proposal-cards";
import { TourCards } from "./tour-cards";
import { TripList } from "./trip-list";
import { TripStrip } from "./trip-strip";

const IDEAS = [
  "Ciepło w maju, do 3000 zł",
  "Weekend w mieście na piechotę",
  "Mam daty, nie mam pomysłu",
];

/** `email` is empty when the app runs without login on somebody's own computer. */
export function Chat({ email }: { email: string | null }) {
  const chat = useChat();
  const { view, pending, pressed, draft, steps, error, canRetry, busy, loading } = chat;
  const { send, retry, open, reset } = chat;
  const [ai, setAi] = useState<AiStatus | null>(null);
  const [listing, setListing] = useState(false);
  const entries = view?.entries ?? [];
  const empty = entries.length === 0 && !pending && !loading;
  const start = empty && !listing;
  const latest = entries.findLast((entry) => entry.proposal)?.proposal?.id;
  const latestPlan = entries.findLast((entry) => entry.plan);
  const latestTours = entries.findLast((entry) => entry.tours);
  const latestIdeas = entries.findLast((entry) => entry.ideas);

  useEffect(() => {
    readAiStatus().then(setAi, () => setAi(null));
  }, []);

  const { header, turn } = useTurnScroll({
    id: view?.id,
    hidden: listing,
    entries: entries.length,
    pending,
    draft,
    steps: steps.length,
    error,
  });
  const newest = pending ? -1 : turnStart(entries);

  return (
    <div className={`flex min-h-dvh flex-col ${start ? "horizon" : ""}`}>
      <header ref={header} className="sticky top-0 z-10 px-2.5 pt-2 sm:px-5 sm:pt-3">
        <div className="glass mx-auto flex max-w-290 flex-wrap items-center gap-x-4 gap-y-1.5 rounded-[1.875rem] py-1.5 pr-2 pl-4 lg:flex-nowrap">
          <span className="flex min-h-11 shrink-0 items-center gap-2.5 text-lg font-bold tracking-tight">
            <Koala />
            <span className="max-sm:sr-only">Coala</span>
          </span>
          {view && !empty && <TripStrip brief={view.brief} />}
          <nav className="ml-auto flex shrink-0">
            {(!empty || listing) && (
              <HeaderButton
                onClick={() => {
                  reset();
                  setListing(false);
                }}
              >
                <span className="max-sm:sr-only">Nowa podróż</span>
                <svg width="20" height="20" viewBox="0 0 20 20" aria-hidden className="sm:hidden">
                  <path d="M10 3v14M3 10h14" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
                </svg>
              </HeaderButton>
            )}
            <HeaderButton onClick={() => setListing(!listing)} aria-expanded={listing}>
              Moje podróże
            </HeaderButton>
            {email && (
              <HeaderButton onClick={signOut} title={email}>
                Wyloguj
              </HeaderButton>
            )}
          </nav>
        </div>
      </header>

      {listing && (
        <main className="mx-auto w-full max-w-290 flex-1 px-4 py-8 sm:px-5">
          <TripList
            current={view?.id}
            onOpen={(id) => {
              setListing(false);
              open(id);
            }}
            onNew={() => {
              reset();
              setListing(false);
            }}
          />
        </main>
      )}

      {/* Only hidden, so an answer being written and an unsent message are still there. */}
      <main
        hidden={listing}
        aria-live="polite"
        className={`mx-auto flex w-full max-w-290 flex-col gap-6 px-4 sm:px-5 ${
          empty ? "pt-14 pb-9 text-center sm:pt-20" : "flex-1 py-8"
        }`}
      >
        {empty && (
          <>
            <h1 className="text-[clamp(2.875rem,8vw,6.5rem)] leading-[0.98] font-semibold tracking-[-0.045em] text-balance">
              Dokąd tym razem?
            </h1>
            <p className="mx-auto max-w-[31em] text-lg text-balance text-muted sm:text-xl">
              Napisz, skąd ruszasz, kiedy masz wolne i ile chcesz wydać. Jeśli nie wiesz dokąd,
              podsunę kilka miejsc.
            </p>
          </>
        )}
        {!empty && <h1 className="sr-only">Rozmowa o podróży</h1>}
        {loading && <LoadingChat />}
        {entries.map((entry, index) => (
          <div
            key={entry.proposal?.id ?? index}
            ref={index === newest ? turn : undefined}
            className="flex flex-col"
          >
            {view && entry.proposal ? (
              <ProposalCards
                trip={view.id}
                proposal={entry.proposal}
                chosen={
                  view.chosen?.proposal_id === entry.proposal.id ? view.chosen : undefined
                }
                outings={view.outings}
                // Only the newest cards can be chosen: older ones answer an older question.
                onChoose={
                  entry.proposal.id === latest
                    ? (message, choice) => send(message, { choice })
                    : undefined
                }
                busy={busy}
                pressed={
                  entry.proposal.id === latest && pressed && "choice" in pressed
                    ? pressed.choice
                    : undefined
                }
              />
            ) : entry.ideas ? (
              <DestinationList
                ideas={entry.ideas}
                chosen={
                  entry === latestIdeas && pressed && "destination" in pressed
                    ? pressed.destination
                    : (view?.brief.destination ?? null)
                }
                busy={busy}
                onChoose={
                  entry === latestIdeas
                    ? (name) => send(`Wybieram kierunek: ${name}`, { destination: name })
                    : undefined
                }
              />
            ) : view && entry.tours ? (
              <TourCards
                place={view.brief.destination}
                cards={entry.tours.cards}
                added={[...view.outings.cards.map((card) => card.offer_id), view.brief.tour?.offer_id]}
                busy={busy}
                onPress={entry === latestTours ? send : undefined}
              />
            ) : entry.plan ? (
              <DayPlan
                plan={entry.plan}
                place={view?.brief.destination ?? null}
                trip={entry === latestPlan && view?.chosen?.has_plan ? view.id : undefined}
              />
            ) : (
              <Bubble mine={entry.role === "user"} text={entry.text} />
            )}
          </div>
        ))}
        {pending && (
          <div ref={turn} className="flex flex-col">
            <Bubble mine text={pending} />
          </div>
        )}
        {draft && <Bubble text={draft} />}
        {busy && !draft && <Working steps={steps} />}
        {error && (
          <div
            role="alert"
            className="glass-panel flex max-w-xl flex-col items-start gap-3 rounded-3xl px-5 py-4 text-left"
          >
            <p>{error}</p>
            {canRetry && (
              <Button onClick={retry}>Spróbuj ponownie</Button>
            )}
          </div>
        )}
      </main>

      <footer
        hidden={listing}
        className={`px-2.5 sm:px-5 ${empty ? "" : "sticky bottom-0 z-10 pb-2.5 sm:pb-5"}`}
      >
        <div className="mx-auto flex max-w-190 flex-col gap-2">
          <Composer
            busy={busy || loading}
            hint={empty ? "Mam wolny tydzień w maju" : "Odpowiedz albo coś zmień"}
            onSend={send}
          />
          {ai?.stand_in && (
            <p className="rounded-2xl bg-white px-4 py-2 text-sm text-pretty text-muted ring-1 ring-line">
              Tryb próbny bez AI: ceny są prawdziwe, ale rozumiem tylko zdania takie jak
              „Warszawa - Barcelona, 2027-05-08 do 2027-05-15, 2 osoby, 5000 zł”.
            </p>
          )}
        </div>
      </footer>

      {/* The test mode without AI understands only full sentences, so these would not help. */}
      {start && !ai?.stand_in && (
        <ul aria-label="Od czego zacząć" className="flex flex-wrap justify-center gap-2.5 px-4 pt-7">
          {IDEAS.map((idea) => (
            <li key={idea}>
              <button
                onClick={() => send(idea)}
                className="min-h-12 rounded-full bg-white/60 px-5 font-medium ring-1 ring-ink/10 hover:bg-white"
              >
                {idea}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function HeaderButton(props: React.ComponentProps<"button">) {
  return (
    <button
      {...props}
      className="min-h-11 rounded-full px-3 font-medium whitespace-nowrap hover:bg-ink/7 aria-expanded:bg-ink/7 sm:px-4"
    />
  );
}

function Bubble({ text, mine = false }: { text: string; mine?: boolean }) {
  return (
    <p
      className={`max-w-[36em] text-left text-pretty break-words whitespace-pre-wrap ${
        mine
          ? "self-end rounded-[1.625rem] rounded-br-lg bg-ink px-5 py-3.5 text-white"
          : "text-lg leading-normal sm:text-xl sm:leading-normal"
      }`}
    >
      {text}
    </p>
  );
}

/** What the agent has done for this answer and what it does now. A search takes up to a minute. */
function Working({ steps }: { steps: Step[] }) {
  // Between two steps the model decides what to do next.
  const thinking = steps.every((step) => step.done);
  return (
    <ul aria-label="Postęp" className="flex flex-col gap-2.5">
      {steps.map((step, index) => (
        <WorkingStep key={index} {...step} />
      ))}
      {thinking && <WorkingStep text="Myślę" done={false} />}
    </ul>
  );
}

function WorkingStep({ text, done }: Step) {
  return (
    <li className={`flex items-center gap-3 ${done ? "text-muted" : ""}`}>
      <span className="grid size-5 shrink-0 place-items-center" aria-hidden>
        {done ? (
          <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
            <path d="m3 8.5 3.2 3.2L13 4.8" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        ) : (
          <span className="size-3.5 animate-rise rounded-full bg-sun" />
        )}
      </span>
      <span>
        {text}
        {done ? <span className="sr-only">, gotowe</span> : "…"}
      </span>
    </li>
  );
}

function LoadingChat() {
  return (
    <div role="status" className="flex animate-pulse flex-col gap-6">
      <span className="sr-only">Wczytuję rozmowę</span>
      <div className="h-13 w-3/5 max-w-96 self-end rounded-[1.625rem] rounded-br-lg bg-ink/10" />
      <div className="h-6 w-4/5 max-w-140 rounded-full bg-ink/7" />
      <div className="h-6 w-3/5 max-w-100 rounded-full bg-ink/7" />
      <div className="h-80 rounded-[2.25rem] bg-ink/5" />
    </div>
  );
}

/** The newest cards of the last turn, or the message that started it when it has no cards. */
function turnStart(entries: Entry[]): number {
  const asked = entries.findLastIndex((entry) => entry.role === "user");
  const cards = entries.findLastIndex((entry) => entry.role !== "user" && entry.role !== "assistant");
  return Math.max(asked, cards, 0);
}
