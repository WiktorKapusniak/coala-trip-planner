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
  tickets: {
    route: string;
    total_price: string;
    url: string;
    /** Empty in older offers: both tickets were then from the seller of the flight. */
    seller?: string;
  }[];
};

export type StayType =
  | "hotel"
  | "aparthotel"
  | "apartment"
  | "guesthouse"
  | "hostel"
  | "resort"
  | "campsite";

export type StayOffer = Offer & {
  /** Which source knows it. */
  provider: string;
  name: string;
  city?: string | null;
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
  /** From the average price of the country, because nobody sells the campsite online. */
  price_estimated?: boolean;
  /** A place for a night in a camper without the showers and the rest of a campsite. */
  stopover?: boolean;
};

export type RideMode = "plane" | "train" | "bus" | "ferry" | "car";

/** The way from one stop of a route to the next. */
export type RideOffer = Offer & {
  mode: RideMode;
  start: string;
  end: string;
  day: string;
  minutes: number;
  /** Local times, or null when only the length is known. */
  departure: string | null;
  arrival: string | null;
  from_place: string | null;
  to_place: string | null;
  changes: number | null;
  /** When false, `total_price` is 0 and means nothing. */
  price_known: boolean;
  /** By their own or hired car: the cost is in the road of the variant. Missing in older offers. */
  in_road?: boolean;
  road_km?: number | null;
};

export type Fuel = "petrol" | "diesel" | "lpg";

export type RoadLeg = { start: string; end: string; day: string; km: number; minutes: number };

/** The whole way by car. */
export type RoadOffer = Offer & {
  /** False in a hired car: only the way between the stops. Missing in older offers. */
  from_home?: boolean;
  vehicle?: "car" | "camper";
  /** Only a hired camper, and it is in `total_price`. */
  hire_price?: string | null;
  hire_days?: number | null;
  hire_estimated?: boolean;
  legs: RoadLeg[];
  km: number;
  minutes: number;
  fuel: Fuel;
  consumption: number;
  litres: number;
  fuel_price: string;
  /** Vignettes, motorways, bridges and ferries. */
  fees: { name: string; total_price: string; url: string | null }[];
  fees_price: string;
  /** Something could not be checked, in these countries when the source names them. */
  fees_missing: boolean;
  unchecked: string[];
};

/** A car hired at the airport for the time between the flights. The seller is the hire company. */
export type HireOffer = Offer & {
  name: string;
  category: string;
  automatic: boolean;
  electric: boolean;
  seats: number;
  pickup_place: string;
  dropoff_place: string;
  start: string;
  end: string;
  days: number;
  /** With a limit the source does not say how many kilometres. */
  unlimited_km: boolean;
  desk_hours: string | null;
  /** Of the hire company at this airport, from 0 to 10. */
  rating: number | null;
  reviews: number | null;
  /** Blocked on the card of the driver, and the most they pay for a damage. */
  deposit: string | null;
  excess: string | null;
  free_cancellation: boolean;
  /** Other cars for the same days. */
  others: {
    name: string;
    category: string;
    automatic: boolean;
    seats: number;
    total_price: string;
    url: string;
  }[];
};

/** One place of a trip through several of them. */
export type Stop = { city: string; nights: number; by: RideMode | null };

/** A tour or another activity. The price is the lowest one for the whole group. */
export type Tour = Omit<Offer, "id"> & {
  number: string;
  offer_id: string;
  /** Short and in Polish. `title` is the name on the page of the seller. */
  name: string;
  title: string;
  why: string;
  extra: string | null;
  days: number;
  minutes: number | null;
  /** The first day, known only for a tour of a few days inside a variant. */
  start: string | null;
  price_per_person: string;
  rating: number | null;
  reviews: number | null;
  excluded: string[];
  pickup: boolean;
  free_cancellation: boolean;
  warnings: string[];
  image_url: string | null;
};

export type Kind = "cheapest" | "sensible" | "comfortable";

