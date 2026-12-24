import { useEffect, useState } from "react";
import { readPhoto } from "./api";
import type { Photo } from "./types";

// The same place is on many cards, so every question goes to the server once.
const asked = new Map<string, Promise<Photo | null>>();

function ask(place: string, near?: string): Promise<Photo | null> {
  const key = `${place}|${near ?? ""}`;
  let photo = asked.get(key);
  if (!photo) {
    // A photo is only decoration, so a failure looks like a place without one.
    photo = readPhoto(place, near).catch(() => {
      asked.delete(key);
      return null;
    });
    asked.set(key, photo);
  }
  return photo;
}

/**
 * The photo of a city such as "Katania, Włochy", or of a sight in English `near` that city.
 * undefined while it is not known yet, null when there is none.
 */
export function usePhoto(place: string | null, near?: string): Photo | null | undefined {
  const [found, setFound] = useState<{ place: string; photo: Photo | null }>();
  useEffect(() => {
    if (!place) return;
    let current = true;
    ask(place, near).then((photo) => current && setFound({ place, photo }));
    return () => {
      current = false;
    };
  }, [place, near]);
  if (!place) return null;
  return found?.place === place ? found.photo : undefined;
}
