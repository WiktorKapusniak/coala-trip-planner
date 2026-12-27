import type { Car, Fuel, HiredCar, RoadOffer, Transport } from "./types";

export const FUELS: Record<Fuel, string> = { petrol: "Benzyna", diesel: "Diesel", lpg: "LPG" };

/** What the server takes for each fuel when nobody says what the car burns. */
export const USUAL_LITRES: Record<Fuel, number> = { petrol: 6.5, diesel: 5.5, lpg: 9 };

export const TRANSPORTS: Record<Transport, string> = {
  plane: "Samolot",
  car: "Własne auto",
  own: "Inaczej",
};

export const HIRED: Record<HiredCar, string> = {
  no: "Bez auta",
  any: "Dowolne",
  automatic: "Automat",
};

/** Their own car, not one hired on the spot. */
export const isFromHome = (road: RoadOffer) => road.from_home !== false;

/** "6,5 l/100 km" */
export const litres = (consumption: number) => `${consumption.toLocaleString("pl-PL")} l/100 km`;

/** "Diesel, 5,5 l/100 km" */
export function describeCar(car: Car | null): string {
  const { fuel, consumption } = car ?? { fuel: "petrol" as const, consumption: null };
  return `${FUELS[fuel]}, ${litres(consumption ?? USUAL_LITRES[fuel])}`;
}
