import type { AiStatus, ChatEvent, ChatView } from "./types";

async function json<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  if (!response.ok) throw new Error(`${path}: ${response.status}`);
  return response.json();
}

export const readAiStatus = () => json<AiStatus>("/api/ai");
export const readChat = (id: string) => json<ChatView>(`/api/conversations/${id}`);
export const startChat = () => json<ChatView>("/api/conversations", { method: "POST" });

/** Sends a message and yields events for as long as the agent is working on the answer. */
export async function* sendMessage(id: string, text: string): AsyncGenerator<ChatEvent> {
  const response = await fetch(`/api/conversations/${id}/messages`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text }),
  });
  if (!response.ok || !response.body) throw new Error(`message: ${response.status}`);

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
