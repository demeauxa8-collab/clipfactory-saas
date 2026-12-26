# Local app stack

Runs the signed-in app (`/app/**`) against a disposable database, to look at every state
without a production account. Everything it stores is invented and lives in one temporary
folder.

- **Real:** PostgreSQL with all of `db/migrations` and RLS, Redis, the FastAPI app.
- **Simulated:** Supabase Auth, the subset of PostgREST the app uses, and Stripe's
  Checkout and portal URLs. A query that works here must still be checked against Supabase.

```bash
apps/api/.venv/bin/python ops/local-app/stack.py --pg-bin <folder with postgres> --media <folder of .mp4 and .jpg posters>

cd apps/web
NEXT_PUBLIC_SUPABASE_URL=http://localhost:54321 NEXT_PUBLIC_SUPABASE_ANON_KEY=local \
NEXT_PUBLIC_API_URL=http://localhost:8010 npm run dev
```

Then open `http://localhost:54321/dev/login?account=<name>&next=/app&lang=fr`. The sign-in page
works too, as the `new` account: Google answers at once, and the link of the e-mail is printed
instead of being sent.

| Account | State |
| --- | --- |
| `new`, `brief` | first sign-in, asked for a theme; campaign without a video |
| `trial-running`, `trial-ready`, `trial-failed` | free video running, delivered, failed |
| `starter` | a creator: clips to choose, kept, refused, a video running, one that failed |
| `montage` | a clip of 13 passages |
| `pro` | many campaigns, two pages of videos, a running series |
| `past-due`, `ended`, `no-credits`, `ending` | billing states |

`/dev/fault?tables=jobs,clips` makes those reads fail and `/dev/fault?delay=2` slows them
down; call `/dev/fault` to clear. Kill the pid in `api.pid` to see the API unreachable.
