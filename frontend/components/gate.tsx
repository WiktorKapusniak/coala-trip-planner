"use client";

import { useState } from "react";
import { signIn, signOut } from "@/lib/auth";
import { useLogin } from "@/lib/use-login";
import { Button } from "./button";
import { Chat } from "./chat";
import { Koala } from "./koala";

/** Shows the chat to invited people and the login screen to everyone else. */
export function Gate() {
  const login = useLogin();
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

function Checking() {
  return (
    <main role="status" className="grid min-h-dvh place-content-center">
      <Koala className="w-28" />
      <span className="sr-only">Sprawdzam logowanie</span>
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
      <Button plain onClick={start} disabled={busy} className="px-4!">
        <GoogleLogo />
        Zaloguj się przez Google
      </Button>
    </Screen>
  );
}

type ScreenProps = { title: string; text: string; problem?: string; children: React.ReactNode };

function Screen({ title, text, problem, children }: ScreenProps) {
  return (
    <main className="horizon grid min-h-dvh grid-cols-[minmax(0,28rem)] place-content-center px-4 pt-7">
      <div className="glass flex flex-col items-stretch gap-4 rounded-[2.5rem] px-6 pt-9 pb-7 text-center sm:px-9 sm:pt-10 sm:pb-9">
        <p className="flex flex-col items-center gap-2 text-lg font-bold tracking-tight">
          <Koala className="w-28" /> Coala
        </p>
        <h1 className="text-[2.125rem] leading-[1.05] font-semibold tracking-[-0.04em] text-balance sm:text-4xl">
          {title}
        </h1>
        <p className="text-balance text-muted">{text}</p>
        {problem && (
          <p role="alert" className="rounded-2xl bg-sun-soft px-4 py-3 text-pretty">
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
