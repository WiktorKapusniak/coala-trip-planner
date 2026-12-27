"use client";

import { useEffect, useState } from "react";
import { readProfile, saveProfile } from "@/lib/api";
import type { Profile, Usual } from "@/lib/types";
import { Button, IconButton } from "./button";
import { CarFields } from "./car-fields";
import { Dialog } from "./dialog";
import { citiesOf, Field, PeopleFields, Stepper } from "./fields";

/** What Coala remembers about the person, all of it, with the way to correct and forget it. */
export function ProfileDialog({ onClose }: { onClose: () => void }) {
  const [profile, setProfile] = useState<Profile | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    readProfile().then(setProfile, () => setFailed(true));
  }, []);

  return (
    <Dialog label="Twój profil" onClose={onClose}>
      {profile ? (
        <ProfileForm profile={profile} onSaved={onClose} />
      ) : (
        <div role="status" className="p-5 pb-8 sm:p-7">
          <h2 className="min-h-11 content-center pr-14 text-card font-semibold">Twój profil</h2>
          <p className="mt-2 text-soft">
            {failed ? "Nie mogę wczytać profilu. Spróbuj za chwilę." : "Wczytuję…"}
          </p>
        </div>
      )}
    </Dialog>
  );
}

function ProfileForm({ profile, onSaved }: { profile: Profile; onSaved: () => void }) {
  const [usual, setUsual] = useState(profile.usual);
  const [rejected, setRejected] = useState(profile.rejected);
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState(false);
  const change = (changes: Partial<Usual>) => setUsual((before) => ({ ...before, ...changes }));

  async function save() {
    setSaving(true);
    setFailed(false);
    try {
      // A guess that nobody corrected stays a guess, so it goes on following the last trip.
      await saveProfile(profile.guessed && usual === profile.usual ? null : usual, rejected);
      onSaved();
    } catch {
      setFailed(true);
      setSaving(false);
    }
  }

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        if (!saving) save();
      }}
      className="flex min-h-0 flex-1 flex-col"
    >
      {/* Does not scroll, or the button that closes the window would cover the ones below. */}
      <h2 className="min-h-14 shrink-0 content-end px-5 pr-18 pb-1.5 text-card font-semibold sm:px-7">
        Twój profil
      </h2>
      <div className="flex min-h-0 flex-col gap-6 overflow-y-auto overscroll-contain px-5 pt-1 pb-6 sm:px-7">
        <p className="text-small text-pretty text-soft">
          Od tego Coala zaczyna każdą nową podróż.
          {profile.guessed && " Na razie są tu dane z ostatniej podróży."}
        </p>
        <Field
          label="Skąd zwykle ruszasz"
          hint="Do trzech miast, po przecinku."
          defaultValue={usual.origins.join(", ")}
          onChange={(event) => {
            const origins = citiesOf(event.target.value);
            const wrong = origins.length > 3 || origins.some((city) => city.length < 2);
            event.target.setCustomValidity(wrong ? "Podaj najwyżej trzy miasta, pełnymi nazwami." : "");
            change({ origins });
          }}
        />
        <section aria-label="Kto zwykle jedzie">
          <h3 className="mb-1 text-small font-medium">Kto zwykle jedzie</h3>
          <PeopleFields
            group={{ adults: usual.adults ?? 1, children_ages: usual.children_ages }}
            onChange={change}
          />
        </section>
        <section aria-label="Bagaż dla wszystkich razem">
          <h3 className="mb-1 text-small font-medium">Bagaż dla wszystkich razem</h3>
          <Stepper
            label="Podręczny"
            value={usual.cabin_bags}
            max={8}
            onChange={(cabin_bags) => change({ cabin_bags })}
          />
          <Stepper
            label="Rejestrowany"
            value={usual.checked_bags}
            max={16}
            onChange={(checked_bags) => change({ checked_bags })}
          />
        </section>
        <section aria-label="Twoje auto">
          <h3 className="text-small font-medium">Twoje auto</h3>
          <p className="mt-1 mb-3 text-small text-pretty text-soft">
            Z tego liczę paliwo, gdy jedziesz autem.
          </p>
          <CarFields car={usual.car} onChange={(car) => change({ car })} />
        </section>
        <section aria-label="Miejsca nie dla Ciebie">
          <h3 className="text-small font-medium">Miejsca nie dla Ciebie</h3>
          <p className="mt-1 text-small text-pretty text-soft">
            {rejected.length
              ? "Coala ich nie proponuje. Usuń te, które znów wchodzą w grę."
              : "Miejsca, które odrzucisz w rozmowie, pojawią się tutaj."}
          </p>
          <ul className="mt-2 divide-y divide-line">
            {rejected.map((one) => (
              <li key={one.place} className="flex items-center justify-between gap-3 py-1.5">
                <span className="min-w-0">
                  <span className="block font-medium break-words">{one.place}</span>
                  {one.why && <span className="block text-small text-soft">{one.why}</span>}
                </span>
                <IconButton
                  icon="close"
                  size={18}
                  label={`Usuń z listy: ${one.place}`}
                  onClick={() => setRejected(rejected.filter((other) => other !== one))}
                  className="hover:bg-fill"
                />
              </li>
            ))}
          </ul>
        </section>
      </div>
      <div className="flex flex-col gap-3 border-t border-line p-4 sm:px-7">
        {failed && (
          <p role="alert" className="text-small">
            Nie udało się zapisać. Spróbuj za chwilę.
          </p>
        )}
        <Button type="submit" disabled={saving}>
          {saving ? "Zapisuję…" : "Zapisz"}
        </Button>
      </div>
    </form>
  );
}
