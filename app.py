"""Greeny — Holiday Home Decorator backend.

Serves templates/index.html and implements the core flow:
upload photo -> pick theme/decorations -> AI photo edit (Replicate) ->
chat refinement (Anthropic, optional) -> quote -> booking (SQLite).
"""
import datetime
import json
import logging
import os
import random
import re
import secrets
import sqlite3
import time
import uuid
from contextlib import closing

import requests
from flask import Flask, g, jsonify, render_template, request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("greeny")

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 12 * 1024 * 1024  # 12 MB — headroom over a downsized JPEG

# In production, point this at a managed Redis instance (Render Key Value,
# Railway Redis, Upstash, etc.) — the default in-memory store does not work
# correctly across multiple gunicorn workers and resets on every restart.
limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=["200 per hour"],
    storage_uri=os.environ.get("REDIS_URL", "memory://"),
)

# Both default to a path next to this file, which works for local dev but is
# WIPED on every redeploy on most PaaS platforms. In production, set these
# to a path on a mounted persistent volume — see README "Deploying to
# production".
DB_PATH = os.environ.get(
    "DB_PATH", os.path.join(os.path.dirname(os.path.abspath(__file__)), "greeny.db")
)
ADMIN_TOKEN_PATH = os.environ.get(
    "ADMIN_TOKEN_PATH", os.path.join(os.path.dirname(os.path.abspath(__file__)), ".admin_token")
)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

REPLICATE_MODEL = "black-forest-labs/flux-kontext-pro"
REPLICATE_API_BASE = "https://api.replicate.com/v1"
ANTHROPIC_MODEL = "claude-opus-5"

# Site-wide daily cap on paid AI photo edits (~$0.04 each on Replicate), so
# a traffic spike or abuse can't run up an unbounded bill overnight. 0 or
# unset = no cap. Tune via MAX_DAILY_EDITS once you know your budget.
MAX_DAILY_EDITS = int(os.environ.get("MAX_DAILY_EDITS", "200") or "0")

BUDGET_UNIT_RANGE = {
    "economy": (60, 180),
    "standard": (150, 450),
    "premium": (400, 1200),
}
BUDGET_TIMELINE = {
    "economy": "3-5 Day Installation",
    "standard": "5-7 Day Installation",
    "premium": "7-10 Day Installation",
}
BUDGET_LABEL = {"economy": "Classic", "standard": "Signature", "premium": "Showstopper"}

ADDON_INFO = {
    "install": ("Professional Installation", "Certified crew installs everything on-site", lambda s: max(200, round(s * 0.15))),
    "removal": ("Post-Season Removal", "We take it all down and haul it away safely", lambda s: max(150, round(s * 0.08))),
    "storage": ("Year-Round Climate Storage", "Off-season storage in a climate-controlled facility", lambda s: 300),
    "photo": ("Professional Photoshoot", "Twilight photography of your finished display", lambda s: 250),
    "smart": ("Smart App Lighting Control", "App-controlled scheduling, dimming and color changes", lambda s: 450),
}


# ── Database ──────────────────────────────────────────────────────────────
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    with closing(sqlite3.connect(DB_PATH)) as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)"
        )
        db.execute(
            """CREATE TABLE IF NOT EXISTS bookings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ref TEXT,
                name TEXT, email TEXT, phone TEXT, address TEXT,
                install_date TEXT, notes TEXT,
                theme TEXT, budget TEXT,
                decos_json TEXT, addons_json TEXT,
                total REAL, design_url TEXT,
                created_at TEXT
            )"""
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS daily_usage (day TEXT PRIMARY KEY, edit_count INTEGER NOT NULL DEFAULT 0)"
        )
        db.commit()


# Runs at import time — required so the tables exist under gunicorn, which
# imports this module directly and never executes the `if __name__ ==
# "__main__"` block below. Idempotent (CREATE TABLE IF NOT EXISTS), so it's
# safe to run once per worker process.
init_db()


# ── Admin token (protects the settings/keys endpoint) ──────────────────────
def get_or_create_admin_token():
    if os.path.exists(ADMIN_TOKEN_PATH):
        with open(ADMIN_TOKEN_PATH, "r", encoding="utf-8") as f:
            token = f.read().strip()
            if token:
                return token
    token = secrets.token_urlsafe(24)
    with open(ADMIN_TOKEN_PATH, "w", encoding="utf-8") as f:
        f.write(token)
    return token


