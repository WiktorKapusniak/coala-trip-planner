import { cityOf, duration, money, plural, time } from "./format";
import type { RideMode, RideOffer, StayOffer, Variant } from "./types";

export const MODES: Record<RideMode, string> = {
  plane: "Lot",
  train: "Pociąg",
  bus: "Autobus",
  ferry: "Prom",
  // Their own car, a hired one or a camper.
  car: "Jazda",
};

/** The stays of a route in order, or nothing for a trip to one place. */
export const staysOf = ({ stay, more }: Variant): StayOffer[] =>
  more.length ? [stay, ...more] : [];

/** "Pociąg Oslo – Bergen" */
export const nameOf = (ride: RideOffer) =>
  `${MODES[ride.mode]} ${cityOf(ride.start)} – ${cityOf(ride.end)}`;

/** "08:25 – 15:10", "16:30 – 10:00 (+1 dzień)" or, without a timetable, "ok. 6 h 35 min" */
export function hoursOf({ departure, arrival, minutes }: RideOffer): string {
  if (!departure || !arrival) return `ok. ${duration(minutes)}`;
  const nextDay = arrival.slice(0, 10) > departure.slice(0, 10);
  return `${time(departure)} – ${time(arrival)}${nextDay ? " (+1\u00a0dzień)" : ""}`;
}

/** In their own car the cost of the whole way stands in one place, so here is only its length. */
export const priceOf = (ride: RideOffer) =>
  ride.in_road
    ? `${ride.road_km} km`
    : ride.price_known
      ? money(ride.total_price, ride.currency)
      : noPrice(ride.mode);

/** Nobody sells a ride in a rented car. */
export const noPrice = (mode: RideMode) =>
  mode === "car" ? "koszt auta osobno" : "cena u przewoźnika";

/** The rides that the sum leaves out, or null when it holds everything. */
export function withoutPrice({ rides }: Variant): string | null {
  const names = rides.filter((ride) => !ride.price_known).map(nameOf);
  return names.length ? `Bez ceny przejazdu: ${names.join(", ")}` : null;
}

/** "3 noclegi, średnia ocena 8,4" */
export function describeStays(stays: StayOffer[]): string {
  const count = plural(stays.length, "nocleg", "noclegi", "noclegów");
  const average = averageRating(stays);
  return average ? `${count}, średnia ocena ${average.toLocaleString("pl-PL")}` : count;
}

function averageRating(stays: StayOffer[]): number | null {
  const ratings = stays.flatMap(({ rating }) => rating ?? []);
  if (ratings.length < stays.length) return null;
  return Math.round((ratings.reduce((a, b) => a + b, 0) / ratings.length) * 10) / 10;
}
