"use client";

import { useState } from "react";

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
      className="flex items-end gap-2 rounded-[1.75rem] border border-line bg-white/80 p-2 shadow-[0_8px_30px_-12px_rgb(29_29_31/0.25)] focus-within:border-ink"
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
        className="field-sizing-content max-h-40 min-h-11 flex-1 resize-none bg-transparent px-4 py-2.5 outline-none placeholder:text-muted"
      />
      <button
        type="submit"
        disabled={!ready}
        className="h-11 rounded-full bg-sun px-6 font-semibold disabled:bg-mist disabled:text-muted"
      >
        Wyślij
      </button>
    </form>
  );
}