def require_admin_token():
    expected = get_or_create_admin_token()
    supplied = request.headers.get("X-Admin-Token", "")
    return secrets.compare_digest(supplied, expected)


@app.after_request
def add_security_headers(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"

    ga_enabled = bool(os.environ.get("GA_MEASUREMENT_ID"))
    script_src = "script-src 'self' 'unsafe-inline'" + (
        " https://www.googletagmanager.com" if ga_enabled else ""
    )
    connect_src = "connect-src 'self'" + (
        " https://www.google-analytics.com https://*.google-analytics.com" if ga_enabled else ""
    )
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "style-src 'self' 'unsafe-inline' fonts.googleapis.com; "
        "font-src fonts.gstatic.com; "
        "img-src 'self' data: blob: https://replicate.delivery https://*.replicate.delivery; "
        f"{script_src}; "
        f"{connect_src}"
    )
    if request.is_secure:
        resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return resp


def get_setting(key, default=None):
    row = get_db().execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(key, value):
    db = get_db()
    db.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, value),
    )
    db.commit()


# API keys resolve from environment variables first, falling back to the
# database (set via the Settings UI). In production, set REPLICATE_API_TOKEN
# / ANTHROPIC_API_KEY as platform secrets — they survive redeploys even
# without a persistent volume, unlike keys saved only through the UI.
def get_replicate_token():
    return os.environ.get("REPLICATE_API_TOKEN") or get_setting("replicate_token")


def get_anthropic_key():
    return os.environ.get("ANTHROPIC_API_KEY") or get_setting("anthropic_key")


def replicate_locked_by_env():
    return bool(os.environ.get("REPLICATE_API_TOKEN"))


def anthropic_locked_by_env():
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


# ── Daily spend cap on paid AI photo edits ─────────────────────────────────
def get_daily_edit_count():
    today = datetime.date.today().isoformat()
    row = get_db().execute(
        "SELECT edit_count FROM daily_usage WHERE day=?", (today,)
    ).fetchone()
    return row["edit_count"] if row else 0


def increment_daily_edit_count():
    today = datetime.date.today().isoformat()
    db = get_db()
    db.execute(
        "INSERT INTO daily_usage (day, edit_count) VALUES (?, 1) "
        "ON CONFLICT(day) DO UPDATE SET edit_count = edit_count + 1",
        (today,),
    )
    db.commit()


# ── Pages ─────────────────────────────────────────────────────────────────
@app.route("/")
def index():
    return render_template("index.html", ga_id=os.environ.get("GA_MEASUREMENT_ID", ""))


# ── Settings / keys ───────────────────────────────────────────────────────
@app.route("/api/keys", methods=["GET"])
def api_keys_get():
    return jsonify(
        {
            "replicate": bool(get_replicate_token()),
            "replicate_locked": replicate_locked_by_env(),
            "anthropic": bool(get_anthropic_key()),
            "anthropic_locked": anthropic_locked_by_env(),
            "owner_email": get_setting("owner_email", ""),
            "today_edit_count": get_daily_edit_count(),
            "max_daily_edits": MAX_DAILY_EDITS,
        }
    )


@app.route("/api/keys", methods=["POST"])
@limiter.limit("10 per hour")
def api_keys_post():
    if not require_admin_token():
        return jsonify({"error": "Invalid or missing admin token"}), 403
    data = request.get_json(force=True, silent=True) or {}
    if data.get("replicate"):
        if replicate_locked_by_env():
            return jsonify({"error": "Replicate token is set via server config (REPLICATE_API_TOKEN) and can't be changed here"}), 400
        set_setting("replicate_token", data["replicate"].strip()[:200])
    if data.get("anthropic"):
        if anthropic_locked_by_env():
            return jsonify({"error": "Anthropic key is set via server config (ANTHROPIC_API_KEY) and can't be changed here"}), 400
        set_setting("anthropic_key", data["anthropic"].strip()[:200])
    if "owner_email" in data:
        owner_email = (data.get("owner_email") or "").strip()[:200]
        if owner_email and not EMAIL_RE.match(owner_email):
            return jsonify({"error": "Invalid owner email"}), 400
        set_setting("owner_email", owner_email)
    return jsonify({"success": True})


