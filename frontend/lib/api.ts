import { authHeaders } from "./auth";
import { SERVER } from "./server";
import type {
  AiStatus,
  ChatEvent,
  ChatView,
  Me,
  NoteEdit,
  Photo,
  Pressed,
  Profile,
  TripSummary,
  Usual,
} from "./types";

export class ApiError extends Error {
  /** `reason` is a sentence for the user, when the server gave one. */
  constructor(
    path: string,
    readonly status: number,
    readonly reason: string | null = null,
  ) {
    super(`${path}: ${status}`);
  }
}

/** Every question to the server goes through here, so none is sent without the login. */
async function request(path: string, init?: RequestInit): Promise<Response> {
  const headers = { ...init?.headers, ...(await authHeaders()) };
  const response = await fetch(SERVER + path, { ...init, headers });
  if (!response.ok) throw new ApiError(path, response.status, await reasonOf(response));
  return response;
}

async function reasonOf(response: Response): Promise<string | null> {
  const body = await response.json().catch(() => null);
  return typeof body?.detail === "string" ? body.detail : null;
}

async function json<T>(path: string, init?: RequestInit): Promise<T> {
  return (await request(path, init)).json();
}

export const readMe = () => json<Me>("/api/me");
export const listTrips = () => json<TripSummary[]>("/api/conversations");

/** Null when nobody has a good photo of the place. */
export const readPhoto = (place: string, near?: string) =>
  json<Photo | null>(`/api/photos?${new URLSearchParams(near ? { place, near } : { place })}`);

export const readAiStatus = () => json<AiStatus>("/api/ai");
export const readChat = (id: string) => json<ChatView>(`/api/conversations/${id}`);
export const startChat = () => json<ChatView>("/api/conversations", { method: "POST" });

const sent = (method: string, body: object): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const changeNote = (id: string, edit: NoteEdit) =>
  json<ChatView>(`/api/conversations/${id}/note`, sent("PATCH", edit));

export const readProfile = () => json<Profile>("/api/profile");

/** Without `usual` the app learns it from the last trip again. */
export const saveProfile = (usual: Usual | null, rejected: Profile["rejected"]) =>
  json<Profile>("/api/profile", sent("PUT", { usual, rejected }));

export const sendMessage = (id: string, text: string, pressed?: Pressed) =>
  listen(id, "messages", { text, ...pressed });

/** Asks to finish an answer that broke off. What was found before is not searched again. */
export const retryAnswer = (id: string) => listen(id, "retry");

/** Saves the chosen trip as a file. A plain link would not do: it cannot carry the login. */
export async function downloadPdf(id: string) {
  const response = await request(`/api/conversations/${id}/pdf`);
  const name = /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition") ?? "")?.[1];
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = name ?? "coala.pdf";
  link.click();
  // Safari reads the file after the click, so it must not disappear at once.
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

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
