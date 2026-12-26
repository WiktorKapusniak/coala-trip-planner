import type { Step } from "@/lib/types";
import { Icon } from "./icon";

/** What the agent has done for this answer and what it does now. A search takes up to a minute. */
export function Steps({ steps, className = "bg-fill lg:bg-white" }: { steps: Step[]; className?: string }) {
  // Between two steps the model decides what to do next.
  const thinking = steps.every((step) => step.done);
  if (!steps.length)
    return (
      <p role="status" className="flex shrink-0 items-center gap-3 text-soft lg:text-small">
        <Spinner /> Myślę…
      </p>
    );
  return (
    <ol
      aria-label="Postęp"
      className={`flex shrink-0 flex-col gap-3.5 rounded-[1.375rem] p-4.5 lg:text-small ${className}`}
    >
      {steps.map((step, index) => (
        <Line key={index} {...step} />
      ))}
      {thinking && <Line text="Myślę" done={false} />}
    </ol>
  );
}

function Line({ text, done }: Step) {
  return (
    <li className={`flex items-start gap-3 ${done ? "" : "font-semibold"}`}>
      {done ? (
        <span className="grid size-5.5 shrink-0 place-items-center rounded-full bg-ink text-white">
          <Icon name="check" size={13} weight={3.2} />
        </span>
      ) : (
        <Spinner />
      )}
      <span className="text-pretty">
        {text}
        {done && <span className="sr-only">, gotowe</span>}
      </span>
    </li>
  );
}

const Spinner = () => (
  <span
    aria-hidden
    className="size-5.5 shrink-0 animate-turn rounded-full border-3 border-ink/12 border-t-ink motion-reduce:border-t-ink/60"
  />
);
