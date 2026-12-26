"use client";

import { useEffect, useRef } from "react";
import { IconButton } from "./button";

type Props = { label: string; onClose: () => void; children: React.ReactNode };

/** Over the page: a sheet at the bottom of a phone, a card in the middle of a wide screen. */
export function Dialog({ label, onClose, children }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => dialog.current?.showModal(), []);
  return (
    <dialog
      ref={dialog}
      aria-label={label}
      onClose={onClose}
      // The dialog has no padding, so a click on itself is a click next to its content.
      onClick={(event) => event.target === dialog.current && dialog.current.close()}
      className="mx-2 mt-auto mb-2 max-h-[calc(100dvh-5rem)] w-auto max-w-none animate-appear overflow-hidden rounded-[2.375rem] bg-white text-ink backdrop:bg-black/40 open:flex sm:m-auto sm:w-[min(35rem,calc(100vw-3rem))]"
    >
      <div className="relative flex min-h-0 w-full flex-col">
        <IconButton
          icon="close"
          label="Zamknij"
          onClick={() => dialog.current?.close()}
          className="absolute top-4 right-4 z-10 bg-fill hover:bg-ink/10"
        />
        {children}
      </div>
    </dialog>
  );
}
