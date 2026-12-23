"use client";

import { useEffect, useRef, useState } from "react";
import { readChat, sendMessage, startChat } from "./api";
import type { ChatView } from "./types";

const LOST = "Połączenie z serwerem się urwało. Odśwież stronę za chwilę, odpowiedź może już tam być.";

/** Everything the chat screen needs to know, and the two things it can do. */
export function useChat() {
  const [view, setView] = useState<ChatView | null>(null);
  const [pending, setPending] = useState<string | null>(null); // sent, not saved yet
  const [draft, setDraft] = useState(""); // the answer being written right now
  const [status, setStatus] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // Changes with every new trip, so late events of the previous one are ignored.
  const session = useRef(0);

  useEffect(() => {
    const id = new URLSearchParams(window.location.search).get("c");
    if (!id) return;
    const mine = session.current;
    readChat(id)
      .then((saved) => session.current === mine && setView(saved))
      .catch(() => setError("Nie mogę otworzyć tej podróży. Zacznij nową."));
  }, []);

  async function send(text: string) {
    const mine = ++session.current;
    const current = () => session.current === mine;
    setBusy(true);
    setPending(text);
    setError(null);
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
      for await (const event of sendMessage(id, text)) {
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
        } else if (event.type === "error") {
          setError(event.text);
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
    setBusy(false);
    window.history.replaceState(null, "", window.location.pathname);
  }

  return { view, pending, draft, status, error, busy, send, reset };
}
