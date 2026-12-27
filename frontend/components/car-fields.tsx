import { useState } from "react";
import { FUELS, USUAL_LITRES } from "@/lib/road";
import type { Car, Fuel } from "@/lib/types";
import { Choice, Field } from "./fields";

type Props = { car: Car | null; onChange: (car: Car) => void };

/** What the car burns. The cost of the way depends on it. */
export function CarFields({ car, onChange }: Props) {
  const [fuel, setFuel] = useState<Fuel>(car?.fuel ?? "petrol");
  const [amount, setAmount] = useState(car?.consumption?.toString() ?? "");
  const update = (fuel: Fuel, amount: string) => {
    setFuel(fuel);
    setAmount(amount);
    onChange({ fuel, consumption: Number(amount) || null });
  };
  return (
    <div className="flex flex-col gap-4">
      <Choice label="Paliwo" options={FUELS} value={fuel} onChange={(next) => update(next, amount)} />
      <Field
        label="Spalanie na 100 km, w litrach"
        hint={`Zostaw puste, a przyjmę ${USUAL_LITRES[fuel].toLocaleString("pl-PL")} l.`}
        type="number"
        inputMode="decimal"
        min={2}
        max={30}
        step={0.1}
        value={amount}
        onChange={(event) => update(fuel, event.target.value)}
      />
    </div>
  );
}
