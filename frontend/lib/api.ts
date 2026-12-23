import { authHeaders } from "./auth";
import type { AiStatus, ChatEvent, ChatView, Kind, Me, TripSummary } from "./types";

export class ApiError extends Error {
  constructor(path: string, readonly status: number) {
    super(`${path}: ${status}`);
  }
}

/** Every question to the server goes through here, so none is sent without the login. */
async function request(path: string, init?: RequestInit): Promise<Response> {
  const headers = { ...init?.headers, ...(await authHeaders()) };
  const response = await fetch(path, { ...init, headers });
  if (!response.ok) throw new ApiError(path, response.status);
  return response;
}

async function json<T>(path: string, init?: RequestInit): Promise<T> {
  return (await request(path, init)).json();
}

export const readMe = () => json<Me>("/api/me");
export const listTrips = () => json<TripSummary[]>("/api/conversations");

export const readAiStatus = () => json<AiStatus>("/api/ai");
export const readChat = (id: string) => json<ChatView>(`/api/conversations/${id}`);
export const startChat = () => json<ChatView>("/api/conversations", { method: "POST" });

/** Sends a message. `choice` is the variant when the message comes from a button on a card. */
export const sendMessage = (id: string, text: string, choice?: Kind) =>
  listen(id, "messages", { text, choice });

/** Asks to finish an answer that broke off. What was found before is not searched again. */
export const retryAnswer = (id: string) => listen(id, "retry");

/** Yields events for as long as the agent is working on the answer. */
async function* listen(id: string, action: string, body?: object): AsyncGenerator<ChatEvent> {
  const response = await request(`/api/conversations/${id}/${action}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: body && JSON.stringify(body),
  });
  if (!response.body) throw new Error(`${action}: no answer`);

  // The answer comes in pieces that may end in the middle of a line, so keep the unfinished rest.
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let rest = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    const lines = (rest + value).split("\n");
    rest = lines.pop() ?? "";
    for (const line of lines) {
      if (line.startsWith("data:")) yield JSON.parse(line.slice(5));
    }
  }
}