# ── Replicate: AI photo edit ──────────────────────────────────────────────
def replicate_predict(token, image_data_uri, prompt):
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Prefer": "wait=60",
    }
    body = {
        "input": {
            "prompt": prompt,
            "input_image": image_data_uri,
            "output_format": "jpg",
        }
    }
    r = requests.post(
        f"{REPLICATE_API_BASE}/models/{REPLICATE_MODEL}/predictions",
        headers=headers,
        json=body,
        timeout=70,
    )
    if r.status_code not in (200, 201):
        raise RuntimeError(f"Replicate error {r.status_code}: {r.text[:300]}")
    pred = r.json()

    deadline = time.time() + 120
    while pred.get("status") not in ("succeeded", "failed", "canceled"):
        if time.time() > deadline:
            raise RuntimeError("Timed out waiting for Replicate to finish rendering")
        time.sleep(2)
        get_url = pred.get("urls", {}).get("get")
        if not get_url:
            break
        rr = requests.get(get_url, headers={"Authorization": f"Bearer {token}"}, timeout=30)
        rr.raise_for_status()
        pred = rr.json()

    if pred.get("status") != "succeeded":
        err = pred.get("error") or "Image generation failed"
        raise RuntimeError(str(err))

    output = pred.get("output")
    if isinstance(output, list):
        if not output:
            raise RuntimeError("No image returned by Replicate")
        return output[0]
    if isinstance(output, str) and output:
        return output
    raise RuntimeError("No image URL in Replicate response")


@app.route("/api/edit", methods=["POST"])
@limiter.limit("20 per hour")
def api_edit():
    data = request.get_json(force=True, silent=True) or {}
    prompt = (data.get("prompt") or "").strip()[:2000]
    image_b64 = data.get("image_b64")
    if not prompt or not image_b64:
        return jsonify({"error": "Missing prompt or image"}), 400
    if len(image_b64) > 10 * 1024 * 1024:
        return jsonify({"error": "Image too large"}), 400

    token = get_replicate_token()
    if not token:
        return jsonify({"error": "Add your Replicate API token in Settings first"}), 400

    if MAX_DAILY_EDITS and get_daily_edit_count() >= MAX_DAILY_EDITS:
        logger.warning("Daily AI edit cap (%d) reached, rejecting request", MAX_DAILY_EDITS)
        return jsonify({"error": "We've hit today's preview limit — please check back tomorrow!"}), 429

    try:
        url = replicate_predict(token, f"data:image/jpeg;base64,{image_b64}", prompt)
        increment_daily_edit_count()
        return jsonify({"url": url})
    except Exception as ex:  # noqa: BLE001 — surface any failure to the UI
        logger.exception("Replicate edit failed")
        return jsonify({"error": str(ex)}), 502


# ── Anthropic: prompt refinement + photo analysis (optional) ─────────────
def get_anthropic_client():
    key = get_anthropic_key()
    if not key:
        return None
    import anthropic

    return anthropic.Anthropic(api_key=key)


@app.route("/api/refine-prompt", methods=["POST"])
@limiter.limit("60 per hour")
def api_refine_prompt():
    data = request.get_json(force=True, silent=True) or {}
    prev_prompt = (data.get("prev_prompt") or "")[:2000]
    revision = (data.get("revision") or "").strip()[:500]

    client = get_anthropic_client()
    if client is None or not revision:
        return jsonify({"prompt": f"{prev_prompt} {revision}".strip()})

    try:
        msg = client.messages.create(
            model=ANTHROPIC_MODEL,
            max_tokens=400,
            output_config={"effort": "low"},
            messages=[
                {
                    "role": "user",
                    "content": (
                        "You refine image-editing prompts for an AI photo editor (FLUX.1 Kontext) "
                        "that adds holiday decorations to real home photos.\n\n"
                        f"Current prompt:\n{prev_prompt}\n\n"
                        f"Requested change:\n{revision}\n\n"
                        "Rewrite the prompt to incorporate the requested change while keeping "
                        "everything else the same (house structure, siding, roof, windows, doors, "
                        "trees, lawn, sky must stay unchanged). Reply with ONLY the new prompt text, "
                        "no explanation, no quotes."
                    ),
                }
            ],
        )
        text = next((b.text for b in msg.content if b.type == "text"), "").strip()
        return jsonify({"prompt": text or f"{prev_prompt} {revision}".strip()})
    except Exception:  # noqa: BLE001 — fall back rather than break the chat
        logger.warning("Anthropic refine-prompt call failed, using fallback", exc_info=True)
        return jsonify({"prompt": f"{prev_prompt} {revision}".strip()})


