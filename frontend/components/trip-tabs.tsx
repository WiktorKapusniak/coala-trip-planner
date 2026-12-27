import { nameOfStage } from "@/lib/cards";
import type { Stage, Transport } from "@/lib/types";

type Props = {
  stages: { stage: Stage; ready: boolean }[];
  current: Stage;
  transport?: Transport;
  onPick: (stage: Stage) => void;
  /** On a photo the bar is of glass. */
  glass: boolean;
};

export function TripTabs({ stages, current, transport, onPick, glass }: Props) {
  return (
    <nav
      aria-label="Podróż"
      className={`flex gap-0.5 rounded-full p-1 text-ink ${glass ? "glass" : "bg-fill"}`}
    >
      {stages.map(({ stage, ready }) => (
        <button
          key={stage}
          type="button"
          disabled={!ready}
          onClick={() => onPick(stage)}
          aria-current={stage === current ? "page" : undefined}
          className="press min-h-9 rounded-full px-4 text-small font-medium whitespace-nowrap enabled:hover:bg-white/60 disabled:text-ink/45 aria-[current=page]:bg-white aria-[current=page]:font-semibold aria-[current=page]:shadow-[0_1px_4px_rgb(0_0_0/0.16)]"
        >
          {nameOfStage(stage, transport)}
        </button>
      ))}
    </nav>
  );
}
