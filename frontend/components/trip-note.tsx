"use client";

import { useState } from "react";
import { facts, type FactKey } from "@/lib/brief";
import type { Brief } from "@/lib/types";
import type { useChat } from "@/lib/use-chat";
import { NoteDialog } from "./note-dialog";

type Props = {
  brief: Brief;
  chat: Pick<ReturnType<typeof useChat>, "busy" | "canRetry" | "change">;
  className?: string;
};

/** What is known about the trip. The empty places show what is still to be settled, and a press
 *  on any of them changes it. */
export function TripNote({ brief, chat, className = "" }: Props) {
  const [edited, setEdited] = useState<FactKey>();
  return (
    <>
      <ul aria-label="Notatka podróży" className={`flex flex-wrap gap-2 text-ink ${className}`}>
        {facts(brief).map(({ key, name, value }) => (
          <li key={key}>
            <button
              type="button"
              // The agent writes in the note as well, so it cannot change during an answer.
              disabled={chat.busy || chat.canRetry}
              onClick={() => setEdited(key)}
              className={`press min-h-11 rounded-full px-4 text-left text-small font-medium lg:min-h-9 lg:px-3.5 ${
                value
                  ? "bg-white shadow-[0_0_0_0.5px_rgb(0_0_0/0.14)] enabled:hover:bg-fill"
                  : "border border-dashed border-ink/45 bg-white/75 enabled:hover:bg-white"
              }`}
            >
              {value ?? name}
              <span className="sr-only">{value ? `. Zmień: ${name}` : ", jeszcze nie wiadomo. Uzupełnij"}</span>
            </button>
          </li>
        ))}
      </ul>
      {edited && (
        <NoteDialog
          brief={brief}
          fact={edited}
          onSave={chat.change}
          onClose={() => setEdited(undefined)}
        />
      )}
    </>
  );
}
