import { facts } from "@/lib/brief";
import type { Brief } from "@/lib/types";

type Props = { brief: Brief; className?: string };

/** What is known about the trip. The empty places show what is still to be settled. */
export function TripNote({ brief, className = "" }: Props) {
  return (
    <ul aria-label="Notatka podróży" className={`flex flex-wrap gap-2 text-ink ${className}`}>
      {facts(brief).map(({ name, value }) => (
        <li
          key={name}
          className={`flex min-h-11 items-center rounded-full px-4 text-small font-medium ${
            value ? "bg-white shadow-[0_0_0_0.5px_rgb(0_0_0/0.14)]" : "border border-dashed border-ink/45 bg-white/75"
          }`}
        >
          {value ?? name}
          {!value && <span className="sr-only">, jeszcze nie wiadomo</span>}
        </li>
      ))}
    </ul>
  );
}
