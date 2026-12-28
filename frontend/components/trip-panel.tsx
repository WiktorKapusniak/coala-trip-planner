"use client";

import { useState } from "react";
import { mainPlace, placeOf, samePlaces, summary } from "@/lib/brief";
import { isChoice, nameOfStage, stagesOf, titleOf } from "@/lib/cards";
import { cityOf, days, money, plural, roughMoney } from "@/lib/format";
import { nextSteps, searchAgain } from "@/lib/next-steps";
import { photoOfTheDay } from "@/lib/start-photos";
import type { Brief, ChatView, Entry, Pressed, Proposal, Stage } from "@/lib/types";
import type { useChat } from "@/lib/use-chat";
import { usePhoto } from "@/lib/use-photo";
import { Button } from "./button";
import { DayPlan } from "./day-plan";
import { DestinationList } from "./destination-list";
import { Icon } from "./icon";
import { NextSteps } from "./next-steps";
import { Photo } from "./photo";
import { ProposalCards } from "./proposal-cards";
import { RouteCards } from "./route-cards";
import { SavingsCards } from "./savings-cards";
import { CardsSkeleton } from "./skeletons";
import { StartPhoto } from "./start-photo";
import { Steps } from "./steps";
import { TourCards } from "./tour-cards";
import { PlainHeader, TripHeader } from "./trip-header";
import { TripNote } from "./trip-note";
import { TripTabs } from "./trip-tabs";

type Chat = ReturnType<typeof useChat>;

type Props = {
  chat: Chat;
  view: ChatView | null;
  cards: { making: Stage | null; stage: Stage | null };
  /** The entry with the cards to show, or -1 when they are still being made. */
  index: number;
  onPick: (stage: Stage) => void;
  onTalk: () => void;
  className: string;
};

/** The trip next to the conversation: the place, the steps of planning and the cards of one step. */
export function TripPanel({ chat, view, cards, index, onPick, onTalk, className }: Props) {
  const entries = view?.entries ?? [];
  const entry = entries[index];
  const { stage, making } = cards;
  // The note gets the place a moment after the button is pressed.
  const { pressed } = chat;
  const next = pressed && placePressed(pressed, entries);
  const place = entry?.proposal?.destination ?? next ?? view?.brief.destination ?? null;
  const about = entry?.proposal ?? view?.brief;
  const photo = usePhoto(about?.destination === place ? mainPlace(about) : place);

  if (chat.loading) return <LoadingTrip className={className} />;
  if (!stage) return <NothingYet chat={chat} className={className} />;

  const plain = isChoice(stage) || (stage === "plan" && !place);
  const tabs = (
    <TripTabs
      stages={stagesOf(entries, making)}
      current={stage}
      transport={view?.brief.transport}
      onPick={onPick}
      glass={!plain}
    />
  );
  // Cards for another place are only for reading, and so is what is written over them.
  // After a change of the note the last ones stay with it, so that it can be changed once more.
  const old =
    view &&
    entry?.proposal &&
    !isForNote(entry.proposal, view.brief) &&
    !isOutdated(chat, entry);
  const heading = {
    ...headingOf(stage, entry, place, view?.brief),
    note: view && !old && <TripNote brief={view.brief} chat={chat} />,
  };
  return (
    <main
      // A new step starts at the top.
      key={`${view?.id} ${stage} ${index}`}
      className={`flex min-w-0 flex-1 flex-col overflow-y-auto overscroll-contain pb-28 max-lg:h-full lg:p-3 lg:pb-4 ${className}`}
    >
      {plain ? (
        <PlainHeader {...heading} tabs={tabs} />
      ) : (
        <TripHeader {...heading} photo={photo} tabs={tabs} />
      )}
      <Latest chat={chat} index={index} onTalk={onTalk} />
      <div className="@container flex flex-1 flex-col px-3 pt-4 lg:px-0 lg:pt-3.5">
        {view && entry ? (
          <Cards key={index} chat={chat} view={view} entry={entry} place={place} />
        ) : (
          <CardsSkeleton stage={stage} />
        )}
      </div>
    </main>
  );
}

type CardsProps = { chat: Chat; view: ChatView; entry: Entry; place: string | null };

