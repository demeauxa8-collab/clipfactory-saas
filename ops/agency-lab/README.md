# Agency lab

A clickable prototype of the agency screens: to-do list, launch, triage, sending, and the
client's page behind the link. No server, no account, no database: the data is invented and
every action stays in the browser that made it.

```bash
node ops/agency-lab/media.mjs     # once: builds the fictional clips (ffmpeg with libass)
cd apps/web && npm run dev        # then open http://localhost:3000/lab
```

`/lab` lists every state. Two tabs share the same data: answer on the client's page in one,
the to-do list of the other changes.

- **Screens** live in `apps/web/components/agency`. They read and write through one
  `Agency` object (`context.tsx`); its comments name the API route behind each action.
- **The lab** lives in `apps/web/app/lab` and only feeds that object. Its files end in
  `.lab.tsx`, an extension that `next.config.ts` knows in development only: a production
  build has no `/lab` route.
- **Words** are all in `copy.ts`, in French. They move to `lib/i18n/messages` when the
  screens are wired to the API.
- **Pictures** come from the licensed photos in `apps/web/public/media/podcast`. The built
  clips go to `ops/agency-lab/out`, which git ignores.
