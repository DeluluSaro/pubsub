"""Twilio voice webhook + status callback (NO auth — Twilio calls these).

`call_id` in the path is the contact id we embedded when placing the call. It is
forwarded to the media-stream WSS URL so the bridge can load the right agent.
"""

import asyncio
import logging
from urllib.parse import parse_qsl
from xml.sax.saxutils import escape

from fastapi import APIRouter, Request, Response

from config import settings
from services import call_logging_service

log = logging.getLogger("outbound.twilio_webhook")

router = APIRouter(prefix="/twilio", tags=["twilio"])


def _public_base(request: Request) -> str:
    if settings.PUBLIC_BASE_URL:
        return settings.PUBLIC_BASE_URL
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme or "https"
    host = (
        request.headers.get("x-forwarded-host")
        or request.headers.get("host")
        or request.url.netloc
    )
    return f"{proto}://{host}".rstrip("/")


def _to_ws(http_base: str) -> str:
    if http_base.startswith("https://"):
        return "wss://" + http_base[len("https://"):]
    if http_base.startswith("http://"):
        return "ws://" + http_base[len("http://"):]
    return http_base


def _build_twiml(stream_url: str) -> str:
    safe_url = escape(stream_url, {'"': "&quot;"})
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        "<Connect>"
        f'<Stream url="{safe_url}" />'
        "</Connect>"
        "</Response>"
    )


@router.api_route("/outbound/{call_id}", methods=["GET", "POST"])
async def outbound_twiml(call_id: str, request: Request) -> Response:
    """Return TwiML that connects the call to the media-stream WebSocket."""
    base = _public_base(request)
    stream_url = f"{_to_ws(base)}/ws/outbound-media/{call_id}"
    log.info("TwiML requested for call_id=%s -> %s", call_id, stream_url)
    return Response(content=_build_twiml(stream_url), media_type="application/xml")


@router.post("/outbound/{call_id}/status")
async def outbound_status(call_id: str, request: Request) -> dict:
    """Twilio status callback — records call lifecycle transitions."""
    raw = (await request.body()).decode("utf-8")
    params = dict(parse_qsl(raw, keep_blank_values=True))
    call_sid = params.get("CallSid", "")
    call_status = params.get("CallStatus", "")
    log.info("Status callback call_id=%s sid=%s status=%s", call_id, call_sid, call_status)
    if call_sid and call_status:
        await asyncio.to_thread(call_logging_service.update_call_status, call_sid, call_status)
    return {"ok": True}
