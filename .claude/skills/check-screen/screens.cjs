// Opens saved screens of the app in three sizes, takes pictures and measures what a picture hides.
//
// node .claude/skills/check-screen/screens.cjs [--url http://localhost:3010] [--out DIR] [VIEW.json ...]
//
// A VIEW.json holds what the server sends after a message, one or a list. The website asks no
// server: every /api question is answered here. The start screen and the list of saved trips are
// always there too. Exit code 1: something is wrong.
const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright");

const SIZES = {
  laptop: { viewport: { width: 1366, height: 625 } },
  desktop: { viewport: { width: 1536, height: 730 } },
  phone: { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true },
};
const FILES = ["dolomity", "santorini", "stambul", "madera", "reine", "wenecja", "toskania", "merzouga"];

/** The same place always gets the same photo, and different places usually different ones. */
function photoOf(place) {
  const sum = [...place].reduce((total, letter) => total + letter.codePointAt(0), 0);
  const file = FILES[sum % FILES.length];
  return {
    sizes: [{ url: `/start/${file}-1600.avif`, width: 1600 }],
    width: 1600,
    height: 900,
    focus: 50,
    author: `Test ${file}`,
    page: `https://example.com/${file}`,
    source: "Test",
    licence: null,
  };
}

/** "2027-05-08", so many days from today. */
const inDays = (days) => new Date(Date.now() + days * 86_400_000).toISOString().slice(0, 10);

const trip = (id, destination, start, end, more = {}) => ({
  id: `trip-${id}`,
  title: null,
  updated_at: new Date(Date.now() - id * 40_000_000).toISOString(),
  destination,
  route: [],
  departure_date: start === null ? null : inDays(start),
  return_date: end === null ? null : inDays(end),
  people: 2,
  chosen: false,
  ...more,
});
const NEXT = trip(1, "Katania, Włochy", 24, 31, { chosen: true });
const PLANNED = [
  trip(2, "Kopenhaga, Dania", 150, 162, {
    route: ["Kopenhaga, Dania", "Göteborg, Szwecja", "Oslo, Norwegia", "Bergen, Norwegia"],
  }),
  trip(3, "Lizbona, Portugalia", 60, 67, { people: 4 }),
  trip(4, null, null, null, { title: "Ciepło w maju, do 3000 zł", people: null }),
  trip(5, "Ateny, Grecja", 95, null),
  trip(6, "Stambuł, Turcja", 110, 115),
];
const PAST = [trip(7, "Praga, Czechy", -60, -56), trip(8, "Wenecja, Włochy", -200, -196)];
/** What the list of saved trips can look like. */
const LISTS = {
  trips: [NEXT, ...PLANNED, ...PAST],
  "trips-planned": PLANNED.slice(0, 2),
  "trips-empty": [],
};

const args = process.argv.slice(2);
const option = (name, usual) => {
  const at = args.indexOf(name);
  return at < 0 ? usual : args.splice(at, 2)[1];
};
const url = option("--url", "http://localhost:3010");
const out = option("--out", "/tmp/screens");
const saved = path.join(__dirname, "views");
const files = args.length ? args : fs.readdirSync(saved).map((name) => path.join(saved, name));

function answer(route, view, list) {
  const { pathname, searchParams } = new URL(route.request().url());
  const json = (body) => route.fulfill({ json: body });
  if (pathname === "/api/login") return json({ supabase_url: null, publishable_key: null });
  if (pathname === "/api/me") return json({ email: null });
  if (pathname === "/api/ai")
    return json({ model: "test", stand_in: false, spent_usd: "0", limit_usd: 20 });
  if (pathname === "/api/photos") return json(photoOf(searchParams.get("place") ?? ""));
  if (view && pathname === `/api/conversations/${view.id}`) return json(view);
  if (pathname === "/api/conversations") return json(list ?? []);
  return route.fulfill({ status: 404, json: { detail: `${pathname} is not in screens.cjs` } });
}

/** Runs in the page. */
function measure() {
  const seen = (element) => {
    const box = element.getBoundingClientRect();
    if (!box.width || box.top < 0 || box.bottom > innerHeight) return false;
    if (box.left < 0 || box.right > innerWidth) return false;
    // Something else may lie on top of it, such as the message box.
    const top = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
    return element.contains(top);
  };
  const main = [...document.querySelectorAll("button.bg-sun, a.bg-sun")].filter(
    (element) => element.getClientRects().length && !element.disabled,
  );
  return {
    main: main.map((element) => element.innerText.trim().split("\n")[0]),
    visible: main.filter(seen).length,
    wider: document.documentElement.scrollWidth - innerWidth,
  };
}

async function shoot(browser, size, name, view) {
  const list = LISTS[name];
  const context = await browser.newContext({ ...SIZES[size], deviceScaleFactor: 1 });
  const page = await context.newPage();
  const problems = [];
  page.on("pageerror", (error) => problems.push(`error in the page: ${error.message}`));
  await page.route("**/api/**", (route) => answer(route, view, list));
  await page.goto(view ? `${url}/?c=${view.id}` : url, { waitUntil: "networkidle" });
  if (list) await page.getByRole("button", { name: "Moje podróże" }).filter({ visible: true }).click();
  await page.waitForTimeout(700); // the cards slide in
  const found = await page.evaluate(measure);
  await page.screenshot({ path: path.join(out, `${name}-${size}.png`) });
  await context.close();
  // People scroll on a phone. In a low window on a computer the button has to be in sight.
  if (size !== "phone" && found.main.length && !found.visible)
    problems.push(`main button below the edge: ${[...new Set(found.main)].join(", ")}`);
  if (found.wider > 0) problems.push(`the page is ${found.wider} px too wide`);
  const buttons = `${found.visible} of ${found.main.length} main buttons in sight`;
  console.log(`${problems.length ? "WRONG" : "ok   "} ${name}, ${size}: ${buttons}`);
  problems.forEach((problem) => console.log(`        ${problem}`));
  return problems.length;
}

(async () => {
  fs.mkdirSync(out, { recursive: true });
  const screens = [["start", null], ...Object.keys(LISTS).map((name) => [name, null])];
  for (const file of files) {
    const views = [JSON.parse(fs.readFileSync(file, "utf8"))].flat();
    const name = path.basename(file, ".json");
    views.forEach((view, at) => screens.push([views.length > 1 ? `${name}-${at + 1}` : name, view]));
  }
  const browser = await chromium.launch();
  const jobs = screens.flatMap(([name, view]) => Object.keys(SIZES).map((size) => [size, name, view]));
  let wrong = 0;
  while (jobs.length) {
    const now = jobs.splice(0, 4).map((job) => shoot(browser, ...job));
    for (const count of await Promise.all(now)) wrong += count;
  }
  await browser.close();
  console.log(`Pictures: ${out}`);
  process.exit(wrong ? 1 : 0);
})();
