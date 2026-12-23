# Coala: website

Next.js with TypeScript and Tailwind. How to run the whole app is in the [main README](../README.md).

| Path | Role |
| --- | --- |
| `app/page.tsx` | The only page: the chat, or the login screen |
| `components/` | What you see: messages, the trip note, offer cards |
| `lib/use-chat.ts` | What the screen knows and how it changes while an answer arrives |
| `lib/api.ts` | Talks to the server |
| `lib/auth.ts`, `lib/use-login.ts` | Google login through Supabase and who is logged in |

```bash
npm run lint
npx tsc --noEmit
```