@app.route("/api/analyse", methods=["POST"])
@limiter.limit("30 per hour")
def api_analyse():
    data = request.get_json(force=True, silent=True) or {}
    design_url = data.get("design_url")
    decos = data.get("decos") or []

    client = get_anthropic_client()
    if client is None or not design_url:
        return jsonify({"analysis": ", ".join(decos[:6])})

    try:
        msg = client.messages.create(
            model=ANTHROPIC_MODEL,
            max_tokens=300,
            output_config={"effort": "low"},
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "image", "source": {"type": "url", "url": design_url}},
                        {
                            "type": "text",
                            "text": (
                                "List the holiday decorations visible on this house in one short "
                                "sentence (comma-separated, no intro, no markdown)."
                            ),
                        },
                    ],
                }
            ],
        )
        text = next((b.text for b in msg.content if b.type == "text"), "").strip()
        return jsonify({"analysis": text or ", ".join(decos[:6])})
    except Exception:  # noqa: BLE001
        logger.warning("Anthropic analyse call failed, using fallback", exc_info=True)
        return jsonify({"analysis": ", ".join(decos[:6])})


# ── Quote ─────────────────────────────────────────────────────────────────
@app.route("/api/quote", methods=["POST"])
@limiter.limit("60 per hour")
def api_quote():
    data = request.get_json(force=True, silent=True) or {}
    theme = (data.get("theme") or "christmas")[:50]
    decos = (data.get("decos") or [])[:50]
    addons = (data.get("addons") or [])[:20]
    budget = data.get("budget") if data.get("budget") in BUDGET_UNIT_RANGE else "standard"
    ai_analysis = (data.get("ai_analysis") or "")[:1000]

    lo, hi = BUDGET_UNIT_RANGE.get(budget, BUDGET_UNIT_RANGE["standard"])
    rnd = random.Random(hash((tuple(decos), budget)) & 0xFFFFFFFF)

    line_items = []
    subtotal = 0
    for deco in decos:
        price = rnd.randint(lo, hi)
        subtotal += price
        line_items.append(
            {
                "name": deco,
                "desc": "Premium, professionally sourced decoration",
                "qty": 1,
                "unitPrice": price,
            }
        )

    for addon_id in addons:
        info = ADDON_INFO.get(addon_id)
        if not info:
            continue
        label, desc, price_fn = info
        price = price_fn(subtotal)
        subtotal += price
        line_items.append({"name": label, "desc": desc, "qty": 1, "unitPrice": price})

    total = round(subtotal / 5) * 5
    ref = "GRN-" + uuid.uuid4().hex[:8].upper()
    today = datetime.date.today().isoformat()
    summary = ai_analysis or (
        f"A full {theme} display featuring {len(decos)} custom decorations, "
        "professionally arranged for maximum curb appeal."
    )

    return jsonify(
        {
            "ref": ref,
            "date": today,
            "summary": summary,
            "lineItems": line_items,
            "total": total,
            "totalLabel": "Total Investment",
            "warranty": "1-Year Workmanship Warranty",
            "timeline": BUDGET_TIMELINE.get(budget, BUDGET_TIMELINE["standard"]),
        }
    )


