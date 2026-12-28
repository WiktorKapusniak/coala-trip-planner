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
};

/** A route has a few cities in its title. */
const LONG = 26;

/** The place on a photo. On a phone it reaches the edges and lies under the floating buttons. */
export function TripHeader({ title, text, note, photo, tabs }: Props) {
  const long = title.length > LONG;
  return (
    <header
      // The cards below are what people compare, so on a low window the photo gives them the room.
      className={`relative isolate flex h-[calc(12.5rem+env(safe-area-inset-top))] shrink-0 flex-col justify-end overflow-hidden text-white lg:h-auto lg:min-h-[clamp(9rem,20vh,14rem)] lg:rounded-photo lg:[--reach:2rem] lg:[--rise:3rem] short:min-h-29 ${
        long ? "" : "lg:[--fade:linear-gradient(to_right,black_50%,rgb(0_0_0/0.3)_85%)]"
      }`}
    >
      <div className="absolute inset-0 -z-10">
        <Photo photo={photo} first sizes="(min-width: 64rem) 75vw, 100vw" />
      </div>
      <div className="absolute top-3 right-3 z-10 hidden lg:block">{tabs}</div>
      <div
        className={`flex items-end justify-between gap-4 px-5 pb-4 lg:px-5 lg:pb-4 ${photo ? "shade" : ""}`}
      >
        <div className="min-w-0 short:flex short:flex-wrap short:items-center short:gap-x-4 short:gap-y-1.5">
          <h1
            className={`font-semibold break-words ${long ? "text-head lg:text-price" : "text-title"}`}
          >
            {title}
          </h1>
          <p
            className={`mt-0.5 text-small font-medium lg:mt-1 ${note ? "lg:sr-only" : ""}`}
          >
            {text}
          </p>
          {note && <div className="mt-2.5 max-lg:hidden short:mt-0">{note}</div>}
        </div>
        <PhotoCredit
          photos={[photo]}
          className="glass-dark max-w-[45%] shrink-0 rounded-full px-3 py-1 max-lg:hidden"
        />
      </div>
    </header>
  );
}

/** A step that shows text or a list first, so its title stands on plain white. */
export function PlainHeader({ title, text, note, tabs }: Omit<Props, "photo">) {
  return (
    <header className="px-5 pt-[calc(7.25rem+env(safe-area-inset-top))] lg:px-2 lg:pt-1.5">
      <div className="flex items-start justify-between gap-6">
        <h1 className="text-head font-semibold text-balance lg:text-title">{title}</h1>
        <div className="shrink-0 max-lg:hidden">{tabs}</div>
      </div>
      <div className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-2 lg:mt-2">
        {note && <div className="max-lg:hidden">{note}</div>}
        <p className="text-small text-soft">{text}</p>
      </div>
    </header>
  );
}
