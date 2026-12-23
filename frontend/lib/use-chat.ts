"use client";

import { useEffect, useRef, useState } from "react";
import { readChat, retryAnswer, sendMessage, startChat } from "./api";
import type { ChatEvent, ChatView, Pressed } from "./types";

const BROKEN = "Ostatnia odpowiedź się urwała. Rozmowa i wyniki są zapisane.";
const LOST = "Połączenie z serwerem się urwało. Odśwież stronę za chwilę, odpowiedź może już tam być.";

/** Everything the chat screen needs to know, and the things it can do. */
export function useChat() {
  const [view, setView] = useState<ChatView | null>(null);
  const [pending, setPending] = useState<string | null>(null); // sent, not saved yet
  const [draft, setDraft] = useState(""); // the answer being written right now
  const [status, setStatus] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [canRetry, setCanRetry] = useState(false);
  const [busy, setBusy] = useState(false);
  // Changes with every new trip, so late events of the previous one are ignored.
  const session = useRef(0);

  useEffect(() => {
    const id = new URLSearchParams(window.location.search).get("c");
    if (!id) return;
    load(id);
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
      });
  }

  /** Shows a saved trip. The next message goes on with it. */
  async function open(id: string) {
    reset();
    window.history.replaceState(null, "", `?c=${id}`);
    await load(id);
  }

  const send = (text: string, pressed?: Pressed) =>
    run(text, (id) => sendMessage(id, text, pressed));

  const retry = () => run(null, retryAnswer);

  async function run(text: string | null, ask: (id: string) => AsyncGenerator<ChatEvent>) {
    const mine = ++session.current;
    const current = () => session.current === mine;
    setBusy(true);
    setPending(text);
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
          setDraft("");
          if (event.view.entries.length) setPending(null);
        } else if (event.type === "delta") {
          setStatus(null);
          setDraft((before) => before + event.text);
        } else if (event.type === "status") {
          setStatus(event.text);
          setDraft(""); // an answer that broke off starts again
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
        setStatus(null);
        setDraft("");
      }
    }
  }

  function reset() {
    session.current++;
    setView(null);
    setPending(null);
    setDraft("");
    setStatus(null);
    setError(null);
    setCanRetry(false);
    setBusy(false);
    window.history.replaceState(null, "", window.location.pathname);
  }

  return { view, pending, draft, status, error, canRetry, busy, send, retry, open, reset };
}
