"use client";

import { useEffect, useRef, useState } from "react";
import { readChat, retryAnswer, sendMessage, startChat } from "./api";
import type { ChatEvent, ChatView, Pressed, Stage, Step } from "./types";

const BROKEN = "Ostatnia odpowiedź się urwała. Rozmowa i wyniki są zapisane.";
const LOST = "Połączenie z serwerem się urwało. Odśwież stronę za chwilę, odpowiedź może już tam być.";

/** Everything the chat screen needs to know, and the things it can do. */
export function useChat() {
  const [view, setView] = useState<ChatView | null>(null);
  const [pending, setPending] = useState<string | null>(null); // sent, not saved yet
  const [draft, setDraft] = useState(""); // the answer being written right now
  const [steps, setSteps] = useState<Step[]>([]); // what the agent did for this answer
  const [making, setMaking] = useState<Stage | null>(null); // the cards the agent works on
  const [asked, setAsked] = useState(false); // something was sent since the trip was opened
  const [pressed, setPressed] = useState<Pressed | null>(null); // a card button, not saved yet
  const [error, setError] = useState<string | null>(null);
  const [canRetry, setCanRetry] = useState(false);
  const [busy, setBusy] = useState(false);
  // Known from the first moment, so a saved trip never flashes the empty start screen.
  const [loading, setLoading] = useState(() => savedId() !== null);
  // Changes with every new trip, so late events of the previous one are ignored.
  const session = useRef(0);

  useEffect(() => {
    const id = savedId();
    if (id) load(id);
  }, []);

  function load(id: string) {
    const mine = session.current;
    return readChat(id)
      .then((saved) => {
        if (session.current !== mine) return;
        setView(saved);
        setCanRetry(saved.can_retry);
        if (saved.can_retry) setError(BROKEN);
      })
      .catch(() => {
        if (session.current === mine) setError("Nie mogę otworzyć tej podróży. Zacznij nową.");
      })
      .finally(() => {
        if (session.current === mine) setLoading(false);
      });
  }

  /** Shows a saved trip. The next message goes on with it. */
  async function open(id: string) {
    reset();
    setLoading(true);
    window.history.replaceState(null, "", `?c=${id}`);
    await load(id);
  }

  const send = (text: string, pressed?: Pressed) =>
    run(text, (id) => sendMessage(id, text, pressed), pressed);

  const retry = () => run(null, retryAnswer);

  async function run(
    text: string | null,
    ask: (id: string) => AsyncGenerator<ChatEvent>,
    button: Pressed | null = null,
  ) {
    const mine = ++session.current;
    const current = () => session.current === mine;
    setBusy(true);
    setPending(text);
    setPressed(button);
    setSteps([]);
    setMaking(null);
    setAsked(true);
    setError(null);
    setCanRetry(false);
    setDraft("");
    try {
      let id = view?.id;
      if (!id) {
        const started = await startChat();
        if (!current()) return;
        id = started.id;
        setView(started);
        window.history.replaceState(null, "", `?c=${id}`);
      }
      for await (const event of ask(id)) {
        if (!current()) return;
        if (event.type === "view" && event.view) {
          setView(event.view);
          setSteps(finished);
          // The cards are here, so nothing holds their place any more.
          const last = event.view.entries.at(-1)?.role;
          setMaking((before) => (before === last ? null : before));
          setDraft("");
          if (event.view.entries.length) setPending(null);
        } else if (event.type === "delta") {
          setSteps(finished);
          setMaking(null);
          setDraft((before) => before + event.text);
        } else if (event.type === "status") {
          setSteps((before) => [...finished(before), { text: event.text, done: false }]);
          setDraft(""); // an answer that broke off starts again
        } else if (event.type === "stage") {
          setMaking(event.text as Stage);
        } else if (event.type === "error") {
          setError(event.text);
          setCanRetry(event.can_retry);
        }
      }
    } catch {
      if (current()) setError(LOST);
    } finally {
      if (current()) {
        setBusy(false);
        setPressed(null);
        setSteps([]);
        setMaking(null);
        setDraft("");
      }
    }
  }

  function reset() {
    session.current++;
    setView(null);
    setPending(null);
    setPressed(null);
    setDraft("");
    setSteps([]);
    setMaking(null);
    setAsked(false);
    setError(null);
    setCanRetry(false);
    setBusy(false);
    setLoading(false);
    window.history.replaceState(null, "", window.location.pathname);
  }

  return {
    view,
    pending,
    pressed,
    draft,
    steps,
    making,
    asked,
    error,
    canRetry,
    busy,
    loading,
    send,
    retry,
    open,
    reset,
  };
}

/** The conversation in the address. */
const savedId = () => new URLSearchParams(window.location.search).get("c");

const finished = (steps: Step[]) => steps.map((step) => ({ ...step, done: true }));
