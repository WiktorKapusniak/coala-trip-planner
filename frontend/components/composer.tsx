"use client";

import { useState } from "react";
import { Button } from "./button";

type Props = { busy: boolean; hint: string; onSend: (text: string) => void };

export function Composer({ busy, hint, onSend }: Props) {
  const [text, setText] = useState("");
  const ready = !busy && text.trim() !== "";

  function submit() {
    if (!ready) return;
    onSend(text.trim());
    setText("");
  }

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
      className="glass flex items-end gap-2 rounded-[2.125rem] p-2 outline-ink focus-within:outline sm:p-2.5"
    >
      <textarea
        aria-label="Wiadomość"
        autoFocus
        rows={1}
        maxLength={4000}
        value={text}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={(event) => {
          // Enter sends, Shift+Enter starts a new line. isComposing: still picking a character.
          if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
            event.preventDefault();
            submit();
          }
        }}
        placeholder={hint}
        className="field-sizing-content max-h-40 min-h-12 min-w-0 flex-1 resize-none bg-transparent py-3 pr-1 pl-4 text-lg leading-6 outline-none placeholder:text-muted"
      />
      <Button type="submit" disabled={!ready}>
        Wyślij
      </Button>
    </form>
  );
}
