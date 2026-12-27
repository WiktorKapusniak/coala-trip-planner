import { useState } from "react";
import { CAMPER_LITRES, USUAL_CAMPER } from "@/lib/road";
import type { Camper } from "@/lib/types";
import { Choice, Field } from "./fields";

type Props = { camper: Camper | null; onChange: (camper: Camper) => void };

/** Whose the camper is, what it burns and what its hire costs. */
export function CamperFields({ camper, onChange }: Props) {
  const [now, setNow] = useState(camper ?? USUAL_CAMPER);
  const change = (part: Partial<Camper>) => {
    const next = { ...now, ...part };
    setNow(next);
    onChange(next);
  };
  return (
    <div className="flex flex-col gap-4">
      <Choice
        label="Czyj kamper"
        options={{ hired: "Wynajęty", own: "Własny" }}
        value={now.hired ? "hired" : "own"}
        onChange={(whose) => change({ hired: whose === "hired" })}
      />
      {now.hired && (
        <Field
          label="Cena wynajmu za dobę, w złotych"
          hint="Zostaw puste, a przyjmę szacunek z polskich cenników."
          type="number"
          inputMode="numeric"
          min={1}
          max={10000}
          defaultValue={now.price_per_day ?? ""}
          onChange={(event) => change({ price_per_day: Number(event.target.value) || null })}
        />
      )}
      <Field
        label="Spalanie na 100 km, w litrach"
        hint={`Zostaw puste, a przyjmę ${CAMPER_LITRES} l oleju napędowego.`}
        type="number"
        inputMode="decimal"
        min={4}
        max={40}
        step={0.1}
        defaultValue={now.consumption ?? ""}
        onChange={(event) => change({ consumption: Number(event.target.value) || null })}
      />
    </div>
  );
}
