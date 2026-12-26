import { createClient, type SupabaseClient } from "@supabase/supabase-js";
import { askAwake } from "./server";

type LoginOptions = { supabase_url: string | null; publishable_key: string | null };

let connection: Promise<SupabaseClient | null> | undefined;

/** The Supabase client, or null when the server runs without login on somebody's own computer. */
export function auth(): Promise<SupabaseClient | null> {
  connection ??= connect();
  // After a failure the next call tries again.
  connection.catch(() => (connection = undefined));
  return connection;
}

async function connect() {
  // The addresses come from the server, so they are set in one place and need no new build.
  const response = await askAwake("/api/login");
  if (!response.ok) throw new Error(`login: ${response.status}`);
  const { supabase_url: url, publishable_key: key }: LoginOptions = await response.json();
  if (!url || !key) return null;
  // PKCE: Google's answer comes back as a one-time code that is useless without a secret kept in
  // this browser, instead of a token in the address bar.
  return createClient(url, key, { auth: { flowType: "pkce" } });
}

/** Proves to our server who is asking. The client renews an old token on its own. */
export async function authHeaders(): Promise<Record<string, string>> {
  const client = await auth();
  const token = (await client?.auth.getSession())?.data.session?.access_token;
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export async function signIn() {
  const { error } = (await (await auth())?.auth.signInWithOAuth({
    provider: "google",
    options: {
      redirectTo: window.location.origin,
      // Without this Google silently takes the last account, also when it was not the invited one.
      queryParams: { prompt: "select_account" },
    },
  })) ?? { error: null };
  if (error) throw error;
}

export async function signOut() {
  // The next person at this computer must not see a link to somebody else's trip.
  window.history.replaceState(null, "", window.location.pathname);
  // Only this browser. The default would log the person out on their phone as well.
  await (await auth())?.auth.signOut({ scope: "local" });
}
