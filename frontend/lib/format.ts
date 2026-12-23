export function money(amount: string | number, currency = "PLN"): string {
  return new Intl.NumberFormat("pl-PL", {
    style: "currency",
    currency,
    maximumFractionDigits: 0,
  }).format(Number(amount));
}

/** "2027-05-08" -> "8 maja". The hour keeps the day right in every time zone. */
export function day(date: string): string {
  return new Date(`${date.slice(0, 10)}T12:00:00`).toLocaleDateString("pl-PL", {
    day: "numeric",
    month: "long",
  });
}

/** "2027-05-02" -> "Niedziela, 2 maja" */
export function weekday(date: string): string {
  const text = new Date(`${date}T12:00:00`).toLocaleDateString("pl-PL", {
    weekday: "long",
    day: "numeric",
    month: "long",
  });
  return text[0].toUpperCase() + text.slice(1);
}

/** 95 -> "1 h 35 min" */
export function duration(minutes: number): string {
  const rest = minutes % 60;
  return [minutes >= 60 && `${Math.floor(minutes / 60)} h`, rest && `${rest} min`]
    .filter(Boolean)
    .join(" ");
}

/** Airport times have no time zone, so they are cut from the text and never converted. */
export const time = (moment: string) => moment.slice(11, 16);

export function checkedAt(moment: string): string {
  return new Date(moment).toLocaleString("pl-PL", {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** Polish has three plural forms: 1 noc, 2 noce, 5 nocy. */
export function plural(count: number, one: string, few: string, many: string): string {
  const form = new Intl.PluralRules("pl-PL").select(count);
  return `${count} ${form === "one" ? one : form === "few" ? few : many}`;
}

export function nights(from: string, to: string): string {
  const days = Math.round((Date.parse(to) - Date.parse(from)) / 86_400_000);
  return plural(days, "noc", "noce", "nocy");
}

/** Links come from other companies: open only ordinary web addresses. */
export function safeUrl(url: string | null): string | undefined {
  return url && /^https?:\/\//i.test(url) ? url : undefined;
}
