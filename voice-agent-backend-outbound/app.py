"""Outbound Voice Agent — FastAPI application entrypoint.

Run locally:
    uvicorn app:app --host 0.0.0.0 --port 10000 --reload

This service is COMPLETELY SEPARATE from the inbound system.
"""

import contextlib
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api import agents, calls, campaigns, contacts, phone_numbers, twilio_webhook
from config import settings
from websocket import register_media_routes
from workers import worker_manager

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("outbound.app")


@contextlib.asynccontextmanager
async def lifespan(_app: FastAPI):
    problems = settings.validate()
    for problem in problems:
        log.warning("CONFIG: %s", problem)

    # Tables are created by running database/migrations.sql in the Supabase SQL
    # editor (PostgREST has no DDL). Nothing to provision at boot.
    log.info("Outbound voice agent starting with model: %s", settings.GEMINI_MODEL)
    yield
    log.info("Shutting down — stopping campaign workers")
    await worker_manager.shutdown()


app = FastAPI(
    title="Outbound Voice Agent Backend",
    version="1.0.0",
    lifespan=lifespan,
    redirect_slashes=False,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# REST routers
app.include_router(agents.router)
app.include_router(phone_numbers.router)
app.include_router(campaigns.router)
app.include_router(contacts.router)
app.include_router(calls.router)
app.include_router(twilio_webhook.router)

# Twilio media-stream WebSocket
register_media_routes(app)


@app.get("/")
async def root() -> dict:
    return {"ok": True, "service": "outbound-voice-agent", "model": settings.GEMINI_MODEL}


@app.get("/healthz")
async def healthz() -> dict:
    return {"status": "ok"}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app:app", host="0.0.0.0", port=settings.PORT, reload=False)
