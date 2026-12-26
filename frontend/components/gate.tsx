"use client";

import { useEffect, useState } from "react";
import { signIn, signOut } from "@/lib/auth";
import { wakeOnReturn } from "@/lib/server";
import { photoOfTheDay } from "@/lib/start-photos";
import { useLogin } from "@/lib/use-login";
import { Button } from "./button";
import { Chat } from "./chat";
import { Koala } from "./logo";
import { StartPhoto } from "./start-photo";

/** Shows the chat to invited people and the login screen to everyone else. */
export function Gate() {
  const login = useLogin();
  useEffect(wakeOnReturn, []);
  switch (login.state) {
    case "checking":
      return <Checking />;
    case "in":
      return <Chat key={login.email} email={login.email} />;
    case "out":
      return <LoginScreen problem={login.problem} />;
    case "refused":
      return (
        <Screen
          title="Tego konta nie ma na liście"
          text="Wejść mogą tylko zaproszone osoby. Poproś o dodanie adresu albo wybierz inne konto Google."
        >
          <Button onClick={signOut}>Wybierz inne konto</Button>
        </Screen>
      );
    case "broken":
      return (
        <Screen title="Serwer nie odpowiada" text="Spróbuj za chwilę.">
          <Button onClick={() => window.location.reload()}>Odśwież</Button>
        </Screen>
      );
  }
}

/** An awake server answers in a moment, so the longer wait means that it was asleep. */
const ASLEEP_AFTER_MS = 3000;

function Checking() {
  const [asleep, setAsleep] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setAsleep(true), ASLEEP_AFTER_MS);
    return () => clearTimeout(timer);
  }, []);

  return (
    <main
      role="status"
      className="grid min-h-dvh place-content-center justify-items-center p-5 text-center"
    >
      <Koala size={88} />
      {asleep ? (
        <>
          <h1 className="mt-4 text-head font-semibold">Coala się budzi</h1>
          <p className="mt-2 max-w-80 text-balance text-soft">
            Serwer zasypia, gdy nikt z niego nie korzysta. Budzenie trwa zwykle minutę lub dwie.
          </p>
        </>
      ) : (
        <span className="sr-only">Sprawdzam logowanie</span>
      )}
    </main>
  );
}

function LoginScreen({ problem }: { problem?: string }) {
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  async function start() {
    setBusy(true);
    setFailed(false);
    try {
      await signIn();
    } catch {
      setFailed(true);
      setBusy(false);
    }
  }

  return (
    <Screen
      title="Zaloguj się do Coali"
      text="Zaplanuj podróż w rozmowie. Aplikacja jest dla zaproszonych osób."
      problem={failed ? "Nie mogę otworzyć logowania Google. Spróbuj za chwilę." : problem}
    >
      <Button
        plain
        onClick={start}
        disabled={busy}
        className="bg-white! px-4! shadow-[0_0_0_1px_rgb(0_0_0/0.14)] hover:bg-fill!"
      >
        <GoogleLogo />
        Zaloguj się przez Google
      </Button>
    </Screen>
  );
}

type ScreenProps = { title: string; text: string; problem?: string; children: React.ReactNode };

function Screen({ title, text, problem, children }: ScreenProps) {
  const [photo] = useState(photoOfTheDay);
  return (
    <main className="relative grid min-h-dvh grid-cols-[minmax(0,25rem)] place-content-center p-5">
      <StartPhoto photo={photo} low />
      <div className="relative flex flex-col rounded-[2.25rem] bg-white px-6 pt-9 pb-7 text-center shadow-[0_30px_80px_rgb(0_0_0/0.28)] sm:px-8 sm:pb-8">
        <span className="mx-auto">
          <Koala size={88} />
        </span>
        <h1 className="mt-4 text-head font-semibold text-balance">{title}</h1>
        <p className="mt-2 mb-6 text-balance text-soft">{text}</p>
        {problem && (
          <p role="alert" className="mb-4 rounded-tile bg-fill px-4 py-3 text-small text-pretty">
            {problem}
          </p>
        )}
        {children}
      </div>
    </main>
  );
}

/** Google asks for its own colours on a white button. */
function GoogleLogo() {
  return (
    <svg width="18" height="18" viewBox="0 0 18 18" aria-hidden>
      <path
        fill="#4285f4"
        d="M17.64 9.2c0-.637-.057-1.251-.164-1.84H9v3.481h4.844a4.14 4.14 0 0 1-1.796 2.716v2.259h2.908c1.702-1.567 2.684-3.875 2.684-6.615z"
      />
      <path
        fill="#34a853"
        d="M9 18c2.43 0 4.467-.806 5.956-2.18l-2.908-2.259c-.806.54-1.837.86-3.048.86-2.344 0-4.328-1.584-5.036-3.711H.957v2.332A8.997 8.997 0 0 0 9 18z"
      />
      <path
        fill="#fbbc05"
        d="M3.964 10.71A5.41 5.41 0 0 1 3.682 9c0-.593.102-1.17.282-1.71V4.958H.957A8.996 8.996 0 0 0 0 9c0 1.452.348 2.827.957 4.042l3.007-2.332z"
      />
      <path
        fill="#ea4335"
        d="M9 3.58c1.321 0 2.508.454 3.44 1.345l2.582-2.58C13.463.891 11.426 0 9 0A8.997 8.997 0 0 0 .957 4.958L3.964 7.29C4.672 5.163 6.656 3.58 9 3.58z"
      />
    </svg>
  );
}
