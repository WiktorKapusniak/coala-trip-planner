/** Address of FastAPI. Empty on your own computer, where this site passes /api on to it. */
export const SERVER = process.env.NEXT_PUBLIC_API_URL ?? "";

const GIVE_UP_AFTER_MS = 3 * 60_000;
const PAUSE_MS = 3000;
/** What the hosting answers while our server is still starting. */
const NOT_READY = [502, 503, 504];

/** Asks until the server is awake. The free one sleeps after 15 minutes without a question. */
export async function askAwake(path: string): Promise<Response> {
  const end = Date.now() + GIVE_UP_AFTER_MS;
  for (;;) {
    try {
      const response = await fetch(SERVER + path);
      if (!NOT_READY.includes(response.status) || Date.now() > end) return response;
    } catch (error) {
      if (Date.now() > end) throw error;
    }
    await new Promise((resolve) => setTimeout(resolve, PAUSE_MS));
  }
}

/** Wakes the server when the person comes back to the tab, before they write anything. */
export function wakeOnReturn() {
  if (!SERVER) return;
  const wake = () => {
    if (document.visibilityState === "visible") fetch(`${SERVER}/health`).catch(() => {});
  };
  document.addEventListener("visibilitychange", wake);
  return () => document.removeEventListener("visibilitychange", wake);
}
