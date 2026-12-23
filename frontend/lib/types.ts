// The same shapes as in backend/app/agent/chat.py and backend/app/search/schemas.py.

export type Segment = {
  carrier: string;
  flight_number: string;
  from_airport: string;
  to_airport: string;
  departure: string;
  arrival: string;
};

/** Waiting between two flights. */
export type Wait = {
  airport: string;
  next_airport: string;
  minutes: number;
  overnight: boolean;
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
  outbound_waits: Wait[];
  inbound_waits: Wait[];
  /** Filled when each way is bought separately. */
  tickets: { route: string; total_price: string; url: string }[];
};

export type StayType = "hotel" | "aparthotel" | "apartment" | "guesthouse" | "hostel" | "resort";

export type StayOffer = Offer & {
  name: string;
  /** Missing in offers saved before this field, null when the source does not say. */
  stay_type?: StayType | null;
  check_in: string;
  check_out: string;
  stars: number | null;
  rating: number | null;
  reviews: number | null;
  location_hint: string | null;
  /** Metres in a straight line, known only when the user wants to be near a beach. */
  beach_m?: number | null;
  image_url: string | null;
  conditions: string[];
};

export type Kind = "cheapest" | "sensible" | "comfortable";

export type Variant = {
  kind: Kind;
  why: string;
  flight: FlightOffer | null;
  stay: StayOffer;
  total_price: string;
  currency: string;
  over_budget: string | null;
  /** What it costs more than the cheapest variant, and what is better in it. */
  extra_price: string | null;
  gains: string[];
  airline_links: { airline: string; route: string; url: string }[];
};

export type Proposal = {
  id: string;
  variants: Variant[];
  airbnb_url: string | null;
  warnings: string[];
  checked_at: string;
};

export type PlanItem = {
  hour: string | null;
  what: string;
  note: string | null;
  place: string | null;
  map_url: string | null;
};

export type Plan = { days: { day: string; title: string; items: PlanItem[] }[] };

/** A destination with rough prices for everybody, before the exact search. */
export type Idea = {
  name: string;
  why: string;
  departure: string;
  back: string;
  from_airport: string | null;
  stops: number | null;
  flight_price: string | null;
  stay_price: string;
  total_price: string;
  over_budget: boolean;
  checked_at: string;
};

export type Ideas = { people: number; cards: Idea[] };

/** What a button on a card adds to the message, so the server does not have to guess. */
export type Pressed = { choice: Kind } | { destination: string };

export type Entry = {
  role: "user" | "assistant" | "ideas" | "proposal" | "plan";
  text: string;
  ideas: Ideas | null;
  proposal: Proposal | null;
  plan: Plan | null;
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
  /** `has_plan` is false after a new choice, although the chat still shows the older plan. */
  chosen: { proposal_id: string; kind: Kind; has_plan: boolean } | null;
  can_retry: boolean;
};

export type ChatEvent = {
  type: "view" | "delta" | "status" | "error";
  text: string;
  view: ChatView | null;
  can_retry: boolean;
};

export type AiStatus = {
  model: string;
  stand_in: boolean;
  spent_usd: string;
  limit_usd: number;
};

export type Me = { email: string | null };

export type TripSummary = {
  id: string;
  title: string | null;
  updated_at: string;
  destination: string | null;
  departure_date: string | null;
  return_date: string | null;
  chosen: boolean;
};
