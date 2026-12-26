# Coala: website

Next.js with TypeScript and Tailwind. How to run the whole app is in the [main README](../README.md).

| Path | Role |
| --- | --- |
| `app/page.tsx` | The only page: the chat, or the login screen |
| `components/` | What you see: messages, the trip note, offer cards |
| `components/scene.tsx` | Picks a drawing from `public/scenes/` by the name of the place |
| `app/globals.css` | Colours, glass and the light behind it |
| `lib/use-chat.ts` | What the screen knows and how it changes while an answer arrives |
| `lib/api.ts` | Talks to the server |
| `lib/auth.ts`, `lib/use-login.ts` | Google login through Supabase and who is logged in |

```bash
npm run lint
npm run typecheck
```