export type Variant = {
  kind: Kind;
  why: string;
  flight: FlightOffer | null;
  stay: StayOffer;
  /** Filled when a tour of a few days cuts the stay in two. */
  after: StayOffer | null;
  tour: Tour | null;
  /** Only on a route: the stays at the next stops and the way to each of them. */
  more: StayOffer[];
  rides: RideOffer[];
  /** Only by their own car, or by a hired one on a route. */
  road: RoadOffer | null;
  hire: HireOffer | null;
  total_price: string;
  currency: string;
  over_budget: string | null;
  /** What it costs more than the cheapest variant, and what is better in it. */
  extra_price: string | null;
  gains: string[];
  /** What to know before choosing: an early flight, few reviews. */
  cautions: string[];
  airline_links: { airline: string; route: string; url: string }[];
  /** The same flights at the other sites. No price when the site was not asked about them. */
  other_prices: { seller: string; route: string | null; url: string; total_price: string | null }[];
};

export type Proposal = {
  id: string;
  /** The city these offers are for. The trip may be about another one now. */
  destination: string | null;
  route: Stop[];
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
  /** Missing in older plans. */
  ride?: RideMode | null;
};

export type PlanDay = {
  day: string;
  title: string;
  /** What to show in the photo, in English. Missing in older plans. */
  sight?: string | null;
  /** Where they sleep, only on a route. */
  town?: string | null;
  items: PlanItem[];
};

export type Plan = { days: PlanDay[] };

/** A photo of a place. The file stays on the site it comes from. */
export type Photo = {
  /** The smallest first. */
  sizes: { url: string; width: number }[];
  width: number;
  height: number;
  /** What stays when the photo is cut to a low strip: 0 is its top, 100 its bottom. */
  focus: number;
  author: string;
  page: string;
  source: string;
  licence: string | null;
};

/** A destination with rough prices for everybody, before the exact search. */
export type Idea = {
  name: string;
  why: string;
  departure: string;
  back: string;
  from_airport: string | null;
  stops: number | null;
  flight_price: string | null;
  /** There and back by their own car, with the tolls. The way itself is one way only. */
  road_price?: string | null;
  road_km?: number | null;
  road_minutes?: number | null;
  hire_price?: string | null;
  camper?: boolean;
  /** They want a car there, but its price is not known and not in the total. */
  hire_missing?: boolean;
  stay_price: string;
  total_price: string;
  /** What to check about the stay behind the price. Missing in older conversations. */
  cautions?: string[];
  /** For the same place before the last change of the note. */
  old_price?: string | null;
  over_budget: boolean;
  checked_at: string;
};

export type Ideas = { people: number; cards: Idea[] };

/** A trip through several places with a rough cost for everybody. */
export type RouteCard = {
  number: string;
  name: string;
  why: string;
  /** Fewer nights than planned are left after a night on the way there, else null. */
  stops: (Stop & { see: string; nights_there: number | null })[];
  /** A price is null when nobody gives it online. The total leaves it out then. */
  rides: {
    mode: RideMode;
    minutes: number;
    seller: string;
    price: string | null;
    in_road?: boolean;
  }[];
  departure: string;
  back: string;
  from_airport: string | null;
  lands_at: string | null;
  leaves_from: string | null;
  flight_price: string | null;
  /** The whole way by car, with their own one from home and back. Missing in older cards. */
  road_price?: string | null;
  road_km?: number | null;
  way_there?: RoadLeg | null;
  way_home?: RoadLeg | null;
  hire_price?: string | null;
  camper?: boolean;
  hire_missing?: boolean;
  stay_price: string;
  total_price: string;
  over_budget: boolean;
  checked_at: string;
};

export type Routes = { people: number; cards: RouteCard[] };

export type SavingKind = "when" | "airport" | "shorter";

/** One change that makes the trip cheaper, or a few at once. Prices are rough and for everybody. */
export type Saving = {
  number: string;
  kinds: SavingKind[];
  saved: string;
  total_price: string;
  /** What is still missing to fit the budget, else null. */
  over_budget: string | null;
  departure: string;
  back: string;
  /** The stops that are left, only on a route. */
  route: Stop[];
  left_out: string | null;
  /** Only for another airport. */
  city: string | null;
  airport: string | null;
  km: number | null;
  /** A new ride without a price anywhere, so the total holds a guess of it. */
  guessed_ride: string | null;
  /** Days of lessons that the children miss, unless it is their winter break. */
  lessons_lost?: number;
  winter_break?: boolean;
};

export type Savings = {
  people: number;
  budget: number | null;
  /** The trip as it is now, counted in the same way as the changes. */
  departure: string;
  back: string;
  total_price: string;
  cards: Saving[];
  useless: SavingKind[];
  /** The sources did not answer about these. */
  unknown: SavingKind[];
  checked_at: string;
};