/** Only the newest cards of a kind can be chosen: older ones answer an older question. */
function Cards({ chat, view, entry, place }: CardsProps) {
  const { busy, pressed, send } = chat;
  const { brief, chosen, outings } = view;
  const newest = entry === view.entries.findLast((other) => other.role === entry.role);
  if (entry.ideas)
    return (
      <DestinationList
        ideas={entry.ideas}
        chosen={newest && pressed && "destination" in pressed ? pressed.destination : brief.destination}
        busy={busy}
        onChoose={
          newest
            ? (name) => send(`Wybieram kierunek: ${name}`, { destination: name })
            : undefined
        }
        onSend={newest ? send : undefined}
      />
    );
  if (entry.routes) {
    const { cards } = entry.routes;
    const saved = cards.findLast((card) => samePlaces(card.stops, brief.route));
    return (
      <RouteCards
        routes={entry.routes}
        chosen={(newest && pressed && "route" in pressed ? pressed.route : saved?.number) ?? null}
        busy={busy}
        onChoose={
          newest
            ? (card) => send(`Wybieram trasę: ${card.name}`, { route: card.number })
            : undefined
        }
      />
    );
  }
  if (entry.proposal) {
    const { label, text } = searchAgain(brief);
    const cards = (
      <ProposalCards
        trip={view.id}
        proposal={entry.proposal}
        chosen={chosen?.proposal_id === entry.proposal.id ? chosen : undefined}
        outings={outings}
        busy={busy}
        pressed={newest && pressed && "choice" in pressed ? pressed.choice : undefined}
        onChoose={
          newest && !view.search_needed ? (message, choice) => send(message, { choice }) : undefined
        }
      />
    );
    return isOutdated(chat, entry) ? (
      <>
        <div className="mb-4 flex flex-wrap items-center justify-between gap-x-6 gap-y-3 rounded-card bg-fill p-4 pl-5">
          <p className="text-pretty">Te ceny są sprzed zmiany notatki.</p>
          <Button onClick={() => send(text)} className="max-sm:w-full">
            {label}
          </Button>
        </div>
        {cards}
      </>
    ) : (
      cards
    );
  }
  if (entry.savings) {
    // Offers found after these cards are for a trip that has changed.
    const later = view.entries.slice(view.entries.indexOf(entry) + 1);
    const current = newest && !later.some((other) => other.proposal || other.routes);
    return (
      <SavingsCards
        savings={entry.savings}
        busy={busy}
        pressed={current && pressed && "saving" in pressed ? pressed.saving : null}
        onChoose={
          current ? (message, card) => send(message, { saving: card.number }) : undefined
        }
      />
    );
  }
  if (entry.tours)
    return (
      <TourCards
        cards={entry.tours.cards}
        added={[...outings.cards.map((card) => card.offer_id), brief.tour?.offer_id]}
        busy={busy}
        onPress={newest ? send : undefined}
      />
    );
  if (entry.plan)
    return (
      <DayPlan
        plan={entry.plan}
        place={place}
        trip={newest && chosen?.has_plan ? view.id : undefined}
      />
    );
  return null;
}

/** Prices from before a change of the note cannot be chosen, only checked again. */
const isOutdated = ({ view, busy }: Chat, entry: Entry | undefined) =>
  Boolean(entry?.proposal && view?.search_needed && !busy) &&
  entry === view?.entries.findLast((other) => other.proposal);

/** On a phone the conversation is not in sight, so its last words stand above the cards. */
function Latest({ chat, index, onTalk }: Pick<Props, "chat" | "index" | "onTalk">) {
  const { view, pending, draft, steps, busy, error, canRetry, retry } = chat;
  const entries = view?.entries ?? [];
  const asked = entries.findLastIndex((entry) => entry.role === "user");
  const said = pending ? [] : entries.slice(asked + 1).filter((entry) => entry.role === "assistant");
  // Older cards have nothing to do with the last words.
  const text = draft || (index < 0 || index > asked ? said.map((entry) => entry.text).join("\n\n") : "");
  // The cards have that button then.
  const asks = nextSteps(chat).length > 0 && !isOutdated(chat, entries[index]);
  if (!text && !busy && !error && !asks) return null;
  return (
    <div className="flex flex-col gap-3 px-5 pt-4 lg:hidden">
      {text && (
        <button type="button" onClick={onTalk} className="rounded-tile text-left">
          <span className="line-clamp-4 text-pretty whitespace-pre-line">{text}</span>
          <span className="sr-only">. Otwórz rozmowę</span>
        </button>
      )}
      {asks && <NextSteps chat={chat} />}
      {busy && !draft && <Steps steps={steps} className="bg-fill" />}
      {error && (
        <div role="alert" className="flex flex-col items-start gap-3 rounded-card bg-fill p-4.5">
          <p className="flex gap-2 text-small text-pretty">
            <Icon name="warning" size={18} weight={2.2} className="mt-px" /> {error}
          </p>
          {canRetry && (
            <Button plain onClick={retry}>
              Spróbuj ponownie
            </Button>
          )}
        </div>
      )}
    </div>
  );
}

