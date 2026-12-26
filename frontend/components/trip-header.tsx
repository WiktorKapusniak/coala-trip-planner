import type { Photo as PhotoData } from "@/lib/types";
import { Photo, PhotoCredit } from "./photo";

type Props = {
  title: string;
  text: string;
  /** The buttons of the note. Only wide screens have the room, a phone keeps them in its menu. */
  note?: React.ReactNode;
  /** undefined while it is not known yet, null when there is none. */
  photo: PhotoData | null | undefined;
  tabs: React.ReactNode;
  low?: boolean;
};

/** A route has a few cities in its title. */
const LONG = 26;

/** The place on a photo. On a phone it reaches the edges and lies under the floating buttons. */
export function TripHeader({ title, text, note, photo, tabs, low = false }: Props) {
  return (
    <header
      className={`relative isolate flex h-[calc(12.5rem+env(safe-area-inset-top))] shrink-0 flex-col justify-end overflow-hidden text-white lg:h-auto lg:rounded-photo ${
        low ? "lg:min-h-49" : "lg:min-h-64"
      }`}
    >
      <div className="absolute inset-0 -z-10">
        <Photo photo={photo} first sizes="(min-width: 64rem) 75vw, 100vw" />
      </div>
      <div className="absolute top-3 right-3 hidden lg:block">{tabs}</div>
      <div
        className={`flex items-end justify-between gap-4 px-5 pb-4 lg:px-6.5 lg:pb-5 ${photo ? "shade" : ""}`}
      >
        <div className="min-w-0">
          <h1
            className={`font-semibold break-words ${title.length > LONG ? "text-head lg:text-price" : "text-title"}`}
          >
            {title}
          </h1>
          <p
            className={`mt-0.5 text-small font-medium lg:mt-1.5 lg:text-body ${note ? "lg:sr-only" : ""}`}
          >
            {text}
          </p>
          {note && <div className="mt-3 max-lg:hidden">{note}</div>}
        </div>
        <PhotoCredit
          photos={[photo]}
          className="max-w-[45%] shrink-0 text-right text-white/90 max-lg:hidden"
        />
      </div>
    </header>
  );
}

/** A step that shows text or a list first, so its title stands on plain white. */
export function PlainHeader({ title, text, note, tabs }: Omit<Props, "photo" | "low">) {
  return (
    <header className="px-5 pt-[calc(7.25rem+env(safe-area-inset-top))] lg:px-3 lg:pt-3">
      <div className="hidden justify-end lg:flex">{tabs}</div>
      <h1 className="text-head font-semibold text-balance lg:mt-6 lg:text-title">{title}</h1>
      <p className="mt-1 text-small text-soft lg:mt-1.5 lg:text-body lg:font-medium lg:text-ink">
        {text}
      </p>
      {note && <div className="mt-3 max-lg:hidden">{note}</div>}
    </header>
  );
}