# ── Booking submission ─────────────────────────────────────────────────────
@app.route("/api/submit", methods=["POST"])
@limiter.limit("30 per hour")
def api_submit():
    data = request.get_json(force=True, silent=True) or {}
    name = (data.get("name") or "").strip()[:200]
    email = (data.get("email") or "").strip()[:200]
    address = (data.get("address") or "").strip()[:400]
    date = (data.get("date") or "").strip()[:10]
    if not name or not email or not address:
        return jsonify({"error": "Name, email and address are required"}), 400
    if not EMAIL_RE.match(email):
        return jsonify({"error": "Invalid email address"}), 400
    if date and not DATE_RE.match(date):
        return jsonify({"error": "Invalid date format"}), 400
    decos = (data.get("decos") or [])[:50]
    addons = (data.get("addons") or [])[:20]
    try:
        total = float(data.get("total") or 0)
    except (TypeError, ValueError):
        total = 0

    db = get_db()
    db.execute(
        """INSERT INTO bookings
           (ref, name, email, phone, address, install_date, notes, theme, budget,
            decos_json, addons_json, total, design_url, created_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            (data.get("ref") or "")[:50],
            name,
            email,
            (data.get("phone") or "").strip()[:50],
            address,
            date,
            (data.get("notes") or "").strip()[:2000],
            (data.get("theme") or "").strip()[:50],
            (data.get("budget") or "").strip()[:50],
            json.dumps(decos),
            json.dumps(addons),
            total,
            (data.get("design_url") or "").strip()[:2000],
            datetime.datetime.utcnow().isoformat(),
        ),
    )
    db.commit()
    return jsonify({"success": True})


# ── Returning customer lookup ──────────────────────────────────────────────
@app.route("/api/customers/lookup", methods=["POST"])
@limiter.limit("60 per hour")
def api_customer_lookup():
    data = request.get_json(force=True, silent=True) or {}
    email = (data.get("email") or "").strip().lower()[:200]
    if not email or not EMAIL_RE.match(email):
        return jsonify({"found": False})

    rows = get_db().execute(
        "SELECT * FROM bookings WHERE lower(email)=? ORDER BY created_at", (email,)
    ).fetchall()
    if not rows:
        return jsonify({"found": False})

    last = rows[-1]
    history = [
        {"date": r["created_at"], "theme": r["theme"], "total": r["total"]} for r in rows
    ]
    return jsonify(
        {
            "found": True,
            "history_count": len(rows),
            "customer": {
                "name": last["name"],
                "phone": last["phone"],
                "address": last["address"],
                "history": history,
            },
        }
    )


# ── Calendar conflict check ────────────────────────────────────────────────
@app.route("/api/calendar/check-conflict", methods=["POST"])
@limiter.limit("60 per hour")
def api_calendar_conflict():
    data = request.get_json(force=True, silent=True) or {}
    date = (data.get("date") or "").strip()[:10]
    if not date or not DATE_RE.match(date):
        return jsonify({"conflict": False})

    rows = get_db().execute(
        "SELECT name, address FROM bookings WHERE install_date=?", (date,)
    ).fetchall()
    if not rows:
        return jsonify({"conflict": False})

    return jsonify(
        {
            "conflict": True,
            "blocked": False,
            "conflicts": [{"customer": r["name"], "address": r["address"]} for r in rows],
        }
    )


# ── Vendor stubs (no admin panel in this build — always empty) ────────────
@app.route("/api/contractors")
def api_contractors():
    return jsonify([])


@app.route("/api/suppliers")
def api_suppliers():
    return jsonify([])


# ── Legal pages ──────────────────────────────────────────────────────────
@app.route("/privacy")
def privacy_page():
    return render_template(
        "legal.html",
        page="privacy",
        owner_email=get_setting("owner_email", ""),
        ga_enabled=bool(os.environ.get("GA_MEASUREMENT_ID")),
    )


@app.route("/terms")
def terms_page():
    return render_template(
        "legal.html",
        page="terms",
        owner_email=get_setting("owner_email", ""),
        ga_enabled=bool(os.environ.get("GA_MEASUREMENT_ID")),
    )


# ── Health check (for uptime monitors / PaaS load balancers) ──────────────
@app.route("/healthz")
def healthz():
    try:
        get_db().execute("SELECT 1").fetchone()
        return jsonify({"status": "ok"})
    except Exception:  # noqa: BLE001
        logger.exception("Health check failed")
        return jsonify({"status": "error"}), 503


# ── Error handlers — never leak stack traces to visitors ──────────────────
@app.errorhandler(404)
def not_found(_err):
    if request.path.startswith("/api/"):
        return jsonify({"error": "Not found"}), 404
    return render_template("error.html", code=404, message="Page not found"), 404


@app.errorhandler(500)
def server_error(err):
    logger.exception("Unhandled server error")
    if request.path.startswith("/api/"):
        return jsonify({"error": "Something went wrong on our end"}), 500
    return render_template("error.html", code=500, message="Something went wrong"), 500


@app.errorhandler(429)
def rate_limited(_err):
    if request.path.startswith("/api/"):
        return jsonify({"error": "Too many requests — please slow down"}), 429
    return render_template("error.html", code=429, message="Too many requests — please slow down"), 429


if __name__ == "__main__":
    init_db()
    token = get_or_create_admin_token()
    host = os.environ.get("HOST", "127.0.0.1")  # localhost-only by default — see README before exposing publicly
    port = int(os.environ.get("PORT", "5000"))
    debug = os.environ.get("FLASK_DEBUG", "1") == "1"
    print("=" * 64)
    print(f"Greeny running at http://{host}:{port}")
    print(f"Admin token (paste into Settings -> Server Admin Token once): {token}")
    print("=" * 64)
    app.run(debug=debug, host=host, port=port)
