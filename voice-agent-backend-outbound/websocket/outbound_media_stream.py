"""Twilio <-> Gemini Live media bridge for OUTBOUND calls.

Differences from the inbound bridge:
- The agent dials, so it must open the conversation (trigger_initial_greeting).
- Agent persona/voice is loaded per call from the campaign's agent record.
- On call end, the transcript is handed to `finalize_call` for lead extraction.

The audio path (μ-law<->PCM, resampling, mark/clear) is identical to the proven
inbound implementation.
"""

import asyncio
import base64
import contextlib
import json
import logging
from datetime import datetime, timezone

import websockets
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from config import settings
from database.connection import session_scope
from repositories import AgentRepository, CampaignRepository, ContactRepository
from services import call_logging_service
from services.gemini_outbound_service import (
    build_setup_message,
    build_system_prompt,
    gemini_pcm_to_twilio_payload,
    twilio_payload_to_gemini_pcm,
)

log = logging.getLogger("outbound.media")

router = APIRouter()


def _load_call_context(call_id: str) -> dict | None:
    """Resolve contact -> campaign -> agent and return a detached snapshot."""
    with session_scope() as db:
        contact = ContactRepository.get(db, call_id)
        if not contact:
            return None
        campaign = CampaignRepository.get(db, contact.campaign_id)
        if not campaign:
            return None
        agent = AgentRepository.get(db, campaign.outbound_agent_id)
        if not agent:
            return None
        return {
            "contact_name": contact.name,
            "system_prompt": build_system_prompt(agent, contact.name),
            "voice_name": agent.voice_name,
        }