/** What a button on a card adds to the message, so the server does not have to guess. */
export type Pressed =
  | { choice: Kind }
  | { destination: string }
  | { route: string }
  | { saving: string }
  | { tour: string }
  | { drop_tour: string };

export type Entry = {
  role: "user" | "assistant" | "ideas" | "routes" | "proposal" | "savings" | "tours" | "plan";
  text: string;
  ideas: Ideas | null;
  routes: Routes | null;
  proposal: Proposal | null;
  savings: Savings | null;
  tours: { cards: Tour[] } | null;
  plan: Plan | null;
};

/** "own" is a train or a coach they arrange themselves, so only the stays are looked for. */
export type Transport = "plane" | "car" | "camper" | "own";

/** A car hired where they land. Only when they fly. */
export type HiredCar = "no" | "any" | "automatic";

export type Car = {
  fuel: Fuel;
  /** Litres for 100 km. Null means the usual one for this fuel. */
  consumption: number | null;
};

/** A camper for a trip from home, their own or hired. */
export type Camper = {
  hired: boolean;
  /** Litres of diesel for 100 km. Null means the usual ones. */
  consumption: number | null;
  /** From an offer they have. Null means an estimate. */
  price_per_day: number | null;
};

export type Brief = {
  transport: Transport;
  car: Car | null;
  camper: Camper | null;
  hired_car: HiredCar;
  origins: string[];
  destination: string | null;
  /** The stops of a trip through several places. The first one is the destination too. */
  route: Stop[];
  departure_date: string | null;
  return_date: string | null;
  flex_days: number;
  /** A loose time the user named. The trip has to fit in it. */
  period: { first: string; last: string } | null;
  nights: number | null;
  adults: number | null;
  children_ages: number[];
  budget: number | null;
  budget_per_person: boolean;
  tour: { offer_id: string; name: string; days: number } | null;
};

export type ChatView = {
  id: string;
  brief: Brief;
  missing: string[];
  entries: Entry[];
  /** `has_plan` is false after a new choice, although the chat still shows the older plan. */
  chosen: {
    proposal_id: string;
    kind: Kind;
    has_plan: boolean;
    /** The variant and the day tours together. */
    total_price: string;
    over_budget: string | null;
  } | null;
  /** Day tours the user added to the trip. */
  outings: { cards: Tour[]; total_price: string };
  can_retry: boolean;
  /** Ready answers to the last question. */
  answers: string[];
  /** The note is complete, but there are no prices for it: it is new or was just changed. */
  search_needed: boolean;
};

/** What the user changes in the note without writing. A field left out keeps its value. */
export type NoteEdit = Partial<
  Pick<
    Brief,
    | "transport"
    | "hired_car"
    | "origins"
    | "destination"
    | "route"
    | "departure_date"
    | "return_date"
    | "adults"
    | "children_ages"
    | "budget"
    | "budget_per_person"
  >
> & { car?: Car; camper?: Camper; forget?: "budget"[] };

/** The cards that have their own place next to the conversation. */
export type Stage = "ideas" | "routes" | "proposal" | "savings" | "tours" | "plan";

export type ChatEvent = {
  /** The text of "stage" says which cards are being made. */
  type: "view" | "delta" | "status" | "stage" | "error";
  text: string;
  view: ChatView | null;
  can_retry: boolean;
};

/** One line of what the agent does while the user waits. */
export type Step = { text: string; done: boolean };

export type AiStatus = {
  model: string;
  stand_in: boolean;
  spent_usd: string;
  limit_usd: number;
};

/** What a new trip starts from. */
export type Usual = {
  origins: string[];
  adults: number | null;
  children_ages: number[];
  cabin_bags: number;
  checked_bags: number;
  car: Car | null;
};

export type Profile = {
  usual: Usual;
  /** Read from the last trip and not confirmed yet. */
  guessed: boolean;
  /** Places the agent does not propose again. */
  rejected: { place: string; why: string | null }[];
};

export type Me = { email: string | null };

export type TripSummary = {
  id: string;
  title: string | null;
  updated_at: string;
  destination: string | null;
  route: string[];
  departure_date: string | null;
  return_date: string | null;
  people: number | null;
  chosen: boolean;
};
