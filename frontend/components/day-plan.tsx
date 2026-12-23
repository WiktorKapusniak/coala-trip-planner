import { safeUrl, weekday } from "@/lib/format";
import type { Plan, PlanItem } from "@/lib/types";

export function DayPlan({ plan }: { plan: Plan }) {
  return (
    <section aria-label="Plan dni" className="rounded-3xl border border-line bg-white p-5 sm:p-7">
      <h2 className="text-2xl font-semibold tracking-tight">Plan dni</h2>
      <ol className="mt-5 flex flex-col gap-7">
        {plan.days.map((one) => (
          <li key={one.day} className="grid gap-3 md:grid-cols-[13rem_1fr] md:gap-8">
            <div className="md:border-t md:border-line md:pt-3">
              <h3 className="font-semibold">{weekday(one.day)}</h3>
              <p className="text-sm text-pretty text-muted">{one.title}</p>
            </div>
            <ul className="flex flex-col gap-3 border-t border-line pt-3">
              {one.items.map((item, index) => (
                <Item key={index} item={item} />
              ))}
            </ul>
          </li>
        ))}
      </ol>
      <p className="mt-6 text-sm text-muted">
        Miejsca pochodzą z wiedzy AI. Przed wyjściem sprawdź godziny otwarcia i bilety.
      </p>
    </section>
  );
}

function Item({ item }: { item: PlanItem }) {
  const map = safeUrl(item.map_url);
  return (
    <li className="grid grid-cols-[3.25rem_1fr] gap-x-3">
      <span className="font-medium tabular-nums">{item.hour}</span>
      <div>
        <p className="text-pretty">{item.what}</p>
        {item.note && <p className="text-sm text-muted">{item.note}</p>}
        {map && (
          <a href={map} target="_blank" rel="noreferrer" className="text-sm underline">
            {item.place} na mapie
          </a>
        )}
      </div>
    </li>
  );
}
