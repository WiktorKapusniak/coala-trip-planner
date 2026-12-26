import { nextSteps } from "@/lib/next-steps";
import type { useChat } from "@/lib/use-chat";

type Props = { chat: ReturnType<typeof useChat>; className?: string };

/** The likely answers to the last question, so that nobody has to write them. */
export function NextSteps({ chat, className = "" }: Props) {
  const steps = nextSteps(chat);
  if (!steps.length) return null;
  return (
    <ul aria-label="Gotowe odpowiedzi" className={`flex shrink-0 flex-wrap gap-2 ${className}`}>
      {steps.map(({ label, text }) => (
        <li key={label}>
          <button
            type="button"
            disabled={chat.busy}
            onClick={() => chat.send(text)}
            className="press min-h-11 lg:min-h-9 rounded-full bg-white px-4 text-left text-small font-medium shadow-[0_0_0_0.5px_rgb(0_0_0/0.22)] hover:bg-ink/4 disabled:text-muted"
          >
            {label}
          </button>
        </li>
      ))}
    </ul>
  );
}
