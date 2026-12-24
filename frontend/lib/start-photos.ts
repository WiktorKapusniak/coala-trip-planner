export type StartPhoto = {
  file: string;
  place: string;
  author: string;
  /** Shown until the photo loads: the top and the middle of its sky. */
  sky: [string, string];
};

/**
 * Chosen by hand: a calm light sky under the title and one clear view below. The files are in
 * public/start, under the Unsplash licence. Neighbours
 * differ, because every day shows the next one.
 */
const PHOTOS: StartPhoto[] = [
  { file: "etna", place: "Etna, Włochy", author: "Giuseppe Famiani", sky: ["#d6cfd7", "#e7cecd"] },
  { file: "madera", place: "Madera, Portugalia", author: "Matthias Neufeld", sky: ["#a6ccf7", "#a5c1da"] },
  { file: "merzouga", place: "Sahara, Maroko", author: "Fahad Al Rabbani Jillani", sky: ["#d6dddd", "#ecddc4"] },
  { file: "reine", place: "Reine, Norwegia", author: "Johny Goerend", sky: ["#c8c7cc", "#d0ac99"] },
  { file: "wenecja", place: "Wenecja, Włochy", author: "Maria Herranz", sky: ["#b7c0e3", "#b2c5e4"] },
  { file: "kapadocja", place: "Kapadocja, Turcja", author: "Kakajan Öwezow", sky: ["#e6ecea", "#eef1ef"] },
  { file: "pelmo", place: "Dolomity, Włochy", author: "Tobias Rademacher", sky: ["#e7c8b7", "#eaab97"] },
  { file: "santorini", place: "Santorini, Grecja", author: "Travis Fish", sky: ["#d7dadd", "#efe2db"] },
  { file: "tatry", place: "Tatry, Polska", author: "Michał Parzuchowski", sky: ["#acc4c2", "#d1d5ce"] },
  { file: "toskania", place: "Toskania, Włochy", author: "Grigory Mikhaylov", sky: ["#e2e5df", "#fce0ab"] },
  { file: "stambul", place: "Stambuł, Turcja", author: "Arthur Shuraev", sky: ["#91acc5", "#bcc4d0"] },
  { file: "dolomity", place: "Dolomity, Włochy", author: "Tobias Rademacher", sky: ["#f2d2b9", "#f4dcba"] },
];

/** Another one every day, by the date on the user's clock. */
export function photoOfTheDay(now = new Date()): StartPhoto {
  const day = Math.floor(Date.UTC(now.getFullYear(), now.getMonth(), now.getDate()) / 86_400_000);
  return PHOTOS[day % PHOTOS.length];
}
