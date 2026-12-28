# Coala: website

Next.js with TypeScript and Tailwind. How to run the whole app is in the [main README](../README.md).

| Path | Role |
| --- | --- |
| `app/page.tsx` | The only page: the chat, or the login screen |
| `components/chat.tsx` | The conversation on the left, the trip on the right; a phone shows one of them |
| `components/trip-panel.tsx` | The trip: its photo, the steps of planning and the cards of one step |
| `components/trip-list.tsx` | Saved trips: the nearest one on a photo as wide as the window, the others on a grey sheet under it |
| `app/globals.css` | Colours, sizes of text, glass and the shade under text on a photo |
| `lib/cards.ts` | The steps of planning and which cards belong to them |
| `lib/route.ts` | Words and prices of the rides on a trip through several places |
| `lib/use-photo.ts` | The photo of a place, asked for once |
| `lib/start-photos.ts` | Twelve photos of the start screen, files in `public/start/` |
| `lib/use-chat.ts` | What the screen knows and how it changes while an answer arrives |
| `lib/api.ts`, `lib/server.ts` | Talks to the server and waits until it wakes up |
| `lib/auth.ts`, `lib/use-login.ts` | Google login through Supabase and who is logged in |

Rules of the look: photos are always sharp and never blurred, glass is only for small controls on a
photo, one yellow button on a screen, the selected thing has a black frame. On a computer the yellow button
is in sight without scrolling, even in a window of 1366×625: under a long card it sticks to the edge.
No screen is a white page with a few things on it: a photo takes the room that a short list leaves, and
one or two cards are wider than three. Text on a photo stands on `shade`, a name on it on `glass-dark`.

```bash
npm run lint
npm run typecheck
```
