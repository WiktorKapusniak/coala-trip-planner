"use client";

import { useState } from "react";
import { downloadPdf } from "@/lib/api";
import { Button } from "./button";
import { Icon } from "./icon";

type Props = { id: string; plain?: boolean; className?: string };

/** Downloads the chosen trip as a file. `id` is the conversation. */
export function PdfButton({ id, plain, className = "" }: Props) {
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  async function download() {
    setBusy(true);
    setFailed(false);
    try {
      await downloadPdf(id);
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className={`flex flex-col gap-2 ${className}`}>
      <Button plain={plain} disabled={busy} onClick={download}>
        <Icon name="download" />
        {busy ? "Przygotowuję PDF…" : "Pobierz PDF"}
      </Button>
      {failed && (
        <p role="alert" className="text-small">
          Nie udało się przygotować pliku. Spróbuj jeszcze raz.
        </p>
      )}
    </div>
  );
}
