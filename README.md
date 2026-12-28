# Coala — AI travel planner

Coala plans trips in a chat: you say where you live, when you can go and what you can spend, and it
proposes flights, a place to stay and a plan for each day, with links to book. It is a private app
for invited people.

**The core rule:** the language model talks and plans, ordinary code finds and compares prices. The
model never states a price from memory; it points to an offer saved in the database.

```text
Next.js  ──►  FastAPI  ──►  agent (LangChain)  ──►  search engine  ──►  Kiwi (MCP): flights
   │             │                                   compares, sorts     Trivago (MCP): stays
Google login     └──►  PostgreSQL: trips, chats, offers                  Skiplagged, SerpApi: flights
(Supabase)                                                               Airbnb: a ready search link
                                                                         openfootball: match dates
                                                                         OpenStreetMap: beaches, hours
                                                                         Viator, TourRadar: tours
                                                                         Google Maps (SerpApi), Virail,
                                                                         Ferryhopper: trains, buses,
                                                                         ferries
```

## Status

- [x] **1. Search engine**: flights, stays, both together, offers saved in the database
- [x] **2. Agent and chat**: LangChain, trip note, spending limits, offer cards, chosen variant,
  plan of the days
- [x] **3. Accounts**: Google login by invitation, trip history and editing, traveller profile
- [x] **4. Look and PDF**: photos of places, layouts for a computer and a phone, PDF of the trip
- [x] **5. Routes and tours**: trips through several towns with trains, buses, ferries and flights
  between them, return from another city, tours at the destination
- [ ] **6. Internet**: the settings for Vercel, Render and Supabase are ready, nothing is online yet
- [ ] **7. Extras**: a map, Apple login, price alerts, sharing and voting

Until login is set up the app works only on your own computer.

## Run it

You need Docker.

```bash
docker compose up --build -V
```

Open <http://localhost:3000> for the chat. The server's own test page is at
<http://localhost:8000/docs>. Saving a file reloads the running app. After changing packages or
migrations run the command again. `-V` refreshes the installed packages; your trips stay.

### Keep one running for everyday use

The command above runs the code as it is in the folder, so a changed file or another branch changes
the app at once. For everyday use there is a second set of containers,
[`docker-compose.live.yml`](docker-compose.live.yml): the code is inside the images, the website is
the finished build, and the database is separate. It has its own folder, always on `main`:

```bash
git clone https://github.com/WiktorKapusniak/coala-trip-planner.git ~/coala-live
ln -s ~/coala-trip-planner/.env ~/coala-live/.env      # one file with the keys for both
~/coala-live/scripts/deploy.sh                         # again for every new version
```

`deploy.sh` builds the new version next to the running one, waits until nobody has used the chat for
three minutes, copies the database, changes the containers and checks that the app answers. After a
change in `.env` run it as well. The containers start again together with Docker.

Both use the ports 3000 and 8000. To run the code from your folder at the same time:

```bash
WEB_PORT=3010 API_PORT=8010 docker compose up --build -V
```

**Copies.** The container `backup` copies the everyday database once a day to `~/coala-live/backups/`,
and `deploy.sh` does it before every new version. The last 14 of each kind stay. Logs of earlier
versions are in `logs/`. This puts a copy back in place of what is there now:

```bash
cd ~/coala-live
docker compose -f docker-compose.live.yml stop backend
docker compose -f docker-compose.live.yml exec -T db pg_restore -U coala -d coala \
  --clean --if-exists --no-owner --single-transaction < backups/FILE.dump
docker compose -f docker-compose.live.yml start backend
```

## Connect a language model

Without a key the app uses a free stand-in. Its searches and prices are real, but it understands
only sentences like `Warszawa - Barcelona, 2027-05-08 do 2027-05-15, 2 osoby, 5000 zł`.

```bash
cp .env.example .env      # then paste one key into .env
docker compose up -d
```

| Key in `.env` | Model used by default | Cost of 1M tokens in / out |
| --- | --- | --- |
| `ANTHROPIC_API_KEY` | Claude Haiku 5.5 | 0.10 / 0.50 USD |
| `OPENAI_API_KEY` | GPT-6 Luna | 0.10 / 0.50 USD |
| `GOOGLE_API_KEY` | Gemini 3.5 Flash-Lite | free tier, for your own tests only |

