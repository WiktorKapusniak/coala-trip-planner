"use client";

import { useEffect, useRef, useState } from "react";
import { readAiStatus } from "@/lib/api";
import { signOut } from "@/lib/auth";
import type { AiStatus } from "@/lib/types";
import { useChat } from "@/lib/use-chat";
import { Composer } from "./composer";
import { DayPlan } from "./day-plan";
import { DestinationList } from "./destination-list";
import { ProposalCards } from "./proposal-cards";
import { TripList } from "./trip-list";
import { TripStrip } from "./trip-strip";

/** `email` is empty when the app runs without login on somebody's own computer. */
export function Chat({ email }: { email: string | null }) {
  const { view, pending, draft, status, error, canRetry, busy, send, retry, open, reset } =
    useChat();
  const [ai, setAi] = useState<AiStatus | null>(null);
  const [listing, setListing] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  const entries = view?.entries ?? [];
  const empty = entries.length === 0 && !pending;
  const latest = entries.findLast((entry) => entry.proposal)?.proposal?.id;
  const latestIdeas = entries.findLast((entry) => entry.ideas);

  useEffect(() => {
    readAiStatus().then(setAi, () => setAi(null));
  }, []);

  useEffect(() => {
    if (!empty) end.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [entries.length, pending, draft, status, error, empty]);

  return (
    <div className="flex min-h-dvh flex-col">
      <header className="sticky top-0 z-10 border-b border-line bg-white/75 backdrop-blur-xl">
        <div className="mx-auto flex max-w-5xl flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
          <span className="text-lg font-bold tracking-tight">Coala</span>
          {view && !empty && <TripStrip brief={view.brief} />}
          <nav className="ml-auto flex shrink-0 flex-wrap">
            {(!empty || listing) && (
              <HeaderButton
                onClick={() => {
                  reset();
                  setListing(false);
                }}
              >
                Nowa podróż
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
        <main className="mx-auto w-full max-w-5xl flex-1 px-4 py-8">
          <TripList current={view?.id} onOpen={(id) => open(id).then(() => setListing(false))} />
        </main>
      )}

      {/* Only hidden, so an answer being written and an unsent message are still there. */}
      <main
        hidden={listing}
        aria-live="polite"
        className={`mx-auto flex w-full max-w-5xl flex-1 flex-col gap-5 px-4 py-8 ${
          empty ? "justify-end sm:justify-center" : ""
        }`}
      >
        {empty && (
          <h1 className="max-w-2xl text-4xl font-semibold tracking-tight text-balance sm:text-6xl">
            Skąd, dokąd i kiedy? Resztę znajdę.
          </h1>
        )}
        {entries.map((entry, index) =>
          entry.proposal ? (
            <ProposalCards
              key={entry.proposal.id}
              proposal={entry.proposal}
              chosen={
                view?.chosen?.proposal_id === entry.proposal.id ? view.chosen.kind : undefined
              }
              // Only the newest cards can be chosen: older ones answer an older question.
              onChoose={
                entry.proposal.id === latest && !busy
                  ? (message, choice) => send(message, { choice })
                  : undefined
              }
            />
          ) : entry.ideas ? (
            <DestinationList
              key={index}
              ideas={entry.ideas}
              chosen={view?.brief.destination ?? null}
              onChoose={
                entry === latestIdeas && !busy
                  ? (name) => send(`Wybieram kierunek: ${name}`, { destination: name })
                  : undefined
              }
            />
          ) : entry.plan ? (
            <DayPlan key={index} plan={entry.plan} />
          ) : (
            <Bubble key={index} mine={entry.role === "user"} text={entry.text} />
          ),
        )}
        {pending && <Bubble mine text={pending} />}
        {draft && <Bubble text={draft} />}
        {busy && !draft && <Working text={status ?? "Myślę"} />}
        {error && (
          <div
            role="alert"
            className="flex max-w-xl flex-col items-start gap-3 rounded-2xl border border-ink px-4 py-3"
          >
            <p>{error}</p>
            {canRetry && (
              <button
                onClick={retry}
                className="rounded-2xl bg-sun px-4 py-2 text-sm font-semibold hover:bg-[#ffcc00]"
              >
                Spróbuj ponownie
              </button>
            )}
          </div>
        )}
        <div ref={end} className="scroll-mb-48" />
      </main>

      <footer hidden={listing} className="sticky bottom-0 bg-white/75 backdrop-blur-xl">
        <div className="mx-auto max-w-5xl px-4 pt-3 pb-5">
          <Composer
            busy={busy}
            hint={empty ? "Z Warszawy do Barcelony, 8–15 maja" : "Odpowiedz albo napisz, co zmienić"}
            onSend={send}
          />
          {ai?.stand_in && (
            <p className="mt-3 text-sm text-muted">
              Tryb próbny bez AI: ceny są prawdziwe, ale rozumiem tylko zdania takie jak
              „Warszawa - Barcelona, 2027-05-08 do 2027-05-15, 2 osoby, 5000 zł”.
            </p>
          )}
        </div>
      </footer>
    </div>
  );
}

function HeaderButton(props: React.ComponentProps<"button">) {
  return (
    <button {...props} className="rounded-full px-3 py-2 text-sm font-medium hover:bg-mist" />
  );
}

function Bubble({ text, mine = false }: { text: string; mine?: boolean }) {
  return (
    <p
      className={`max-w-xl whitespace-pre-wrap text-pretty break-words leading-relaxed ${
        mine ? "self-end rounded-3xl rounded-br-md bg-sun-soft px-5 py-3" : ""
      }`}
    >
      {text}
    </p>
  );
}

function Working({ text }: { text: string }) {
  return (
    <p className="flex items-center gap-3 text-muted">
      <span className="size-3 animate-pulse rounded-full bg-sun" aria-hidden />
      {text}…
    </p>
  );
}
