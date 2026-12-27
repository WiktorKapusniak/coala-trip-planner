"use client";

import { useId } from "react";
import { IconButton } from "./button";

const BOX =
  "min-h-12 w-full rounded-tile bg-fill px-4 text-body outline-offset-0 placeholder:text-muted";

type FieldProps = Omit<React.ComponentProps<"input">, "id" | "className"> & {
  label: string;
  hint?: string;
};

export function Field({ label, hint, ...props }: FieldProps) {
  const id = useId();
  return (
    <div className="min-w-0 flex-1">
      <label htmlFor={id} className="mb-1.5 block text-small font-medium">
        {label}
      </label>
      <input
        {...props}
        id={id}
        aria-describedby={hint && `${id}-hint`}
        className={BOX}
      />
      {hint && (
        <p id={`${id}-hint`} className="mt-1.5 text-note text-pretty text-muted">
          {hint}
        </p>
      )}
    </div>
  );
}

type ChoiceProps<T extends string> = {
  label: string;
  options: Record<T, string>;
  value: T;
  onChange: (value: T) => void;
};

/** A few short options side by side, one of them marked. */
export function Choice<T extends string>({ label, options, value, onChange }: ChoiceProps<T>) {
  const name = useId();
  return (
    <fieldset className="flex gap-1 rounded-full bg-fill p-1">
      <legend className="sr-only">{label}</legend>
      {(Object.keys(options) as T[]).map((option) => (
        <label
          key={option}
          className="flex min-h-11 flex-1 cursor-pointer items-center justify-center rounded-full px-1 text-center text-small font-medium has-checked:bg-ink has-checked:text-white has-focus-visible:outline-3 has-focus-visible:outline-offset-2 has-focus-visible:outline-ink"
        >
          <input
            type="radio"
            name={name}
            checked={value === option}
            onChange={() => onChange(option)}
            className="sr-only"
          />
          {options[option]}
        </label>
      ))}
    </fieldset>
  );
}

type StepperProps = {
  label: string;
  value: number;
  min?: number;
  max: number;
  onChange: (value: number) => void;
};

export function Stepper({ label, value, min = 0, max, onChange }: StepperProps) {
  return (
    <div role="group" aria-label={label} className="flex min-h-12 items-center justify-between gap-3">
      <span>{label}</span>
      <span className="flex items-center gap-1">
        <IconButton
          icon="minus"
          label={`${label}: mniej`}
          disabled={value <= min}
          onClick={() => onChange(value - 1)}
          className="bg-fill hover:bg-ink/10 disabled:text-ink/25"
        />
        <output className="w-8 text-center font-semibold tabular-nums">{value}</output>
        <IconButton
          icon="plus"
          label={`${label}: więcej`}
          disabled={value >= max}
          onClick={() => onChange(value + 1)}
          className="bg-fill hover:bg-ink/10 disabled:text-ink/25"
        />
      </span>
    </div>
  );
}

export type Group = { adults: number; children_ages: number[] };

const AGES = Array.from({ length: 18 }, (_, age) => age);
const NEW_CHILD = 7;

/** The age decides about the price of a flight and a bed, so every child has its own. */
export function PeopleFields({ group, onChange }: { group: Group; onChange: (group: Group) => void }) {
  const { adults, children_ages: ages } = group;
  const setAges = (ages: number[]) => onChange({ adults, children_ages: ages });
  return (
    <div>
      <Stepper
        label="Dorośli"
        value={adults}
        min={1}
        max={8}
        onChange={(adults) => onChange({ adults, children_ages: ages })}
      />
      <Stepper
        label="Dzieci"
        value={ages.length}
        max={7}
        onChange={(count) => setAges(count > ages.length ? [...ages, NEW_CHILD] : ages.slice(0, -1))}
      />
      {ages.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-2">
          {ages.map((age, index) => (
            <label key={index} className="flex min-h-11 items-center gap-1 rounded-full bg-fill pr-3 pl-4 text-small">
              {index + 1}. dziecko:
              <select
                value={age}
                onChange={(event) => setAges(ages.with(index, Number(event.target.value)))}
                className="min-h-11 rounded-full bg-transparent font-semibold"
              >
                {AGES.map((years) => (
                  <option key={years} value={years}>
                    {years ? `${years} l.` : "poniżej roku"}
                  </option>
                ))}
              </select>
            </label>
          ))}
        </div>
      )}
    </div>
  );
}

/** "Gdańsk, Warszawa" -> ["Gdańsk", "Warszawa"] */
export const citiesOf = (text: string) =>
  text
    .split(",")
    .map((city) => city.trim())
    .filter(Boolean);
