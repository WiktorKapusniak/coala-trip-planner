"use client";

import { useState } from "react";
import { IconButton } from "./button";

type Props = {
  busy: boolean;
  hint: string;
  onSend: (text: string) => void;
  /** The start screen: a large field on the photo with the yellow button of that screen. */
  large?: boolean;
  className?: string;
};

export function Composer({ busy, hint, onSend, large = false, className = "" }: Props) {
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
      // The start screen opens with the cursor in this field, so its frame is quieter there.
      className={`flex items-end gap-1 focus-within:outline-2 ${
        large ? "outline-ink/35" : "outline-ink"
      } ${className}`}
    >
      <textarea
        aria-label="Wiadomość"
        autoFocus={large}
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
        className={`field-sizing-content max-h-40 min-w-0 flex-1 resize-none bg-transparent outline-none ${
          large
            ? "min-h-12 px-4 py-3 text-[1.1875rem] leading-6 tracking-[-0.014em] sm:pl-5"
            : "min-h-11 py-2.5 pl-4 max-lg:pr-1 lg:min-h-9 lg:py-2 lg:pl-3.5 lg:text-small"
        }`}
      />
      <IconButton
        type="submit"
        icon="send"
        label="Wyślij"
        disabled={!ready}
        size={large ? 22 : 18}
        className={
          large
            ? "size-12! bg-sun enabled:hover:bg-sun-deep"
            : "bg-ink/8 enabled:bg-ink enabled:text-white disabled:text-muted lg:size-9"
        }
      />
    </form>
  );
}