class OutboundMediaBridge:
    def __init__(self, twilio_ws: WebSocket, call_id: str, ctx: dict):
        self.twilio_ws = twilio_ws
        self.call_id = call_id
        self.system_prompt = ctx["system_prompt"]
        self.voice_name = ctx["voice_name"]
        self.contact_name = ctx["contact_name"]

        self.gemini_ws: websockets.WebSocketClientProtocol | None = None
        self.stream_sid: str | None = None
        self.call_sid: str | None = None
        self.running = True
        self.gemini_ready = asyncio.Event()
        self.incoming_audio_queue: asyncio.Queue[bytes | None] = asyncio.Queue(maxsize=100)
        self.mark_counter = 0
        self.session_handle: str | None = None

        self.conversation: list[dict[str, str]] = []
        self.call_start_time = datetime.now(timezone.utc)
        self._ai_buf = ""
        self._finalized = False

    # ── Gemini setup ─────────────────────────────────────────────────────────
    async def connect_gemini(self) -> None:
        uri = f"{settings.GEMINI_WS_ENDPOINT}?key={settings.GEMINI_API_KEY}"
        self.gemini_ws = await websockets.connect(
            uri,
            max_size=10 * 1024 * 1024,
            ping_interval=20,
            ping_timeout=10,
            close_timeout=5,
        )
        setup = build_setup_message(self.system_prompt, self.voice_name, self.session_handle)
        await self.gemini_ws.send(json.dumps(setup))
        log.info("Gemini setup sent for call_id=%s", self.call_id)

    async def trigger_initial_greeting(self) -> None:
        """Outbound: the agent speaks first."""
        if not self.gemini_ws:
            return
        name = self.contact_name or "the person"
        await self.gemini_ws.send(
            json.dumps(
                {
                    "realtimeInput": {
                        "text": (
                            f"The outbound call has connected to {name}. "
                            f"Greet them now and begin the conversation."
                        )
                    }
                }
            )
        )

    # ── Twilio out ───────────────────────────────────────────────────────────
    async def send_twilio_clear(self) -> None:
        if self.stream_sid:
            await self.twilio_ws.send_json({"event": "clear", "streamSid": self.stream_sid})

    async def send_twilio_audio(self, payload_b64: str) -> None:
        if not self.stream_sid:
            return
        await self.twilio_ws.send_json(
            {"event": "media", "streamSid": self.stream_sid, "media": {"payload": payload_b64}}
        )
        self.mark_counter += 1
        await self.twilio_ws.send_json(
            {
                "event": "mark",
                "streamSid": self.stream_sid,
                "mark": {"name": f"chunk-{self.mark_counter}"},
            }
        )

    # ── Twilio in ────────────────────────────────────────────────────────────
    async def twilio_to_bridge(self) -> None:
        try:
            while self.running:
                msg = json.loads(await self.twilio_ws.receive_text())
                event = msg.get("event")

                if event == "start":
                    start = msg.get("start", {})
                    self.stream_sid = msg.get("streamSid") or start.get("streamSid")
                    self.call_sid = start.get("callSid")
                    log.info("Outbound stream started sid=%s call_sid=%s", self.stream_sid, self.call_sid)
                elif event == "media":
                    payload_b64 = msg.get("media", {}).get("payload")
                    if payload_b64:
                        pcm_16k = twilio_payload_to_gemini_pcm(payload_b64)
                        with contextlib.suppress(asyncio.QueueFull):
                            self.incoming_audio_queue.put_nowait(pcm_16k)
                elif event == "stop":
                    log.info("Twilio stream stopped for call_id=%s", self.call_id)
                    break
        except WebSocketDisconnect:
            log.info("Twilio WS disconnected for call_id=%s", self.call_id)
        finally:
            self.running = False
            with contextlib.suppress(asyncio.QueueFull):
                self.incoming_audio_queue.put_nowait(None)

    async def pump_audio_to_gemini(self) -> None:
        await self.gemini_ready.wait()
        while self.running and self.gemini_ws:
            chunk = await self.incoming_audio_queue.get()
            if chunk is None:
                break
            try:
                audio_b64 = base64.b64encode(chunk).decode("ascii")
                await self.gemini_ws.send(
                    json.dumps(
                        {
                            "realtimeInput": {
                                "audio": {"mimeType": "audio/pcm;rate=16000", "data": audio_b64}
                            }
                        }
                    )
                )
            except websockets.ConnectionClosed:
                break

    # ── Gemini in ────────────────────────────────────────────────────────────
    async def gemini_to_twilio(self) -> None:
        if not self.gemini_ws:
            return
        try:
            async for raw in self.gemini_ws:
                msg = json.loads(raw)

                if "setupComplete" in msg:
                    log.info("Gemini ready for call_id=%s", self.call_id)
                    self.gemini_ready.set()
                    await self.trigger_initial_greeting()
                    continue

                if "serverContent" in msg:
                    sc = msg["serverContent"]

                    if sc.get("interrupted"):
                        await self.send_twilio_clear()
                        self._ai_buf = ""
                        continue

                    model_turn = sc.get("modelTurn")
                    if model_turn and model_turn.get("parts"):
                        for part in model_turn["parts"]:
                            if "inlineData" in part:
                                pcm_24k = base64.b64decode(part["inlineData"]["data"])
                                await self.send_twilio_audio(gemini_pcm_to_twilio_payload(pcm_24k))

                    if "inputTranscription" in sc:
                        text = sc["inputTranscription"].get("text", "").strip()
                        if text:
                            self.conversation.append({"speaker": "user", "text": text})

                    if "outputTranscription" in sc:
                        self._ai_buf += sc["outputTranscription"].get("text", "")

                    if sc.get("turnComplete"):
                        sentence = self._ai_buf.strip()
                        self._ai_buf = ""
                        if sentence:
                            self.conversation.append({"speaker": "ai", "text": sentence})

                if "sessionResumptionUpdate" in msg:
                    update = msg["sessionResumptionUpdate"]
                    if update.get("resumable"):
                        self.session_handle = update["newHandle"]

                if "goAway" in msg:
                    log.warning("Gemini goAway: %s", msg["goAway"].get("timeLeft"))
        except websockets.ConnectionClosed as exc:
            log.info("Gemini closed for call_id=%s: %s", self.call_id, exc.code)
        finally:
            self.running = False
            with contextlib.suppress(asyncio.QueueFull):
                self.incoming_audio_queue.put_nowait(None)

    # ── Lifecycle ────────────────────────────────────────────────────────────
    def _build_transcript(self) -> str:
        if self._ai_buf.strip():
            self.conversation.append({"speaker": "ai", "text": self._ai_buf.strip()})
            self._ai_buf = ""
        return "\n".join(
            f"{'User' if e['speaker'] == 'user' else 'Agent'}: {e['text']}"
            for e in self.conversation
        )

    async def finalize(self) -> None:
        """Persist transcript + run lead extraction. Safe to call multiple times."""
        if self._finalized:
            return
        self._finalized = True
        if not self.call_sid:
            log.warning("No call_sid for call_id=%s — cannot finalize", self.call_id)
            return
        transcript = self._build_transcript()
        duration = int((datetime.now(timezone.utc) - self.call_start_time).total_seconds())
        await asyncio.to_thread(
            call_logging_service.finalize_call, self.call_sid, transcript, duration, "completed"
        )

    async def close(self) -> None:
        self.running = False
        with contextlib.suppress(asyncio.QueueFull):
            self.incoming_audio_queue.put_nowait(None)
        if self.gemini_ws:
            with contextlib.suppress(Exception):
                await self.gemini_ws.send(json.dumps({"realtimeInput": {"audioStreamEnd": True}}))
            with contextlib.suppress(Exception):
                await self.gemini_ws.close()
        with contextlib.suppress(Exception):
            await self.twilio_ws.close()

    async def run(self) -> None:
        await self.connect_gemini()
        tasks = [
            asyncio.create_task(self.twilio_to_bridge()),
            asyncio.create_task(self.pump_audio_to_gemini()),
            asyncio.create_task(self.gemini_to_twilio()),
        ]
        _, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        self.running = False
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        await self.finalize()
        await self.close()


@router.websocket("/ws/outbound-media/{call_id}")
async def outbound_media_stream(websocket: WebSocket, call_id: str) -> None:
    await websocket.accept()
    ctx = await asyncio.to_thread(_load_call_context, call_id)
    if not ctx:
        log.error("No call context for call_id=%s — closing media stream", call_id)
        await websocket.close(code=1008)
        return

    bridge = OutboundMediaBridge(websocket, call_id, ctx)
    try:
        await bridge.run()
    except Exception:
        log.exception("Media bridge error for call_id=%s", call_id)
    finally:
        await bridge.finalize()
        await bridge.close()


def register_media_routes(app) -> None:
    app.include_router(router)
