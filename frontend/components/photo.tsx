"use client";

import { useState } from "react";
import type { Photo as PhotoData } from "@/lib/types";

type Props = {
  photo: PhotoData | null | undefined;
  /** How wide it is on the page, for the browser to pick a file. */
  sizes: string;
  className?: string;
  /** The first photo on a screen should not wait for the others. */
  first?: boolean;
  /** Called when the photo is on the screen, so that its author can be named next to it. */
  onShow?: (photo: PhotoData) => void;
};

/** Fills its parent. Only decoration: the name of the place always stands next to it. */
export function Photo({ photo, sizes, className = "", first = false, onShow }: Props) {
  const [failed, setFailed] = useState<string>();
  const largest = photo?.sizes.at(-1);
  return (
    <div aria-hidden className="absolute inset-0 overflow-hidden bg-photo">
      {photo && largest && largest.url !== failed && (
        // A plain img: both sources want their photos loaded straight from them.
        // eslint-disable-next-line @next/next/no-img-element
        <img
          key={largest.url}
          src={largest.url}
          srcSet={photo.sizes.map((size) => `${size.url} ${size.width}w`).join(", ")}
          sizes={sizes}
          alt=""
          loading={first ? "eager" : "lazy"}
          fetchPriority={first ? "high" : undefined}
          decoding="async"
          referrerPolicy="no-referrer"
          onLoad={() => onShow?.(photo)}
          onError={() => setFailed(largest.url)}
          style={{ objectPosition: `50% ${photo.focus}%` }}
          className={`size-full animate-appear object-cover ${className}`}
        />
      )}
    </div>
  );
}

/** The authors, as both sources ask. One line for one photo or for a whole list of them. */
export function PhotoCredit({ photos, className = "" }: {
  photos: (PhotoData | null | undefined)[];
  className?: string;
}) {
  // Two cards about one place have the same photo.
  const known = [...new Map(photos.flatMap((photo) => (photo ? [[photo.page, photo]] : []))).values()];
  if (!known.length) return null;
  return (
    <p className={`text-note ${className}`}>
      {known.length > 1 ? "Zdjęcia: " : "Fot. "}
      {known.map((photo, index) => (
        <span key={photo.page}>
          {index > 0 && ", "}
          <a
            href={photo.page}
            target="_blank"
            rel="noreferrer"
            className="underline decoration-current/40 underline-offset-2 hover:decoration-current"
          >
            {photo.author}
          </a>
          {` (${photo.licence ?? photo.source})`}
        </span>
      ))}
    </p>
  );
}
