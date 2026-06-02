FROM python:3.11-slim

# ── system deps ─────────────────────────────────────────────────────────────
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# ── python deps ─────────────────────────────────────────────────────────────
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# ── app code ─────────────────────────────────────────────────────────────────
COPY . .

# ── runtime ─────────────────────────────────────────────────────────────────
EXPOSE 10000

# Uvicorn reads PORT from env; default 10000 matches .env.example
CMD ["sh", "-c", "uvicorn app:app --host 0.0.0.0 --port ${PORT:-10000}"]
