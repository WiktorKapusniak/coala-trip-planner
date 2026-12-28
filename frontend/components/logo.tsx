import Image from "next/image";

/** The koala and the name, or the title of the screen. Screen readers read only the text. */
export function Logo({ size = 38, name = "Coala" }: { size?: number; name?: string }) {
  return (
    <span className="flex min-h-11 shrink-0 items-center gap-2 text-[1.1875rem] font-bold tracking-[-0.03em]">
      <Koala size={size} />
      {name}
    </span>
  );
}

export function Koala({ size }: { size: number }) {
  return (
    <Image src="/koala.svg" alt="" width={size} height={size} loading="eager" className="shrink-0" />
  );
}
