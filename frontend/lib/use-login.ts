"use client";

import { useEffect, useState } from "react";
import { ApiError, readMe } from "./api";
import { auth } from "./auth";

export type Login =
  | { state: "checking" }
  | { state: "out"; problem?: string }
  | { state: "refused" } // logged in to Google, but not on the list
  | { state: "broken" }
  | { state: "in"; email: string | null };

const NOT_INVITED = "Ten adres nie jest na liście zaproszonych.";
const FAILED = "Logowanie się nie udało. Spróbuj jeszcze raz.";

// Read once, before the Supabase client changes the address.
const refused = typeof window === "undefined" ? undefined : readProblem();

/** Follows the person through the login, also when they log out in another tab. */
export function useLogin(): Login {
  const [login, setLogin] = useState<Login>({ state: "checking" });

  useEffect(() => {
    let active = true;
    let person: string | null | undefined;
    let unsubscribe = () => {};
    const show = (next: Login) => active && setLogin(next);
    if (refused) window.history.replaceState(null, "", window.location.pathname);

    const enter = () =>
      readMe().then(
        ({ email }) => show({ state: "in", email }),
        (error) => show(refusal(error)),
      );

    auth()
      .then(async (client) => {
        if (!client) return enter();
        // Waits until the one-time code from the address is exchanged for a session.
        const { error } = await client.auth.initialize();
        const problem = refused ?? (error ? FAILED : undefined);
        if (!active) return;
        const { data } = client.auth.onAuthStateChange((_, session) => {
          const next = session?.user.id ?? null;
          // The same person comes again with every renewed token and return to the tab.
          if (next === person) return;
          person = next;
          if (!next) show({ state: "out", problem });
          // Later, because the client is locked until this function returns.
          else setTimeout(enter);
        });
        unsubscribe = () => data.subscription.unsubscribe();
      })
      .catch(() => show({ state: "broken" }));

    return () => {
      active = false;
      unsubscribe();
    };
  }, []);

  return login;
}

function refusal(error: unknown): Login {
  if (error instanceof ApiError && error.status === 403) return { state: "refused" };
  if (error instanceof ApiError && error.status === 401) return { state: "out", problem: FAILED };
  return { state: "broken" };
}

/** Supabase reports a failed login in the address. */
function readProblem(): string | undefined {
  const url = new URL(window.location.href);
  const answer = url.searchParams.has("error")
    ? url.searchParams
    : new URLSearchParams(url.hash.slice(1));
  if (!answer.has("error")) return undefined;
  // The person closed Google's window themselves, so there is nothing to explain.
  if (answer.get("error") === "access_denied" && !answer.has("error_code")) return undefined;
  return answer.get("error_code") === "signup_disabled" ? NOT_INVITED : FAILED;
}
