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
  first run — don't commit this file).
- All API endpoints are rate-limited (in-memory; resets on restart — swap
  in Redis via `Limiter(storage_uri=...)` before deploying somewhere with
  multiple workers).
- Uploaded photos are capped at ~10MB; all user text fields are length- and
  format-validated server-side.
- API keys are never sent to the browser — only booleans indicating whether
  they're set.
- Security headers (CSP, X-Frame-Options, nosniff, HSTS-when-HTTPS) are
  applied to every response.

**Before deploying this publicly** (not just running it on your own
machine): put it behind HTTPS (e.g. a reverse proxy with a real TLS cert —
`request.is_secure` must be true for HSTS to apply), move the rate-limiter
to a shared backend (Redis), and set `FLASK_DEBUG=0` so stack traces aren't
exposed to visitors.

## Environment variables (optional)

| Variable | Default | Purpose |
|---|---|---|
| `HOST` | `127.0.0.1` | Change to `0.0.0.0` to accept connections from other devices |
| `PORT` | `5000` | Server port |
| `FLASK_DEBUG` | `1` | Set to `0` in any environment other than your own machine |
| `GA_MEASUREMENT_ID` | unset | Google Analytics 4 measurement ID (e.g. `G-XXXXXXX`). **Analytics is off by default** — no tracking script loads, and no CSP exception for it exists, unless you set this. Update the App Privacy answers in App Store Connect if you turn this on (see `docs/ios-app-store.md`). |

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
