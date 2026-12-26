import Image from "next/image";

/** The koala and the name. Screen readers read only the name. */
export function Logo({ size = 38 }: { size?: number }) {
  return (
    <span className="flex min-h-11 shrink-0 items-center gap-2 text-[1.1875rem] font-bold tracking-[-0.03em]">
      <Koala size={size} />
      Coala
    </span>
  );
}

export function Koala({ size }: { size: number }) {
  return (
    <Image src="/koala.svg" alt="" width={size} height={size} loading="eager" className="shrink-0" />
  );
}
