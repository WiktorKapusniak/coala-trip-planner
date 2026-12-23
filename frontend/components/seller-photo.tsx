"use client";

import { useState } from "react";
import { safeUrl } from "@/lib/format";

type Props = {
  url: string | null;
  className: string;
  /** Shown when the seller sent no photo or the photo does not load. */
  children: React.ReactNode;
};

export function SellerPhoto({ url, className, children }: Props) {
  const [failed, setFailed] = useState<string>();
  const source = safeUrl(url);
  if (!source || source === failed) return children;
  return (
    // A plain img: the photos live on the seller's site and next/image would copy them here.
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={source}
      alt=""
      loading="lazy"
      referrerPolicy="no-referrer"
      onError={() => setFailed(source)}
      className={`object-cover ${className}`}
    />
  );
}
