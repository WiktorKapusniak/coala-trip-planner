"use client";

import { useState } from "react";
import { photoOfTheDay } from "@/lib/start-photos";
import { Account } from "./account";
import { Composer } from "./composer";
import { IconButton } from "./button";
import { Logo } from "./logo";
import { StandInNote } from "./stand-in-note";
import { StartPhoto } from "./start-photo";

const IDEAS = [
  "Ciepło w maju, do 3000 zł",
  "Weekend w mieście na piechotę",
  "Mam daty, nie mam pomysłu",
];

type Props = {
  email: string | null;
  /** The test mode without AI. */
  standIn: boolean;
  /** Such as a saved trip that cannot be opened. */
  problem: string | null;
  onSend: (text: string) => void;
  onTrips: () => void;
};

/** On a phone the message box lies at the bottom, near the thumb, and higher on wide screens. */
export function StartScreen({ email, standIn, problem, onSend, onTrips }: Props) {
  const [photo] = useState(photoOfTheDay);
  return (
    <div className="relative flex min-h-dvh flex-col">
      <StartPhoto photo={photo} />
      <header className="relative flex items-center justify-between gap-2 px-4 pt-[max(0.875rem,env(safe-area-inset-top))] sm:px-7">
        <Logo />
        <nav className="flex items-center gap-2">
          <button
            type="button"
            onClick={onTrips}
            className="press hidden min-h-11 rounded-full px-4 text-small font-medium hover:bg-white/40 sm:block"
          >
            Moje podróże
          </button>
          <IconButton
            icon="list"
            label="Moje podróże"
            onClick={onTrips}
            className="glass sm:hidden"
          />
          <Account email={email} className="glass" />
        </nav>
      </header>
      <main className="relative flex flex-1 flex-col px-3 pt-[clamp(1.75rem,6vh,4rem)] pb-[max(1rem,env(safe-area-inset-bottom))] sm:items-center sm:px-5 sm:text-center">
        <h1 className="px-2 text-[clamp(3.25rem,7.2vw,6.5rem)] leading-none font-semibold tracking-[-0.05em] text-balance">
          Dokąd tym razem?
        </h1>
        <p className="mt-4 max-w-[34em] px-2 text-pretty text-[#333338] sm:mt-5 sm:text-[1.3125rem] sm:leading-[1.8125rem] sm:text-balance">
          Napisz, skąd ruszasz, kiedy masz wolne i ile chcesz wydać. Jeśli nie wiesz dokąd, podsunę
          kilka miejsc.
        </p>
        <Composer
          large
          busy={false}
          hint="Mam wolny tydzień w maju"
          onSend={onSend}
          className="glass w-full max-w-170 rounded-[2.125rem] p-2 text-left max-sm:order-last max-sm:mt-3 sm:mt-11"
        />
        {problem && (
          <p
            role="alert"
            className="mt-4 rounded-tile bg-white px-4 py-3 text-left text-small text-pretty"
          >
            {problem}
          </p>
        )}
        {standIn ? (
          <StandInNote className="mt-4 max-w-170 max-sm:mt-auto" />
        ) : (
          <ul
            aria-label="Od czego zacząć"
            className="flex flex-wrap gap-2 max-sm:mt-auto max-sm:flex-col max-sm:items-start max-sm:pt-10 sm:mt-4 sm:justify-center sm:gap-2.5"
          >
            {IDEAS.map((idea) => (
              <li key={idea}>
                <button
                  type="button"
                  onClick={() => onSend(idea)}
                  className="glass press min-h-11 rounded-full px-4.5 text-small font-medium hover:bg-white"
                >
                  {idea}
                </button>
              </li>
            ))}
          </ul>
        )}
      </main>
      <p className="glass-dark absolute right-5 bottom-5 rounded-full px-3.5 py-1.5 text-note font-medium max-sm:hidden">
        {photo.place}. Fot. {photo.author}
      </p>
    </div>
  );
}
