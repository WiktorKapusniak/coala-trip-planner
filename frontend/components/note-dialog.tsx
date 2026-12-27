"use client";

import { useState } from "react";
import { ApiError } from "@/lib/api";
import { when, type FactKey } from "@/lib/brief";
import { HIRED, isByRoad, TRANSPORTS } from "@/lib/road";
import type { Brief, NoteEdit, Transport } from "@/lib/types";
import { Button } from "./button";
import { CamperFields } from "./camper-fields";
import { CarFields } from "./car-fields";
import { Dialog } from "./dialog";
import { Choice, citiesOf, Field, PeopleFields } from "./fields";
import { RouteFields, toEdit } from "./route-fields";

const TITLES: Record<FactKey, string> = {
  transport: "Czym jedziesz?",
  origins: "Skąd ruszasz?",
  destination: "Dokąd?",
  dates: "Kiedy?",
  people: "Ile osób jedzie?",
  budget: "Ile chcesz wydać?",
};

const MAX_ORIGINS = 3;

type Props = {
  brief: Brief;
  fact: FactKey;
  onSave: (edit: NoteEdit) => Promise<void>;
  onClose: () => void;
};

/** Changes one thing in the note, at once and without the agent. */
export function NoteDialog({ brief, fact, onSave, onClose }: Props) {
  const [edit, setEdit] = useState<NoteEdit>(() => startOf(brief, fact));
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  async function save() {
    setSaving(true);
    setProblem(null);
    try {
      await onSave(edit);
      onClose();
    } catch (error) {
      setProblem((error instanceof ApiError && error.reason) || "Nie udało się zapisać. Spróbuj za chwilę.");
      setSaving(false);
    }
  }

  return (
    <Dialog label={TITLES[fact]} onClose={onClose}>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          if (!saving) save();
        }}
        className="flex min-h-0 flex-col gap-5 overflow-y-auto overscroll-contain p-5 sm:p-7"
      >
        <h2 className="min-h-11 content-center pr-14 text-card font-semibold">{TITLES[fact]}</h2>
        <Fields fact={fact} brief={brief} edit={edit} onChange={setEdit} />
        {problem && (
          <p role="alert" className="rounded-tile bg-fill px-4 py-3 text-small text-pretty">
            {problem}
          </p>
        )}
        <Button type="submit" disabled={saving}>
          {saving ? "Zapisuję…" : "Zapisz"}
        </Button>
      </form>
    </Dialog>
  );
}

type FieldsProps = {
  fact: FactKey;
  brief: Brief;
  edit: NoteEdit;
  onChange: (edit: NoteEdit) => void;
};

function Fields({ fact, brief, edit, onChange }: FieldsProps) {
  switch (fact) {
    case "transport":
      return <TransportFields brief={brief} edit={edit} onChange={onChange} />;
    case "origins":
      return (
        <Origins
          cities={brief.origins}
          byCar={isByRoad(brief.transport)}
          onChange={(origins) => onChange({ origins })}
        />
      );
    case "destination":
      return <RouteFields brief={brief} onChange={onChange} />;
    case "dates":
      return <Dates brief={brief} edit={edit} onChange={onChange} />;
    case "people":
      return (
        <PeopleFields
          group={{ adults: edit.adults ?? 1, children_ages: edit.children_ages ?? [] }}
          onChange={onChange}
        />
      );
    case "budget":
      return <Budget brief={brief} onChange={onChange} />;
  }
}

const ABOUT: Record<Transport, string> = {
  plane: "Porównam loty i noclegi.",
  car: "Własnym autem. Policzę całą drogę z domu i z powrotem: kilometry, paliwo, winiety i opłaty.",
  camper: "Policzę drogę z domu i z powrotem, a zamiast hoteli poszukam kempingów.",
  own: "Pociąg albo autokar we własnym zakresie. Poszukam tylko noclegów.",
};

function TransportFields({ brief, edit, onChange }: Omit<FieldsProps, "fact">) {
  const transport = edit.transport ?? brief.transport;
  return (
    <div className="flex flex-col gap-4">
      <Choice
        label="Czym jedziesz"
        options={TRANSPORTS}
        value={transport}
        onChange={(next) => onChange({ ...edit, transport: next })}
      />
      <p className="text-small text-pretty text-soft">{ABOUT[transport]}</p>
      {transport === "plane" && (
        <div className="flex flex-col gap-2">
          <h3 className="text-small font-medium">Wynajęte auto na miejscu</h3>
          <Choice
            label="Wynajęte auto na miejscu"
            options={HIRED}
            value={edit.hired_car ?? brief.hired_car}
            onChange={(hired_car) => onChange({ transport, hired_car })}
          />
          <p className="text-small text-pretty text-soft">
            Od lądowania do lotu powrotnego. Na trasie przez kilka miejsc doliczę paliwo i opłaty.
          </p>
        </div>
      )}
      {transport === "camper" && (
        <CamperFields
          camper={edit.camper ?? brief.camper}
          onChange={(camper) => onChange({ transport, camper })}
        />
      )}
      {transport === "car" && (
        <CarFields car={edit.car ?? brief.car} onChange={(car) => onChange({ transport, car })} />
      )}
    </div>
  );
}

