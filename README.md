# Greeny — Holiday Home Decorator

AI-powered holiday decoration visualizer: upload a photo of your home, pick a
theme, choose decorations, and get a photorealistic AI-edited preview
(Replicate's FLUX.1 Kontext) plus an instant quote and booking flow.

## What's included

- **Frontend** — `templates/index.html`, a single-file app (no build step)
- **Backend** — `app.py`, a Flask server with:
  - Server-side storage of your Replicate/Anthropic API keys (SQLite,
    `greeny.db`, created automatically)
  - `POST /api/edit` — calls Replicate's `flux-kontext-pro` model to paint
    decorations onto the uploaded photo
  - `POST /api/refine-prompt` / `POST /api/analyse` — optional Claude calls
    for chat-based refinement and photo analysis (falls back to simple
    logic if no Anthropic key is set)
  - `POST /api/quote` — generates a line-item quote
  - `POST /api/submit` — saves a booking
  - `POST /api/customers/lookup`, `POST /api/calendar/check-conflict` —
    returning-customer prefill and double-booking warnings

**Not included** (explicitly out of scope for this build): Stripe deposit
payments, automated vendor/contractor email outreach, PDF generation, and
the `/admin` panel referenced in the original UI. Those buttons/sections
were removed from the frontend rather than left as dead links.

## Setup

1. **Install Python 3.10+**, then from this folder:

   ```bash
   python -m venv venv
   venv\Scripts\pip install -r requirements.txt      # Windows
   # source venv/bin/activate && pip install -r requirements.txt   # macOS/Linux
   ```

2. **Run it:**

   ```bash
   venv\Scripts\python app.py      # Windows
   # venv/bin/python app.py        # macOS/Linux
   ```

   The console prints your server URL and a one-time **admin token** — copy
   it, you'll need it in step 4.

3. Open **http://127.0.0.1:5000** in a browser.

4. Click **⚙️ Settings** and add:
   - **Replicate API token** (required) — get one free at
     [replicate.com](https://replicate.com) → Account → API Tokens. Each
     photo edit costs roughly $0.04.
   - **Anthropic API key** (optional) — get one at
     [console.anthropic.com](https://console.anthropic.com). Without it,
     chat refinement and photo analysis use simple built-in fallbacks
     instead of Claude.
   - **Admin token** — paste the token printed in your terminal. This is
     required to save keys; it stops anyone else who can reach the server
     from silently swapping in their own API keys at your expense.

That's it — upload a photo and try the flow.

## Security notes

- The server binds to **127.0.0.1 (localhost only) by default** — it is not
  reachable from other devices unless you explicitly change `HOST` (see
  below) or put it behind a reverse proxy.
- `POST /api/keys` requires the admin token (`.admin_token`, generated on
  first run — don't commit this file). If `REPLICATE_API_TOKEN` /
  `ANTHROPIC_API_KEY` are set as environment variables, they take priority
  over anything saved through the Settings UI, and the UI shows them as
  locked (can't be silently overridden by whoever can reach the server).
- All API endpoints are rate-limited. By default this is in-memory (fine
  for one process on your own machine) — set `REDIS_URL` to move it to
  Redis, which is required once you're running more than one worker
  process (see Dockerfile — it runs 2 by default).
- Uploaded photos are capped at ~10MB; all user text fields are length- and
  format-validated server-side.
- API keys are never sent to the browser — only booleans indicating whether
  they're set.
- Security headers (CSP, X-Frame-Options, nosniff, HSTS-when-HTTPS) are
  applied to every response.
- Errors return a friendly page/JSON message, never a stack trace, and are
  logged server-side instead.

## Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `HOST` | `127.0.0.1` | Change to `0.0.0.0` to accept connections from other devices (the Dockerfile does this for you) |
| `PORT` | `5000` | Server port (`8080` in the Docker image — PaaS platforms inject their own) |
| `FLASK_DEBUG` | `1` | Set to `0` in any environment other than your own machine — the Docker image does this for you |
| `REPLICATE_API_TOKEN` | unset | Set this in production instead of using the Settings UI — it survives redeploys without needing a persistent volume. See replicate.com → Account → API Tokens. |
| `ANTHROPIC_API_KEY` | unset | Same idea, optional, for chat refinement/photo analysis. |
| `MAX_DAILY_EDITS` | `200` | Site-wide daily cap on paid AI photo edits (~$0.04 each on Replicate) — protects you from a traffic spike or abuse running up an unbounded bill. Set to `0` to disable. Current usage is shown in ⚙️ Settings. |
| `REDIS_URL` | unset (in-memory) | Backs the rate limiter with Redis — required once you run more than one worker process. |
| `DB_PATH` | `./greeny.db` | Where booking data lives. **Point this at a persistent volume in production** (see below) or bookings vanish on every redeploy. |
| `ADMIN_TOKEN_PATH` | `./.admin_token` | Same persistence concern as `DB_PATH` — less critical once keys are env-var-based, but still worth persisting. |
| `GA_MEASUREMENT_ID` | unset | Google Analytics 4 measurement ID (e.g. `G-XXXXXXX`). **Analytics is off by default** — no tracking script loads, and no CSP exception for it exists, unless you set this. Update the App Privacy answers in App Store Connect if you turn this on (see `docs/ios-app-store.md`), and the Privacy Policy page will reflect it automatically. |

## Deploying to production (Render / Railway / Fly.io)

This repo includes a `Dockerfile` that works on any of these — they all
build from a `Dockerfile` automatically when you point them at the repo.

1. **Push this repo to GitHub** (already done if you're reading this from
   the repo).
2. **Create a new service** on your platform of choice, pointed at the
   repo. It will detect the `Dockerfile` and build from it — no extra
   config needed for the build step itself.
3. **Attach a persistent volume/disk** and mount it somewhere like `/data`.
   All three platforms support this (Render: "Disks", Railway: "Volumes",
   Fly: `fly volumes create`). Without this, your SQLite database — and
   every booking in it — is wiped on every redeploy.
4. **Set environment variables** on the platform:
   - `REPLICATE_API_TOKEN` — your real token
   - `ANTHROPIC_API_KEY` — optional
   - `DB_PATH=/data/greeny.db`
   - `ADMIN_TOKEN_PATH=/data/.admin_token`
   - `REDIS_URL` — if you add a managed Redis addon (recommended once you
     have real traffic; the Dockerfile runs 2 gunicorn workers, and
     in-memory rate limiting doesn't work correctly across workers)
   - `GA_MEASUREMENT_ID` — optional
5. **HTTPS** — Render, Railway, and Fly all provision a TLS certificate for
   you automatically on their default `*.onrender.com` / `*.up.railway.app`
   / `*.fly.dev` domain, and via Let's Encrypt if you add a custom domain.
   You don't need to configure this yourself.
6. **Before going live**, fill in the placeholder content in
   `templates/legal.html` (Privacy Policy / Terms of Service) — right now
   it's a clearly-marked draft, not something to actually rely on. Set your
   business email via the Settings UI so those pages show real contact
   info instead of a placeholder.
7. Once deployed, visit `https://your-app-url/healthz` — it should return
   `{"status": "ok"}`. That's the endpoint to point any uptime monitor at.

**Local Docker test** (optional, before deploying): `docker build -t greeny . && docker run -p 8080:8080 -e REPLICATE_API_TOKEN=your_token greeny`, then open http://127.0.0.1:8080.

## Marketing content

See [`docs/marketing-content.md`](docs/marketing-content.md) for a ready-to-use
two-week social posting calendar and ad copy variants — written for you to
post once you've created the actual accounts (I can't do that part; see
the note at the top of that file).

## iOS App Store

See [`docs/ios-app-store.md`](docs/ios-app-store.md) for the full
readiness checklist — Capacitor wrapping steps, Apple Developer Program
enrollment, App Store Connect setup, and common rejection reasons. Building
and submitting the app requires a Mac running Xcode; that part can't be
done from this machine.
