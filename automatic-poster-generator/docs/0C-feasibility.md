# 0C: is a Lovable front end feasible? (desk note, 20 December 2026)

Status: a short paper study only. I made no account, trial, import, upload, hosting, API call or
spend. The facts below come from a web search of the official documentation on 20 December 2026.
I read the search summaries but did **not** open and read each page line by line, so treat every
cited fact as **"check on the page before relying on it"**. Prices especially change often.

## The question
Could the poster app's screens be rebuilt in Lovable while the existing Python renderer keeps making
the pictures? Or would the renderer have to be rebuilt inside Lovable's hosted environment?

## What the documentation says (as found on 20 Dec 2026)
- Lovable hosts the app with a built-in backend (database, sign-in, storage and edge functions), and
  Supabase is an optional own-account backend.
  [Built-in backend](https://docs.lovable.dev/features/cloud) ·
  [Connect to Supabase](https://docs.lovable.dev/integrations/supabase)
- Edge functions are written by Lovable from chat. Newer apps (TanStack Start) run their server code
  as server functions inside the app.
  [Edge functions](https://docs.lovable.dev/features/edge-functions)
- Code syncs both ways with GitHub, but syncing does not deploy functions or migrations; you have to
  ask for that in chat. You can self-host or move away.
  [Git sync](https://docs.lovable.dev/integrations/git-sync-overview) ·
  [Self-hosting](https://docs.lovable.dev/tips-tricks/self-hosting) ·
  [External deployment](https://docs.lovable.dev/tips-tricks/external-deployment-hosting)
- Pricing works on credits. The search summary quoted Pro at about US$25 a month for 100 credits,
  with paid top-ups, and noted that credits are also used by backend and AI features in deployed
  apps. **Unverified: confirm on the pricing page.**
  [Credits and usage](https://docs.lovable.dev/introduction/plans-and-credits) ·
  [Subscription plans](https://docs.lovable.dev/introduction/subscription-plans)
- Supabase Edge Functions run on Deno with about 256 MB of memory and 2 s of CPU time per request.
  Native image libraries such as sharp/libvips are not supported; only WebAssembly image libraries
  work. [Limits](https://supabase.com/docs/guides/functions/limits) ·
  [Image manipulation](https://supabase.com/docs/guides/functions/examples/image-manipulation)

## How these limits apply to this app
| Criterion | Existing app | In Lovable/Supabase |
|---|---|---|
| Renderer (Pillow, fonts, logo, 40 px footer, 1080×1350) | Python, tested pixel-for-pixel | Pillow cannot run in Deno edge functions. A rewrite in WASM or canvas would have to match every layout and the R3A checks, and 2 s of CPU per request is tight for carousels. **High risk.** |
| Video (Reels) | Local ffmpeg | Not possible inside edge-function limits. It would need a separate service. |
| Files, backups, Posted bytes | Local disk + SQLite | Cloud storage. Backup and restore would need redesigning. |
| Private use, no accounts | Laptop + home Wi‑Fi | Needs sign-in and hosting. Company data would sit in the cloud. |
| Offline phone (Pyodide engine) | Works with the laptop off | Would need rebuilding. |
| Cost | £0 running cost | Monthly plan + credits, also used by backend/AI features. Exact amounts unverified. |
| Dell Latitude 5400 | Runs locally | Browser only (fine). |

## Recommendation
**Do not move the renderer.** If a Lovable front end is wanted later, the only reasonable shape is
**Lovable screens → the existing Python app kept as the renderer and source of truth**, reached
through a small authenticated API. Even that adds hosting, sign-in and a tunnel to the laptop. For a
one-person family workflow the 0B screens already cover the daily job, so I would postpone 0C until
the family trial shows a concrete gap.

## The smallest proof of concept (if ever approved; not done)
One Lovable page that lists today's batch from a read-only `GET /api/today` copy on synthetic data,
with no writes, no real data and a free plan only. Success means the list renders on a phone and
nothing else changes.

## How AI ideas would later enter Today
Any generator (an AI one included) should only produce **ideas** for `today.prepare(make_ideas)`.
Approval, IDs, the R3A checks, the family holds and the reply-word attribution stay in this app.
Add a server-side monthly spending cap, a visible usage counter, and an automatic fallback to the
existing `suggest.make_suggestions` when the cap is reached or the service fails.
