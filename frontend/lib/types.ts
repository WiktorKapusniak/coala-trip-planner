// The same shapes as in backend/app/agent/chat.py and backend/app/search/schemas.py.

export type Segment = {
  carrier: string;
  flight_number: string;
  from_airport: string;
  to_airport: string;
  departure: string;
  arrival: string;
};

type Offer = {
  id: string;
  seller: string;
  total_price: string;
  currency: string;
  url: string;
  checked_at: string;
};

export type FlightOffer = Offer & {
  outbound: Segment[];
  inbound: Segment[];
};

export type StayOffer = Offer & {
  name: string;
  check_in: string;
  check_out: string;
  stars: number | null;
  rating: number | null;
  reviews: number | null;
  location_hint: string | null;
  image_url: string | null;
};

export type Variant = {
  kind: "cheapest" | "sensible" | "comfortable";
  why: string;
  flight: FlightOffer | null;
  stay: StayOffer;
  total_price: string;
  currency: string;
  over_budget: string | null;
};

export type Proposal = {
  id: string;
  variants: Variant[];
  airbnb_url: string | null;
  warnings: string[];
  created_at: string;
};

export type Entry = {
  role: "user" | "assistant" | "proposal";
  text: string;
  proposal: Proposal | null;
};

export type Brief = {
  transport: "plane" | "own";
  origins: string[];
  destination: string | null;
  departure_date: string | null;
  return_date: string | null;
  flex_days: number;
  adults: number | null;
  children_ages: number[];
  budget: number | null;
  budget_per_person: boolean;
};

export type ChatView = {
  id: string;
  brief: Brief;
  missing: string[];
  entries: Entry[];
};

export type ChatEvent = {
  type: "view" | "delta" | "status" | "error";
  text: string;
  view: ChatView | null;
};

export type AiStatus = {
  model: string;
  stand_in: boolean;
  spent_usd: string;
  limit_usd: number;
};
