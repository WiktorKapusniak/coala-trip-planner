export type Picture =
  | "beach"
  | "bridge"
  | "city"
  | "coast"
  | "fjord"
  | "harbour"
  | "mountains"
  | "volcano";

/** The server does not say what a place looks like, so the name decides. */
const PICTURES: Record<string, Picture[]> = {
  Katania: ["volcano"],
  Neapol: ["volcano"],
  Teneryfa: ["volcano"],
  Rzym: ["city"],
  Mediolan: ["city"],
  Bolonia: ["city"],
  Florencja: ["bridge"],
  Wenecja: ["bridge"],
  Madryt: ["city"],
  Sewilla: ["bridge"],
  Ateny: ["city"],
  Albania: ["beach", "coast"],
  Andora: ["mountains"],
  Austria: ["city", "mountains"],
  Chorwacja: ["coast", "harbour"],
  Cypr: ["beach", "coast"],
  Czarnogóra: ["harbour", "mountains", "coast"],
  Egipt: ["beach"],
  Finlandia: ["fjord"],
  Grecja: ["coast", "harbour", "beach"],
  Gruzja: ["mountains"],
  Hiszpania: ["beach", "harbour", "coast", "city"],
  Islandia: ["volcano", "fjord"],
  Malta: ["harbour", "coast"],
  Norwegia: ["fjord", "mountains"],
  Portugalia: ["bridge", "harbour", "beach"],
  Szwajcaria: ["mountains"],
  Szwecja: ["fjord", "city"],
  Słowenia: ["mountains"],
  Tunezja: ["beach", "coast"],
  Turcja: ["beach", "city", "coast"],
  Węgry: ["bridge", "city"],
  Włochy: ["harbour", "coast", "bridge", "city"],
};

/** From the city, or else from the country. */
const picturesOf = (place: string | null) =>
  (place?.split(", ") ?? []).map((name) => PICTURES[name]).find(Boolean) ?? ["city", "bridge"];

/** For places shown side by side: a picture not used yet, or else the one used longest ago. */
export function differentPictures(places: string[]): Picture[] {
  const taken: Picture[] = [];
  const last = (picture: Picture) => taken.lastIndexOf(picture);
  for (const place of places)
    taken.push(picturesOf(place).reduce((best, next) => (last(next) < last(best) ? next : best)));
  return taken;
}

type Props = {
  /** "City, Country" as on the card. */
  place: string | null;
  /** One from `differentPictures`. Without it the first picture of the place. */
  picture?: Picture;
  className?: string;
  /** Where the sun stands, from the left edge. */
  sun?: string;
};

/** A drawn view with the sun behind it. Only decoration, so screen readers skip it. */
export function Scene({ place, picture, className = "", sun = "70%" }: Props) {
  return (
    <div
      aria-hidden
      className={`overflow-hidden bg-linear-to-b from-white to-[#e9edf3] ${className}`}
    >
      <div
        className="absolute top-[10%] aspect-square h-1/4 -translate-x-1/2 rounded-full bg-sun transition-[left] duration-700"
        style={{ left: sun }}
      />
      <div
        className="absolute inset-0 bg-cover bg-position-[50%_35%]"
        style={{ backgroundImage: `url(/scenes/${picture ?? picturesOf(place)[0]}.svg)` }}
      />
    </div>
  );
}
