"use client";

import { useState } from "react";
import { signIn, signOut } from "@/lib/auth";
import { useLogin } from "@/lib/use-login";
import { Chat } from "./chat";

/** Shows the chat to invited people and the login screen to everyone else. */
export function Gate() {
  const login = useLogin();
  switch (login.state) {
    case "checking":
      return null;
    case "in":
      return <Chat key={login.email} email={login.email} />;
    case "out":
      return <LoginScreen problem={login.problem} />;
    case "refused":
      return (
        <Screen text="Tego konta Google nie ma na liście zaproszonych. Poproś o dodanie adresu albo wybierz inne konto.">
          <Button onClick={signOut}>Wybierz inne konto</Button>
        </Screen>
      );
    case "broken":
      return (
        <Screen text="Serwer nie odpowiada. Spróbuj za chwilę.">
          <Button onClick={() => window.location.reload()}>Odśwież</Button>
        </Screen>
      );
  }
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
      text="Zaplanuj podróż w rozmowie. Aplikacja jest dla zaproszonych osób."
      problem={failed ? "Nie mogę otworzyć logowania Google. Spróbuj za chwilę." : problem}
    >
      <Button onClick={start} disabled={busy}>
        Zaloguj się przez Google
      </Button>
    </Screen>
  );
}

function Screen(props: { text: string; problem?: string; children: React.ReactNode }) {
  return (
    <main className="mx-auto flex min-h-dvh max-w-md flex-col items-start justify-center gap-6 px-4">
      <h1 className="text-5xl font-semibold tracking-tight">Coala</h1>
      <p className="text-lg text-pretty">{props.text}</p>
      {props.problem && (
        <p role="alert" className="rounded-2xl border border-ink px-4 py-3">
          {props.problem}
        </p>
      )}
      {props.children}
    </main>
  );
}

function Button(props: React.ComponentProps<"button">) {
  return (
    <button
      {...props}
      className="h-12 rounded-full bg-sun px-7 font-semibold hover:bg-[#ffcc00] disabled:bg-mist disabled:text-muted"
    />
  );
}
