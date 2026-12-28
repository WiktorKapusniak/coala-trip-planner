import type { StartPhoto as StartPhotoData } from "@/lib/start-photos";

/** In the corner of a photo that fills the screen. A phone has no room for it. */
export function StartPhotoCredit({ photo, className = "" }: {
  photo: StartPhotoData;
  className?: string;
}) {
  return (
    <p
      className={`glass-dark absolute right-5 rounded-full px-3.5 py-1.5 text-note font-medium max-sm:hidden ${className}`}
    >
      {photo.place}. Fot. {photo.author}
    </p>
  );
}

/** Fills its parent. A phone gets its own cut, with more sky above the view. */
export function StartPhoto({ photo, low = false }: {
  photo: StartPhotoData;
  /** Shows the view instead of the sky, for a place without a title on it. */
  low?: boolean;
}) {
  const { file, sky } = photo;
  return (
    <div
      aria-hidden
      className="absolute inset-0 overflow-hidden"
      style={{ background: `linear-gradient(${sky[0]}, ${sky[1]} 45%)` }}
    >
      <picture>
        <source
          media="(max-aspect-ratio: 3/4)"
          srcSet={`/start/${file}-tel-1290.avif`}
        />
        {/* The files are ready in their sizes, so there is nothing for next/image to do. */}
        <img
          src={`/start/${file}-1600.avif`}
          srcSet={`/start/${file}-1600.avif 1600w, /start/${file}-2880.avif 2880w`}
          sizes="100vw"
          alt=""
          fetchPriority="high"
          className={`size-full animate-appear object-cover ${low ? "object-[50%_70%]" : "object-top"}`}
        />
      </picture>
    </div>
  );
}
