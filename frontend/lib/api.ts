import type { AiStatus, ChatEvent, ChatView, Pressed } from "./types";

async function json<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  if (!response.ok) throw new Error(`${path}: ${response.status}`);
  return response.json();
}

export const readAiStatus = () => json<AiStatus>("/api/ai");
export const readChat = (id: string) => json<ChatView>(`/api/conversations/${id}`);
export const startChat = () => json<ChatView>("/api/conversations", { method: "POST" });

export const sendMessage = (id: string, text: string, pressed?: Pressed) =>
  listen(id, "messages", { text, ...pressed });

/** Asks to finish an answer that broke off. What was found before is not searched again. */
export const retryAnswer = (id: string) => listen(id, "retry");

/** Yields events for as long as the agent is working on the answer. */
async function* listen(id: string, action: string, body?: object): AsyncGenerator<ChatEvent> {
  const response = await fetch(`/api/conversations/${id}/${action}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: body && JSON.stringify(body),
  });
  if (!response.ok || !response.body) throw new Error(`${action}: ${response.status}`);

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
