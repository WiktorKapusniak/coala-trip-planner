type Picture = "bridge" | "city" | "coast" | "fjord" | "mountains" | "volcano";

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
  Albania: ["coast"],
  Andora: ["mountains"],
  Austria: ["city", "mountains"],
  Chorwacja: ["coast"],
  Cypr: ["coast"],
  Czarnogóra: ["coast", "mountains"],
  Egipt: ["coast"],
  Finlandia: ["fjord"],
  Grecja: ["coast"],
  Gruzja: ["mountains"],
  Hiszpania: ["coast", "city", "bridge"],
  Islandia: ["volcano", "fjord"],
  Malta: ["coast"],
  Norwegia: ["fjord", "mountains"],
  Portugalia: ["bridge", "coast"],
  Szwajcaria: ["mountains"],
  Szwecja: ["fjord", "city"],
  Słowenia: ["mountains"],
  Tunezja: ["coast"],
  Turcja: ["coast", "city"],
  Węgry: ["bridge", "city"],
  Włochy: ["coast", "bridge", "city"],
};

type Props = {
  /** "City, Country" as on the card. */
  place: string | null;
  /** Neighbours from one country get different pictures. */
  index?: number;
  className?: string;
  /** Where the sun stands, from the left edge. */
  sun?: string;
};

/** A drawn view with the sun behind it. Only decoration, so screen readers skip it. */
export function Scene({ place, index = 0, className = "", sun = "70%" }: Props) {
  const names = place?.split(", ") ?? [];
  const pictures = names.map((name) => PICTURES[name]).find(Boolean) ?? ["city", "bridge"];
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
        style={{ backgroundImage: `url(/scenes/${pictures[index % pictures.length]}.svg)` }}
      />
    </div>
  );
}
