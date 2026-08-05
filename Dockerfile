FROM python:3.12-slim

WORKDIR /app

# System deps for Pillow (used only by scripts/generate_icons.py, harmless to
# skip at runtime, but keeps `pip install` from failing if it's ever re-run
# inside the container).
RUN apt-get update && apt-get install -y --no-install-recommends \
    libjpeg62-turbo-dev zlib1g-dev \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Non-root user — don't run the app as root inside the container.
# Chown before switching user so appuser can write greeny.db / .admin_token
# at their default in-container paths. If you mount a persistent volume via
# DB_PATH/ADMIN_TOKEN_PATH (see README), make sure that volume is writable
# by this user too — some platforms need an explicit chown on the mount.
RUN useradd --create-home appuser && chown -R appuser:appuser /app
USER appuser

ENV FLASK_DEBUG=0
ENV HOST=0.0.0.0
ENV PORT=8080
EXPOSE 8080

# gunicorn binds $PORT directly (Render/Railway/Fly all inject this env var).
# 2 workers is a reasonable default for a small instance; raise it if you
# scale up. Each worker imports app.py independently, which is fine — see
# the init_db() comment in app.py for why that's safe.
CMD gunicorn --bind 0.0.0.0:${PORT} --workers 2 --timeout 120 app:app
