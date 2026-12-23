"use client";

import { useState } from "react";
import { downloadPdf } from "@/lib/api";
import { Button } from "./button";

/** Downloads the chosen trip as a file. `id` is the conversation. */
export function PdfButton({ id, plain }: { id: string; plain?: boolean }) {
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
    <div className="flex flex-col gap-2">
      <Button plain={plain} disabled={busy} onClick={download}>
        {busy ? "Przygotowuję PDF…" : "Pobierz PDF"}
      </Button>
      {failed && (
        <p role="alert" className="text-[0.9375rem]">
          Nie udało się przygotować pliku. Spróbuj jeszcze raz.
        </p>
      )}
    </div>
  );
}