type OriginsProps = { cities: string[]; byCar: boolean; onChange: (cities: string[]) => void };

function Origins({ cities, byCar, onChange }: OriginsProps) {
  const most = byCar ? 1 : MAX_ORIGINS;
  return (
    <Field
      label="Miasto"
      hint={
        byCar
          ? "Stąd liczę drogę autem i tu się kończy."
          : "Możesz podać do trzech, po przecinku. Porównam loty ze wszystkich."
      }
      autoFocus
      required
      defaultValue={cities.slice(0, most).join(", ")}
      onChange={(event) => {
        const typed = citiesOf(event.target.value);
        event.target.setCustomValidity(
          typed.length > most ? `Podaj ${byCar ? "jedno miasto" : "najwyżej trzy miasta"}.` : "",
        );
        onChange(typed);
      }}
    />
  );
}

function Dates({ brief, edit, onChange }: Omit<FieldsProps, "fact">) {
  const today = new Date().toLocaleDateString("sv");
  const start = edit.departure_date ?? "";
  const end = edit.return_date ?? "";
  const loose = brief.period && (brief.flex_days > 0 || !brief.departure_date);
  return (
    <div>
      <div className="flex gap-3 max-sm:flex-col">
        <Field
          label="Wyjazd"
          type="date"
          required
          min={today}
          value={start}
          onChange={(event) => {
            const departure = event.target.value;
            // The trip keeps its length when only its start moves.
            const moved = departure && start && end ? shift(departure, distance(start, end)) : end;
            onChange({ departure_date: departure, return_date: moved });
          }}
        />
        <Field
          label="Powrót"
          type="date"
          required
          min={start ? shift(start, 1) : today}
          value={end}
          onChange={(event) => onChange({ departure_date: start, return_date: event.target.value })}
        />
      </div>
      {loose && (
        <p className="mt-3 text-small text-pretty text-soft">
          Teraz szukam w terminie {when(brief)}. Po zapisaniu sprawdzę tylko wybrane dni.
        </p>
      )}
    </div>
  );
}

function Budget({ brief, onChange }: Pick<FieldsProps, "brief" | "onChange">) {
  const [amount, setAmount] = useState(brief.budget?.toString() ?? "");
  const [each, setEach] = useState(brief.budget_per_person);
  const update = (amount: string, each: boolean) => {
    setAmount(amount);
    setEach(each);
    onChange(
      Number(amount) ? { budget: Number(amount), budget_per_person: each } : { forget: ["budget"] },
    );
  };
  return (
    <div className="flex flex-col gap-4">
      <Field
        label="Kwota w złotych"
        hint="Zostaw puste, jeśli nie masz limitu."
        type="number"
        inputMode="numeric"
        autoFocus
        min={1}
        value={amount}
        onChange={(event) => update(event.target.value, each)}
      />
      <Choice
        label="Kwota jest"
        options={{ all: "Razem", each: "Na osobę" }}
        value={each ? "each" : "all"}
        onChange={(kind) => update(amount, kind === "each")}
      />
    </div>
  );
}

/** What is sent when the user changes nothing. */
function startOf(brief: Brief, fact: FactKey): NoteEdit {
  switch (fact) {
    case "transport":
      return { transport: brief.transport };
    case "origins":
      return { origins: brief.origins };
    case "destination":
      return toEdit(brief);
    case "dates":
      return { departure_date: brief.departure_date, return_date: brief.return_date };
    case "people":
      return { adults: brief.adults ?? 1, children_ages: brief.children_ages };
    case "budget":
      return brief.budget
        ? { budget: brief.budget, budget_per_person: brief.budget_per_person }
        : { forget: ["budget"] };
  }
}

const DAY = 86_400_000;
const distance = (from: string, to: string) => (Date.parse(to) - Date.parse(from)) / DAY;
const shift = (date: string, days: number) =>
  new Date(Date.parse(date) + days * DAY).toISOString().slice(0, 10);
