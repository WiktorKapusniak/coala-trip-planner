const PATHS = {
  send: "M12 19V5M6 11l6-6 6 6",
  plus: "M12 5v14M5 12h14",
  close: "M7 7l10 10M17 7L7 17",
  check: "M5 12.5l4.5 4.5L19 7.5",
  warning: "M12 8.5v5M12 16.8v.1M12 3.5l9.5 16.5h-19z",
  list: "M4 7h16M4 12h16M4 17h10",
  right: "M9 6l6 6-6 6",
  down: "M6 9l6 6 6-6",
  pin: "M12 21s7-6.2 7-11.5a7 7 0 0 0-14 0C5 14.8 12 21 12 21zM12 12a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5z",
  download: "M12 4v11M7 11l5 5 5-5M5 20h14",
  moon: "M20 14.5A8.5 8.5 0 0 1 9.5 4 8.5 8.5 0 1 0 20 14.5z",
  out: "M7 17L17 7M9 7h8v8",
  minus: "M5 12h14",
  person: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4.5 20.5a7.5 7.5 0 0 1 15 0",
  plane: "M20.8 3.2c-1.1-.7-2.7-.3-3.8.8l-3.6 3.6L5 5.6 3.4 7.2l6.8 3.6-3.4 3.4-2.7-.4L3 14.9l3.6 2.5L9.1 21l1.1-1.1-.4-2.7 3.4-3.4 3.6 6.8 1.6-1.6-2-8.4L20 7c1.1-1.1 1.5-2.7.8-3.8z",
  train: "M7 4h10a2 2 0 0 1 2 2v9a2.5 2.5 0 0 1-2.5 2.5h-9A2.5 2.5 0 0 1 5 15V6a2 2 0 0 1 2-2zM5 11h14M8.5 14.3v.1M15.5 14.3v.1M8.5 17.5L6.5 21M15.5 17.5l2 3.5",
  bus: "M5 5.5h14A1.5 1.5 0 0 1 20.5 7v10h-17V7A1.5 1.5 0 0 1 5 5.5zM3.5 12h17M7.5 17v2.5M16.5 17v2.5M7 14.5v.1M17 14.5v.1",
  ferry: "M6 18.5L4 13l8-3 8 3-2 5.5M7 11.8V7h10v4.8M12 7V3.5M3 20.5c1.5 0 1.5-1 3-1s1.5 1 3 1 1.5-1 3-1 1.5 1 3 1 1.5-1 3-1 1.5 1 3 1",
  car: "M4 12l1.8-5a1.5 1.5 0 0 1 1.4-1h9.6a1.5 1.5 0 0 1 1.4 1L20 12v5.5H4zM4 12h16M7 17.5v2M17 17.5v2M7.5 14.7v.1M16.5 14.7v.1",
  tent: "M12 5L3.5 19.5h17zM12 5l-1.2-2M12 5l1.2-2M12 12.5l-4 7M12 12.5l4 7",
  undo: "M9 7L4.5 11.5 9 16M5 11.5h9a5 5 0 0 1 0 10h-2",
};

export type IconName = keyof typeof PATHS;

type Props = { name: IconName; size?: number; weight?: number; className?: string };

/** Always next to text or in a button with a label, so screen readers skip it. */
export function Icon({ name, size = 20, weight = 2, className = "" }: Props) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={weight}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
      className={`shrink-0 ${className}`}
    >
      <path d={PATHS[name]} />
    </svg>
  );
}