`AI_MODEL` picks another model, for example `anthropic:claude-sonnet-5-6`. A model must have its
price in `backend/app/agent/costs.py`, because the spending limits depend on it.

`AI_EFFORT` sets how long the model thinks before it writes. Without it OpenAI models work at `low`,
and at `medium` once a variant is chosen, because then they write the plan of the days.

## Set up login

Without this everybody is one person called "local", and the server answers only at `localhost`.

1. **Supabase**: create a project at [supabase.com/dashboard](https://supabase.com/dashboard). In
   Authentication → Sign In / Providers turn off "Allow new users to sign up" and the Email
   provider. Open the Google provider and copy its callback URL.
2. **Google**: in [Google Auth Platform](https://console.cloud.google.com/auth/overview) create an
   app with the audience "External" and publish it. In Clients create a "Web application" with the
   callback URL as an authorized redirect URI. Paste its client ID and secret in the Google provider
   in Supabase and turn the provider on.
3. **Address of the website**: in Authentication → URL Configuration the Site URL has to be
   `http://localhost:3000`, or your domain on a public server. Then add `http://localhost:3000` to
   the Redirect URLs, so the login still works on your computer.
4. **People**: for each person choose Authentication → Users → Add user → Create new user, with
   their Google address, any long password and "Auto Confirm User".
5. Put `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY` and `INVITED_EMAILS` in `.env` and run
   `docker compose up -d`.

There are two locks. Supabase refuses to create an account for a stranger. The server checks every
question on its own: the signature of the token with the public keys of Supabase, its date and
project, whether it comes from a Google login, and whether the address is in `INVITED_EMAILS`.
Removing an address from that line and running `docker compose up -d` shuts the person out at once.

A public server must not have `LOCAL_WITHOUT_LOGIN`. Without it and without Supabase the server does
not start.

## Put it on the internet

Everything runs on free plans; only the language model costs money.

```text
browser ──► Vercel (website, only files)
   └──────► Render (FastAPI, render.yaml) ──► Supabase (PostgreSQL, schema "coala")
```

The browser asks Render directly, because Vercel cuts what it passes on after 120 seconds and an
answer can take longer. Render sleeps after 15 minutes without a question, so the first visit waits
a minute or two on the screen "Coala się budzi".

1. **Database**: in the SQL Editor of Supabase, with a long password of letters and digits:

   ```sql
   create role coala login password '...';
   grant coala to postgres;
   create schema coala authorization coala;
   ```

   The Data API shows only the schema `public`, so nobody can read these tables with the
   publishable key. The role cannot see the accounts in `auth` either. The server finds the schema
   by itself, because it is called the same as the role, and creates the tables when it starts.
2. **Server**: in Render choose New → Blueprint and this repository. It reads `render.yaml` and asks
   for the values. `DATABASE_URL` is the "Session pooler" address from Connect in Supabase, with the
   role changed: `postgresql://coala.PROJECT:PASSWORD@HOST:5432/postgres?sslmode=require`. The direct
   address needs IPv6. `WEBSITE_ORIGINS` is the address of the website, without a slash at the end.
3. **Website**: in Vercel import this repository with the Root Directory `frontend` and set
   `NEXT_PUBLIC_API_URL` to the address of the server, like `https://coala-api.onrender.com`. It is
   built into the pages, so a change needs a new deployment.
4. **Login**: put the address of the website in Supabase as the Site URL (see above).

A merge to `main` puts a new version online: the server only when the checks on GitHub pass.
Addresses made by Vercel for pull requests cannot reach the server, because they are not in
`WEBSITE_ORIGINS`.

**Copies.** The free Supabase makes none and pauses a project after a week without use. Put the same
address in `.env` as `CLOUD_DATABASE_URL` and run `scripts/backup.sh`: it writes to `backups/` and
keeps the last 14. This puts a copy back in place of what is there now:

```bash
export CLOUD_DATABASE_URL=...   # the same as in .env
docker run --rm -i -e CLOUD_DATABASE_URL postgres:18 sh -c 'pg_restore --clean --if-exists \
  --no-owner --schema=coala --single-transaction -d "$CLOUD_DATABASE_URL"' < backups/FILE.dump
```

## How the agent works

1. `update_trip_brief` writes what you say in the trip note: from, to, dates, people, budget. A new
   trip starts from the profile: usual start, people and bags, taken from your last trip until you
   correct them, and places you turned down. `remember` changes it when you say what is always so,
   `GET` and `PUT /api/profile` read and replace it. It is in the `profiles` table.
2. `check_destinations` helps people who do not know where to go. The model names four to six places
   that suit them, such as Sicily or the whole of Europe. Code finds the cheapest easy flight to each
   city there and the cheapest stay rated 8.0 or more. That takes about 13 seconds and uses no SerpApi
   requests. `show_destinations` shows three or four of them with rough prices and the same warnings
   about the stay as on the later cards, such as a suspiciously low price. Rejected places are
   kept in the trip note with the reason, and code never offers them again. After a change of the
   airport, dates or people `recheck_destinations` prices the places from the cards again.
   For a trip through several places `propose_routes` prices two or three whole routes: the flight to
   the first town, the rides between the towns, a stay in each and the flight home from the last one.
   The model names the towns, the nights and what is worth seeing there. The code puts the
   towns of a route that zigzags in a shorter order. It never turns a route round for the price: when
   the flights are cheaper the other way, the model offers that as an answer. When the user has said
   where to begin or where to go home from, the model writes it in `starts_in` and `ends_in`, and the
   code moves that town there. This takes 20–40 seconds. Until routes were on the screen, `search_offers` refuses a route whose nights the user has
   not said, and a drive of more than ten hours without a night on the way (`settled.py`): the model
   used to decide it alone.
3. `search_offers` runs the search engine once the note has a destination, and gives every offer a
   short number. Stays are searched on the three cheapest pairs of dates and on up to two more: the
   cheapest with at most one stop, from the city named first, or direct.
4. `propose_trip` shows three variants. Code picks the cheapest. The model points to the other two
   by number, and the prices and links on the cards come from the database. Code refuses a pair that
   is weaker than the one it suggested, unless the user ruled that one out or it breaks the budget.
   The same hotel comes twice only with a better flight, so sometimes there are two cards.
   `show_more` finds offers that were on no card yet: first among those already saved, then away from
   the centre, and says what more money would buy.
   When everything is over the budget, `find_savings` runs once for the trip without being asked. It
   prices another month, another airport and a shorter trip, and all of them together when none is
   enough alone. The cards show how much each change saves. Their button changes the trip note
   without the model, and then the agent searches the changed trip. A family with children aged 6 to
   18 gets the best time without lessons, and next to it the cheapest one in the school year with the
   number of lessons lost (`app/agent/school.py`, the Polish school year). The winter break depends on
   the region, so the card only says that it may be one.
5. The "Wybieram" button saves the choice in the `trips` table without the model. `choose_variant`
   does it for a choice made in words, and the model has to quote them.
6. `find_matches` reads the league schedule. There is no source for concerts and cups yet, so the
   agent has to say that it does not know.
7. `search_tours` finds tours and activities for any destination: a guided visit in Rome, a day
   trip from Barcelona, a safari in Kenya. `show_tours` shows up to four cards. The model writes a
   short Polish name, a reason and what is not included. Code refuses a card that hides an entrance
   fee named by the organiser, or that names an amount the organiser did not give. The button "Dodaj
   do podróży" adds a tour without the model, `add_tour` needs a quote of the user.
   - A **day tour** joins the cost of the chosen variant and gets its hours in the plan.
   - A **tour of a few days** replaces some nights. `search_offers` then looks for two stays, before
     and after it, and compares the earliest start with the latest. One night at the destination
     always comes before the tour and one after it.
8. `save_day_plan` takes a plan written by the model. Code checks that it covers every day from
   landing to the flight home and repeats no place by accident, adds the days of the flights when
   they were left out, the flights and matches with their real hours, and makes the
   map links. Museums and other places with closing days are checked on OpenStreetMap: a plan with
   a closed one goes back to the model, twice at most, and the hours are shown under each item. The
   model hears everything that is wrong at once and then sends only the days that change: the last
   version of all days is kept in the state of the conversation (`draft`).

9. The model may end a question with two to four ready answers. Code cuts them out of the text, drops
   those with a price and sends them to the screen in a separate field, for buttons.
   `PATCH /api/conversations/{id}/note` changes the trip note from the screen without the model.
   In the same place (`app/agent/answers.py`) "nie podałeś daty" becomes "nie podano daty", because
   nobody has told Coala the user's gender and the model sometimes forgets that.
10. A **route** in the note (`route`: towns with nights) changes the steps above. A variant is then
   one flight, a stay in each town and one ride for every move, `propose_trip` takes the numbers of
   other stays and rides, and the plan has every ride once and a town for each day. The dates in the
   note always equal the sum of the nights. Tours of a few days work only with a single destination.
11. "Pobierz PDF" downloads the chosen variant: tickets, stay, costs, links and the plan of the days.
   No model takes part. The server reads the saved offers, fills the template in `backend/app/pdf/`
   and WeasyPrint turns it into pages. Only the owner of the trip can download it.

A flight with a night at an airport or a change of airport between flights is skipped when there is
another one, and the cards say how much cheaper it was. The agent also checks two days earlier and
later and suggests moving the trip when that saves at least 10%.

When the provider of the model is overloaded, the server asks again up to three times. If that does
not help, the chat shows "Spróbuj ponownie", which goes on from the last saved step without a new
search.

The limits: 20 model calls for one message, 90,000 tokens in one conversation, and 20 USD a month
for everybody or 3 USD for one person. The cost of each call is saved in the `model_calls` table.
The amount is checked before a call, so the last one can go slightly over the limit.

## Search endpoints

| Endpoint | What it does |
| --- | --- |
| `POST /api/search/flights` | Cheapest flights, also on nearby dates and from up to 3 cities |
| `POST /api/search/stays` | Cheapest places to stay |
| `POST /api/search/trips` | Cheapest flight and stay together |
| `GET /api/offers/{id}` | An offer found earlier |

Example body for `/api/search/trips`:

```json
{
  "flight": {
    "origins": ["Warszawa"],
    "destination": "Rzym",
    "departure_date": "2027-05-08",
    "return_date": "2027-05-15",
    "flex_days": 3,
    "adults": 2,
    "cabin_bags": 1
  },
  "min_rating": "8.0"
}
```

**More flight sources.** Every search compares Kiwi with two others:

- [Skiplagged](https://skiplagged.github.io/mcp/), without a key. It gives prices of direct flights
  close to Google Flights, converted from dollars. "Hidden city" tickets, where you leave the plane
  at the change, are never shown. It is skipped when the trip has bags, because its prices do not
  include them. `USE_SKIPLAGGED=false` in `.env` switches it off.
- Google Flights through [SerpApi](https://serpapi.com), optional: put `SERPAPI_API_KEY=...` in
  `.env`. Every full search asks it, which takes two of the 250 free requests a month, and the
  answers are remembered for three hours. Rough prices of routes ask it only when Kiwi is silent. The
  card of a flight lists the prices from the other sources, and always has a link that opens the same
  flights in Google.

**Between the towns of a route** the search asks four sources. Only the second one needs a key:

- Kiwi for direct flights of the day, unless the towns are closer than 150 km. When there is none and
  the towns are more than 600 km apart, flights with one change too.
- Google Maps through SerpApi, with the same `SERPAPI_API_KEY`, for trains: how long they take, the
  changes and the operator. The question is about a usual Tuesday soon, because timetables for later
  dates are not there yet, so the card gives no hours. The answer for a pair of towns is saved in the
  `known_ways` table for 120 days, so it costs one of the 250 questions. The last 50 of a month are
  left for flights. Without the key only the trains of Virail are left.
- [Virail](https://www.virail.com) for buses and some trains, with hours and prices. It limits the
  number of questions, so after a refusal it rests for 15 minutes. `USE_VIRAIL=false`.
- [Ferryhopper](https://www.ferryhopper.com) for ferries, with the exact price for the group. Only its
  search and price tools are used, never the ones that book. A town whose port it does not know
  counts as a town without a ferry. `USE_FERRYHOPPER=false`.

Rome2Rio is not used: its terms forbid automated questions. When a source does not answer, the cards
say which ways could not be checked.

Many train prices are in no free source. Such a ride has its length, its operator and a link, the
screen says "cena u przewoźnika", and the sum leaves it out and says so.

Kiwi refuses good questions when many come at once, and after about 200 refusals in a few seconds it
blocked the whole address for some minutes (HTTP 403). So it gets at most three questions at a time,
its answers are remembered for ten minutes, and a refused question is asked twice more, after about 1
and 3 seconds. After three failures in a row nobody asks it for a minute, then for two, up to 15.
Skiplagged limits questions as well (HTTP 429) and gets the same treatment. Without Kiwi the flights
come from Google and Skiplagged, and when the dates may move, Skiplagged's calendar of fares chooses
them. The cards also link to the same flight on the airline's own site: the airlines forbid checking
their prices automatically.

**The way in their own car.** When the note says they go by car, the search looks for no flights. It
counts one road from home through all stops and back, and every variant holds it:

- [OpenVan.camp](https://openvan.camp/) gives the kilometres, the time, the price of fuel in every
  country on the way, the vignettes and the tolls. It needs no key. Its data is under CC BY 4.0, so
  the card and the PDF link to it. `USE_OPENVAN=false` switches it off.
- The fuel is counted for petrol and 6.5 l per 100 km until they say what their car burns. That can
  be saved in the profile.
- OpenVan picks a vignette for each drive separately. `app/search/roads.py` finds the cheapest set for
  all days in a country, so a week in Vienna gets one vignette of ten days and not two of one day.
- Tolls paid in only one direction are asked about in the other one too. When a part of the fees is
  not known, the card names the countries to check. Parking is never in the sum.
- The plan starts with leaving home at 7:00 and ends with being back by 22:00, with a break of 15
  minutes after every two hours. A drive of more than nine hours gets a warning. A proposed route
  with one over ten hours goes back to the agent, which adds a night on the way, unless the user wants
  long drives.
- The towns for these nights come from the code, because the model often picks one that is too far.
  `app/search/towns.py` takes towns that cut the way into even days, the bigger ones first, and
  OpenVan checks every drive. The agent gets up to two rows of different towns, with no drive over
  nine hours, so there are two routes to choose from. When OpenVan is silent, the agent gets only the
  hours to aim at. The towns are from [GeoNames](https://www.geonames.org/) (CC BY 4.0), 859 of them
  with at least 60,000 people, in `towns.csv`.

The time by car between the stops of other trips comes from OpenVan too.

**A car hired where they land.** The note has `hired_car`: `no`, `any` or `automatic`. It counts only
when they fly:

- The car is taken 45 minutes after landing and given back two hours before the flight home, both to a
  full hour. When they fly home from another town, it is given back there.
- On a route they drive between all the stops, so OpenVan counts the fuel and the tolls of these
  parts. The vignette of the country where the car comes from is left out, because the car has one. In
  one place nobody knows how far they will drive, so the fuel is not in the sum.
- The price comes from [Car Rental Brain](https://carrentalbrain.com/), which compares DiscoverCars
  for exact hours, without a key and with the fee for giving the car back elsewhere. Its terms let an
  assistant ask for one person's trip and want its name with a link. `USE_CAR_RENTAL_BRAIN=false`
  switches it off.
- Of the 20 cheapest cars with enough seats the code takes the cheapest one whose desk is open when
  they land, whose company has at least 7 out of 10, that is not electric and has no limit of
  kilometres. A condition that no car meets is left out, and the card says so.
- Without a price the card says that the sum leaves the hire out. "Zbij cenę" compares only trips that
  have the same parts in the sum.

**A camper.** With `transport: camper` the way is counted like in their own car, with 11 l of diesel
per 100 km and the tolls of a van, and the stays are campsites within 30 km:

- [BuscaTuCamping](https://www.buscatucamping.com/conector-ia) knows them in Spain, France, Germany,
  Italy, Switzerland, Portugal, Morocco and Andorra. It is free, without a key, and says which are
  open on the first night. `USE_BUSCATUCAMPING=false` switches it off. Elsewhere, or when it does
  not answer, they come from OpenStreetMap, which seldom knows the season.
  Its servers are often busy. Then the card has a campsite to choose on Google Maps.
- Neither gives a price for the dates, so a night costs the average of the country from an analysis
  of PiNCAMP or ACSI for the high season of 2026 (`A_NIGHT` in `app/search/providers/campsites.py`),
  less outside July and August, and more with five stars. A stopover, which is a place for the night
  without showers, costs half of it: that half is a guess, because nobody publishes such averages.
  The cheapest variant may have stopovers, the sensible one has full campsites, and the comfortable
  one those with four or five stars.
- Nobody publishes live prices of campers in Europe without a contract. A day of the hire is an
  estimate from a Polish price list: 940 zł in July and August and 585 zł in other months
  (`HIGH_SEASON` and `LOW_SEASON` in `app/agent/road.py`). A price from an offer, written in the
  note, replaces it.
- The card, the PDF and the agent call both an estimate. Both are in the sum: without them a camper
  would look cheap next to a hotel. The driving time is that of a car.

## Photos of places

`GET /api/photos?place=Katania, Włochy` gives one photo of a city, and with `&near=...` a photo of a
sight around that city. The first good one is saved in the `place_photos` table, so a trip always
looks the same. A place without a photo is asked about again after a week. The files stay on the site
they come from, and the page names the author.

The sources are asked in this order:

1. `backend/app/photos/chosen.json`, a list of popular places with photos picked by hand. It needs no
   question to anyone. A city without its own entry takes the nearest one within `radius_km`.
   `focus` says which part of the photo stays when it is cut to a low strip.
2. [Unsplash](https://unsplash.com/developers), optional: put `UNSPLASH_ACCESS_KEY=...` in `.env`.
   The free key allows 50 questions an hour, and one new place takes two.
3. [Wikimedia Commons](https://commons.wikimedia.org), without a key. The English Wikipedia finds the
   article about the place, its coordinates tell whether it is the right one, and its main picture is
   taken. A collage, a map, a small or an upright picture gives way to a photo awarded by the
   community and taken within 10 km, and then to any photo with the name of the place. Wikimedia allows about ten questions a minute, so the backend
   asks one at a time, waits as long as it is told to, and the page asks again after an error.

The start screen has its own twelve photos in `frontend/public/start`, another one every day.

## How the search finds low prices

- **Place names** are translated first. Kiwi reads the Polish "Rzym" as Tobago, so it gets "Rome",
  and offers to a wrong city, or with a return from another city, are dropped. Airports have their
  Polish names too: "Modlin" is WMI. The exact search refuses countries, big islands and continents,
  because the middle of Crete is not a place to look for a hotel. The agent offers cities there
  instead.
- **Dates**: `flex_days` moves the whole trip and keeps its length. The exact dates are always
  asked about as well.
  In the chat the model only names a loose time, such as "the second half of September", and the
  number of nights. `app/agent/period.py` turns it into days, knows the Polish long weekends, and
  no search leaves that time until the user agrees to it in their own words.
- **Two one-way tickets** are compared with one return ticket. For the very same flights they must
  be at least 3% cheaper, because they mean two purchases.
- **Bags** are part of the question, because the cheapest flight with a bag is often another one.
- **Stays**: one Trivago request returns popular hotels, not the cheapest. The engine keeps asking
  for "anything cheaper" until there is nothing left. `price_floor_confirmed` says if it got there.
  The same first question goes out also with the "kitchen" filter, which brings whole flats and
  Airbnb offers. `stay_type` tells a hotel from a flat or a hostel.
- **Beaches**: OpenStreetMap (Overpass, no key) says where they are, and only when the user wants to
  be near one. Stays are then searched around the beach as well. The public servers are often busy, so
  the app asks again for up to 20 seconds and otherwise says that it does not know the distance.
- **Variants**: "cheapest" is always the lowest sum. "Sensible" is the cheapest good one, and
  "comfortable" spends more of the budget when it buys a better stay. The code lists on the card what
  the extra money gives.
- **Time**: Trivago needs about eight seconds for a city and dates it was not asked about lately,
  and one or two for each later question. So when the dates are fixed, the stays are asked about
  together with the flights, and a guess at a low price together with the first question. An exact
  search takes 9–14 seconds. Connections to Kiwi and Trivago stay open between questions.
- **Trips** compare sums: the cheapest flight can force a more expensive stay.
- **Routes**: the rides are chosen by price plus time: an hour on the way costs 10 PLN a person in the
  cheapest variant, 40 in the sensible one and 90 in the comfortable one. A night in a cabin saves a
  hotel and counts in its favour, a night in a bus seat counts against it. A ride without a price is
  compared by a guess nobody sees, and variants that leave out different rides are not compared by
  their sums. A car is proposed only when the user wants to drive. A route takes 25–35 seconds.
- **Savings** compare like with like: the trip as it is now is priced again by the same rough
  measure as every change, the cheapest good flight plus stays rated 8.0 or more. One question to
  Kiwi covers half a year of dates and another one all airports within 350 km of home, so a trip to
  one city takes about four questions and 15 seconds with the usual search, a route about 14 and half
  a minute. A change has to save at least 100 PLN and 3%, and another airport more than the way there
  costs. Google is never asked, so this uses nothing from the SerpApi limit. A change that no source
  could price is named as unknown, not as one that saves nothing.
- **Changes between flights**: when a low-cost airline is one of two on the way, the card warns that
  these are separate tickets, so nobody answers for a missed flight (`own_changes` in
  `app/agent/compare.py`). No source says it. Two different airlines sold by Kiwi get a softer
  "check if it is one ticket".
- **Tours**: [Viator](https://www.viator.com) has trips from an hour long, TourRadar only from two
  days. Neither needs a key, and only their reading tools are used. Prices are "from": Viator has no
  prices for single dates and TourRadar has. TourRadar does not know PLN, so its euros are changed
  at the rate of the Polish central bank. Answers are remembered for an hour. When a source fails,
  only its tours are missing. For a private tour nobody says if the price is for one person or for
  the group, so the card warns about it and code counts the higher sum.
- **Not included yet**: the ride from the airport, city tax and meals.

"Cheapest" means the lowest price in the sources checked at the time in `checked_at`.

## Work on the code

You need [uv](https://docs.astral.sh/uv/).

```bash
docker compose up -d db
cd backend
uv sync                                    # the PDF also needs Pango, see backend/Dockerfile
uv run alembic upgrade head
LOCAL_WITHOUT_LOGIN=true uv run uvicorn app.main:app --reload
```

```bash
uv run pytest                              # no internet, no paid model, its own database
uv run ruff check . && uv run ruff format .
uv run python -m scripts.check_routes      # ten real searches with live prices
uv run python -m scripts.check_sources     # one question to every free source: which ones broke
uv run python -m evals.run                 # test talks with the real model, up to 0.10 USD
```

GitHub runs the same checks for every pull request and for `main`: pytest and ruff for the backend,
ESLint, `tsc` and a full build for the website (`npm run lint`, `npm run typecheck`,
`npm run build`). They are in [`.github/workflows/ci.yml`](.github/workflows/ci.yml).

**Test talks.** `evals/` holds eight fixed conversations with the real model about invented offers
and checks facts: the order of tools, the trip note, amounts that no tool gave, claims about the
budget. Only the offers are invented (`evals/world.py`); comparing, routes and savings are the real
code. The talks are saved in `evals/out/`. They have their own database.

Every morning [`sources.yml`](.github/workflows/sources.yml) asks each free source one question. A
red run in Actions means that a source is down or changed its format, and its page says which one.
SerpApi is not asked, because its questions are counted.

| Path in `backend/` | Role |
| --- | --- |
| `app/agent/graph.py` | Puts the agent together: model, tools, limits, memory |
| `app/agent/tools.py` | Trip note, search and cards |
| `app/agent/idea_tools.py`, `explorer.py` | Destinations with rough prices |
| `app/agent/route_tools.py`, `route_finder.py` | Routes: ideas with rough prices, then exact offers |
| `app/agent/settled.py` | What the user has to choose before exact offers are searched |
| `app/agent/route.py`, `route_plan.py` | Which ride and stay to take, in what order, and the days |
| `app/agent/savings.py`, `savings_tools.py` | What would make a trip over the budget cheaper |
| `app/agent/tour_tools.py`, `tour_card.py` | Tours: search, cards, adding and removing |
| `app/agent/plan_tools.py` | Matches, the chosen variant and the plan of the days |
| `app/agent/finder.py` | Searches for a trip note and builds the three variants |
| `app/agent/guard.py`, `costs.py` | Limits, asking again after a failure, prices of the models |
| `app/search/engine.py` | Asks the sources, compares, sorts |
| `app/search/rides.py` | Asks the sources of rides between two towns and puts them in order |
| `app/search/roads.py`, `towns.py` | The way by car: time, fuel, tolls, and towns for a night on it |
| `app/search/tours.py` | Asks the sources of tours and keeps the ones that start in the city |
| `app/search/airlines.py` | Links to Ryanair and Wizz Air |
| `app/search/providers/` | One file per source, so each can be replaced |
| `app/search/schemas.py` | What a question and an offer look like |
| `app/api/` | Web addresses of the API |
| `app/pdf/` | Template, style, fonts and code of the PDF |
| `app/auth.py` | Who is asking and whether they are invited |
| `app/models.py`, `migrations/` | Database tables and their changes |

The website is described in [`frontend/README.md`](frontend/README.md).
