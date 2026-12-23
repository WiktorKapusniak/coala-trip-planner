import Image from "next/image";

/** The logo. The name of the app stands next to it, so screen readers skip the picture. */
export function Koala({ className = "w-11" }: { className?: string }) {
  return (
    <Image
      src="/koala.svg"
      alt=""
      width={532}
      height={500}
      loading="eager"
      className={`h-auto shrink-0 ${className}`}
    />
  );
}