/** The first town of a route or the city whose button was just pressed. */
function placePressed(pressed: Pressed, entries: Entry[]): string | null {
  if ("destination" in pressed) return pressed.destination;
  if (!("route" in pressed)) return null;
  const routes = entries.findLast((entry) => entry.routes)?.routes;
  return routes?.cards.find((card) => card.number === pressed.route)?.stops[0].city ?? null;
}

const isForNote = ({ destination, route }: Proposal, brief: Brief) =>
  destination === brief.destination && samePlaces(route, brief.route);

type Heading = { title: string; text: string };

function headingOf(
  stage: Stage,
  entry: Entry | undefined,
  place: string | null,
  brief: Brief | undefined,
): Heading {
  const known = brief ? summary(brief) : "";
  if (stage === "ideas") {
    const ideas = entry?.ideas;
    if (!ideas) return { title: "Szukam miejsc dla Ciebie", text: known };
    const { departure, back } = ideas.cards[0];
    const same = ideas.cards.every((idea) => idea.departure === departure && idea.back === back);
    const people = `Ceny orientacyjne za ${plural(ideas.people, "osobę", "osoby", "osób")}`;
    return {
      title: titleOf(entry),
      text: same ? `${people}, ${days(departure, back)}` : people,
    };
  }
  if (stage === "routes") {
    const routes = entry?.routes;
    if (!routes) return { title: "Układam trasy dla Ciebie", text: known };
    return {
      title: titleOf(entry),
      text: `Ceny orientacyjne za ${plural(routes.people, "osobę", "osoby", "osób")}`,
    };
  }
  if (stage === "savings") {
    const savings = entry?.savings;
    if (!savings) return { title: "Sprawdzam, co obniży cenę", text: known };
    const people = `za ${plural(savings.people, "osobę", "osoby", "osób")}`;
    const now = `Teraz ok. ${roughMoney(savings.total_price)} ${people}`;
    return {
      title: "Jak zbić cenę",
      text: savings.budget ? `${now}, budżet ${money(savings.budget)}` : now,
    };
  }
  // The note has no route yet when its button was just pressed.
  const city = (entry?.proposal ?? brief)?.destination === place
    ? placeOf(entry?.proposal ?? brief!)
    : place && cityOf(place);
  // The note already holds what the user wants now, not what these cards were made for.
  if (entry?.proposal && brief && !isForNote(entry.proposal, brief))
    return { title: city ?? nameOfStage("proposal", brief.transport), text: "Wcześniejsze wyszukiwanie" };
  return { title: city ?? (stage === "plan" ? "Plan dni" : "Twoja podróż"), text: known };
}

/** Wide screens only: a phone shows the conversation until there are some cards. */
function NothingYet({ chat, className }: { chat: Chat; className: string }) {
  const brief = chat.view?.brief;
  const [today] = useState(photoOfTheDay);
  const place = brief ? mainPlace(brief) : null;
  const photo = usePhoto(place);
  return (
    <main className={`min-w-0 flex-1 p-3 max-lg:hidden ${className}`}>
      <div className="relative isolate flex h-full flex-col justify-end overflow-hidden rounded-photo text-white">
        <div className="absolute inset-0 -z-10">
          {place && photo !== null ? (
            <Photo photo={photo} first sizes="75vw" />
          ) : (
            <StartPhoto photo={today} low />
          )}
        </div>
        <div className="shade px-6.5 pb-6.5 [--fade:linear-gradient(to_right,black_55%,rgb(0_0_0/0.35)_85%)]">
          <h1 className="text-title font-semibold">{(brief && placeOf(brief)) ?? "Twoja podróż"}</h1>
          <p className="mt-1.5 max-w-[34em] font-medium text-pretty">
            Tu zobaczysz miejsca, ceny i plan. Na razie ustalamy szczegóły.
          </p>
          {brief && <TripNote brief={brief} chat={chat} className="mt-5" />}
        </div>
      </div>
    </main>
  );
}

function LoadingTrip({ className }: { className: string }) {
  return (
    <main
      aria-hidden
      className={`min-w-0 flex-1 overflow-hidden max-lg:h-full lg:p-3 ${className}`}
    >
      <div className="h-[calc(12.5rem+env(safe-area-inset-top))] animate-wait bg-[#ececf0] lg:h-[clamp(9rem,20vh,14rem)] lg:rounded-photo short:h-29" />
      <div className="@container px-3 pt-4 lg:px-0 lg:pt-3.5">
        <CardsSkeleton stage="proposal" />
      </div>
    </main>
  );
}

