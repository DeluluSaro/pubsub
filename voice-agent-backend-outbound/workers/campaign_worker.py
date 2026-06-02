"""In-process async campaign dialer.

Responsibilities:
- Pull pending contacts for a campaign in batches.
- Dial up to MAX_CONCURRENT_CALLS at once using the campaign's bound Twilio number.
- Create a call-log row per call and poll Twilio until the call ends, freeing the
  concurrency slot so the next contact can be dialed.

It does NOT run the conversation — that happens in the WebSocket media stream once
Twilio connects the call. The worker only initiates and paces calls.

Counting contract (so each call is counted exactly once):
- Calls that connect end in Twilio status 'completed' → the media stream's
  `finalize_call` stores the transcript/lead and increments completed_calls.
- Calls that never connect (busy/no-answer/failed/canceled) → the worker calls
  `mark_call_unconnected`, which increments completed_calls.
"""

import asyncio
import logging

from config import settings
from database.connection import session_scope
from repositories import CampaignRepository, ContactRepository, PhoneNumberRepository
from services import call_logging_service, twilio_outbound_service

log = logging.getLogger("outbound.worker")

_BATCH_SIZE = 50
_POLL_INTERVAL_SECONDS = 5
_MAX_CALL_LIFETIME_SECONDS = 600  # safety cap on polling a single call


class CampaignWorkerManager:
    """Tracks one asyncio task per running campaign."""

    def __init__(self) -> None:
        self._tasks: dict[str, asyncio.Task] = {}
        self._stop_events: dict[str, asyncio.Event] = {}

    def is_running(self, campaign_id) -> bool:
        task = self._tasks.get(str(campaign_id))
        return task is not None and not task.done()

    def start(self, campaign_id) -> None:
        cid = str(campaign_id)
        if self.is_running(cid):
            log.info("Campaign %s already running", cid)
            return
        stop = asyncio.Event()
        self._stop_events[cid] = stop
        self._tasks[cid] = asyncio.create_task(self._run(cid, stop))
        log.info("Campaign worker started for %s", cid)

    def pause(self, campaign_id) -> None:
        cid = str(campaign_id)
        stop = self._stop_events.get(cid)
        if stop:
            stop.set()
        with session_scope() as db:
            CampaignRepository.set_status(db, cid, "paused")
        log.info("Campaign %s pause requested", cid)

    async def shutdown(self) -> None:
        """Signal every running campaign to stop and await the tasks."""
        for stop in self._stop_events.values():
            stop.set()
        tasks = [t for t in self._tasks.values() if not t.done()]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    # ── internals ───────────────────────────────────────────────────────────
    async def _run(self, cid: str, stop: asyncio.Event) -> None:
        try:
            # Load the campaign's bound phone number once. The Record is a plain
            # dict wrapper, so it stays usable across to_thread Twilio calls.
            with session_scope() as db:
                campaign = CampaignRepository.get(db, cid)
                if not campaign:
                    log.error("Campaign %s not found — worker aborting", cid)
                    return
                phone = PhoneNumberRepository.get(db, campaign.outbound_phone_number_id)
                if not phone:
                    log.error("Campaign %s has no phone number — aborting", cid)
                    return
                CampaignRepository.set_status(db, cid, "running")

            sem = asyncio.Semaphore(settings.MAX_CONCURRENT_CALLS)
            active: set[asyncio.Task] = set()

            while not stop.is_set():
                batch = self._claim_batch(cid)
                if not batch:
                    break  # no more pending contacts
                for contact in batch:
                    if stop.is_set():
                        break
                    await sem.acquire()
                    if stop.is_set():
                        sem.release()
                        break
                    task = asyncio.create_task(self._dial(sem, phone, cid, contact))
                    active.add(task)
                    task.add_done_callback(active.discard)

            if active:
                await asyncio.gather(*active, return_exceptions=True)

            if not stop.is_set():
                with session_scope() as db:
                    CampaignRepository.set_status(db, cid, "completed")
                log.info("Campaign %s completed", cid)
        except Exception:
            log.exception("Campaign worker %s crashed", cid)
            with session_scope() as db:
                CampaignRepository.set_status(db, cid, "failed")
        finally:
            self._tasks.pop(cid, None)
            self._stop_events.pop(cid, None)

    def _claim_batch(self, cid: str) -> list[dict]:
        """Atomically grab a batch of pending contacts and mark them 'calling'.
        Returns lightweight dicts (detached from the session)."""
        with session_scope() as db:
            pending = ContactRepository.fetch_pending(db, cid, _BATCH_SIZE)
            claimed = [
                {"id": str(c.id), "name": c.name, "phone_number": c.phone_number}
                for c in pending
            ]
            for c in pending:
                ContactRepository.set_status(db, c.id, "calling")
        return claimed

    async def _dial(self, sem: asyncio.Semaphore, phone, cid: str, contact: dict) -> None:
        """Place one call and hold the concurrency slot until it ends."""
        try:
            call_sid = await asyncio.to_thread(
                twilio_outbound_service.place_call,
                phone,
                contact["phone_number"],
                contact["id"],
            )
            await asyncio.to_thread(
                call_logging_service.create_call_log,
                cid,
                contact["id"],
                contact["phone_number"],
                call_sid,
            )
            await self._await_completion(phone, call_sid)
        except Exception as exc:
            log.error("Dial failed for contact %s: %s", contact["id"], exc)
            with session_scope() as db:
                ContactRepository.set_status(db, contact["id"], "failed")
                CampaignRepository.increment_completed(db, cid)
        finally:
            sem.release()

    async def _await_completion(self, phone, call_sid: str) -> None:
        """Poll Twilio until the call reaches a terminal state."""
        waited = 0
        while waited < _MAX_CALL_LIFETIME_SECONDS:
            await asyncio.sleep(_POLL_INTERVAL_SECONDS)
            waited += _POLL_INTERVAL_SECONDS
            status = await asyncio.to_thread(
                twilio_outbound_service.get_call_status, phone, call_sid
            )
            if status in twilio_outbound_service.TERMINAL_STATUSES:
                if status in twilio_outbound_service.UNCONNECTED_STATUSES:
                    await asyncio.to_thread(
                        call_logging_service.mark_call_unconnected, call_sid, status
                    )
                # 'completed' → media stream's finalize_call owns the counting.
                return
        log.warning("Call %s exceeded max lifetime while polling — freeing slot", call_sid)


# Singleton used by the API layer.
worker_manager = CampaignWorkerManager()
