import { day, money, plural, safeUrl, time } from "@/lib/format";
import type { HireOffer } from "@/lib/types";
import { Icon } from "./icon";

const gearbox = (automatic: boolean) => (automatic ? "automat" : "skrzynia manualna");
const seatsOf = (seats: number) => plural(seats, "miejsce", "miejsca", "miejsc");

/** The hired car in two lines, for a card. */
export function HireLine({ hire }: { hire: HireOffer }) {
  return (
    <div className="flex items-center gap-3 not-first:mt-3">
      <span className="grid size-12 shrink-0 place-items-center">
        <Icon name="car" size={26} weight={1.8} />
      </span>
      <div className="min-w-0">
        <h3 className="font-semibold text-pretty">{hire.name} lub podobne</h3>
        <p className="text-small text-pretty text-soft tabular-nums">
          Auto na {plural(hire.days, "dzień", "dni", "dni")}, {gearbox(hire.automatic)},{" "}
          {money(hire.total_price, hire.currency)}
        </p>
      </div>
    </div>
  );
}

/** What to know before taking the car, and other cars for the same days. */
export function HireDetails({ hire }: { hire: HireOffer }) {
  const about = [
    hire.electric && "elektryczne",
    gearbox(hire.automatic),
    seatsOf(hire.seats),
    hire.unlimited_km ? "bez limitu kilometrów" : "limit kilometrów sprawdź u sprzedawcy",
    hire.free_cancellation && "bezpłatne odwołanie, zwrot jako środki w DiscoverCars",
  ];
  return (
    <section
      aria-label="Wynajęte auto"
      className="mt-4 rounded-[1.375rem] bg-fill p-4 text-small"
    >
      <h3 className="flex items-center gap-2.5 text-body font-semibold">
        <Icon name="car" size={24} weight={1.8} /> {hire.name} lub podobne
      </h3>
      <p className="mt-1 text-pretty text-soft">{about.filter(Boolean).join(", ")}</p>
      <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 border-t border-line pt-3">
        <Row name="Firma">
          {hire.seller}
          {hire.rating &&
            `, ocena ${hire.rating.toLocaleString("pl-PL")}` +
              (hire.reviews ? ` (${plural(hire.reviews, "opinia", "opinie", "opinii")})` : "")}
        </Row>
        <Row name="Odbiór">
          {day(hire.start)}, {time(hire.start)}, {hire.pickup_place}
          {hire.desk_hours && `, czynne ${hire.desk_hours}`}
        </Row>
        <Row name="Zwrot">
          {day(hire.end)}, {time(hire.end)}, {hire.dropoff_place}
        </Row>
        {hire.deposit && <Row name="Kaucja">{money(hire.deposit)} na karcie kredytowej</Row>}
        {hire.excess && <Row name="Udział własny">do {money(hire.excess)} przy szkodzie</Row>}
      </dl>
      {hire.others.length > 0 && (
        <div className="mt-3 border-t border-line pt-3">
          <h4 className="text-note text-muted">Inne auta na te same dni</h4>
          <ul>
            {hire.others.map((car) => (
              <li key={car.url}>
                <a
                  href={safeUrl(car.url)}
                  target="_blank"
                  rel="noreferrer"
                  className="flex min-h-11 items-center justify-between gap-4"
                >
                  <span className="min-w-0 text-pretty">
                    <span className="underline decoration-ink/30 underline-offset-4">
                      {car.name}
                    </span>
                    <span className="text-soft">
                      , {gearbox(car.automatic)}, {seatsOf(car.seats)}
                    </span>
                  </span>
                  <span className="font-semibold tabular-nums">
                    {money(car.total_price, hire.currency)}
                  </span>
                </a>
              </li>
            ))}
          </ul>
        </div>
      )}
      <p className="mt-2 text-note text-pretty text-muted">
        Cena z{" "}
        <a
          href="https://carrentalbrain.com/"
          target="_blank"
          rel="noreferrer"
          className="underline underline-offset-2"
        >
          Car Rental Brain
        </a>{" "}
        dla kierowcy w wieku 30 lat, rezerwacja w DiscoverCars. Odnośnik jest partnerski, cena się od
        tego nie zmienia. Ubezpieczenie sprawdź przed rezerwacją.
      </p>
    </section>
  );
}

function Row({ name, children }: { name: string; children: React.ReactNode }) {
  return (
    <>
      <dt className="text-soft">{name}</dt>
      <dd className="text-pretty tabular-nums">{children}</dd>
    </>
  );
}
