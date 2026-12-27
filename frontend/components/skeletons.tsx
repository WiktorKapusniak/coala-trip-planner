import type { Stage } from "@/lib/types";

/** Holds the place of the cards the agent is making, in about their size. */
export function CardsSkeleton({ stage }: { stage: Stage }) {
  return (
    <div aria-hidden className="animate-wait">
      {stage === "ideas" && (
        <div className="grid gap-3 @4xl:auto-rows-[max(13rem,33vh)] @4xl:grid-cols-[2fr_1fr_1fr]">
          {[1, 2, 3, 4, 5].map((card) => (
            <div
              key={card}
              className="min-h-57 rounded-[2rem] bg-[#ececf0] first:min-h-93 lg:min-h-0! @4xl:rounded-card @4xl:first:row-span-2"
            />
          ))}
        </div>
      )}
      {(stage === "proposal" || stage === "routes" || stage === "savings" || stage === "tours") && (
        <div className="grid gap-2.5 @4xl:grid-cols-3 @4xl:gap-3">
          {[1, 2, 3].map((card) => (
            <VariantSkeleton key={card} />
          ))}
        </div>
      )}
      {stage === "plan" && (
        <div className="flex flex-col gap-4 @3xl:flex-row @3xl:gap-5">
          <div className="hidden w-[clamp(15rem,30%,20rem)] shrink-0 flex-col gap-3 @3xl:flex">
            {[1, 2, 3, 4, 5, 6].map((day) => (
              <div key={day} className="h-13 rounded-row bg-fill" />
            ))}
          </div>
          <div className="flex flex-1 flex-col gap-5">
            <div className="h-59 rounded-card lg:h-[clamp(9rem,19vh,15rem)] bg-[#ececf0]" />
            <Bar className="h-4 w-4/5" />
            <Bar className="h-4 w-3/5" />
            <Bar className="h-4 w-2/3" />
          </div>
        </div>
      )}
    </div>
  );
}

function VariantSkeleton() {
  return (
    <div className="flex flex-col rounded-card bg-fill p-5 @4xl:min-h-116">
      <div className="flex justify-between @4xl:flex-col @4xl:gap-3.5">
        <Bar className="h-5.5 w-2/5" />
        <Bar className="h-5.5 w-1/4 @4xl:h-9 @4xl:w-3/5" />
      </div>
      <Bar className="mt-4 h-3.5 w-11/12" />
      <Bar className="mt-2.5 h-3.5 w-3/5" />
      <div className="hidden flex-1 flex-col @4xl:flex">
        <span className="my-6 h-px bg-line" />
        <Bar className="h-4 w-full" />
        <Bar className="mt-2.5 h-3 w-3/5" />
        <Bar className="mt-6 h-4 w-full" />
        <Bar className="mt-2.5 h-3 w-3/5" />
        <span className="my-6 h-px bg-line" />
        <div className="flex items-center gap-3">
          <Bar className="size-12 rounded-tile!" />
          <Bar className="h-4 flex-1" />
        </div>
        <Bar className="mt-auto h-12 w-full rounded-full!" />
      </div>
    </div>
  );
}

const Bar = ({ className }: { className: string }) => (
  <span className={`block rounded-lg bg-[#e6e6ea] ${className}`} />
);
