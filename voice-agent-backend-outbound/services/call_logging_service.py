"""Persist call lifecycle + post-call lead extraction.

Called by the WebSocket media-stream handler (when a call ends) and by the
Twilio status webhook (status transitions). Each function manages its own
transaction via session_scope so it is safe to invoke from any async context
through asyncio.to_thread.
"""

import logging
from datetime import datetime, timezone

from database.connection import session_scope
from repositories import (
    CallLogRepository,
    CampaignRepository,
    ContactRepository,
    LeadOutcomeRepository,
)
from services.lead_extraction_service import extract_lead

log = logging.getLogger("outbound.call_logging")


def create_call_log(
    campaign_id, contact_id, phone_number: str, twilio_call_sid: str
) -> str:
    """Create the initial call-log row when a call is placed. Returns its id."""
    with session_scope() as db:
        log_row = CallLogRepository.create(
            db,
            campaign_id=campaign_id,
            contact_id=contact_id,
            phone_number=phone_number,
            twilio_call_sid=twilio_call_sid,
            call_status="initiated",
            started_at=datetime.now(timezone.utc),
        )
        return str(log_row.id)


def update_call_status(twilio_call_sid: str, status: str) -> None:
    """Update call_status from a Twilio status callback. Best-effort."""
    with session_scope() as db:
        row = CallLogRepository.get_by_call_sid(db, twilio_call_sid)
        if not row:
            log.warning("Status callback for unknown call_sid=%s", twilio_call_sid)
            return
        fields: dict = {"call_status": status}
        now = datetime.now(timezone.utc)
        if status == "answered" and not row.answered_at:
            fields["answered_at"] = now
        if status in ("completed", "busy", "no-answer", "failed", "canceled"):
            fields["ended_at"] = now
        CallLogRepository.update(db, row, **fields)


def mark_call_unconnected(twilio_call_sid: str, twilio_status: str) -> None:
    """Reconcile a call that never connected to the media stream (busy / no-answer
    / failed / canceled). Sets the contact's status and bumps the campaign counter.
    The worker calls this; answered calls are handled by `finalize_call` instead."""
    with session_scope() as db:
        row = CallLogRepository.get_by_call_sid(db, twilio_call_sid)
        if not row:
            return
        CallLogRepository.update(
            db,
            row,
            call_status=twilio_status,
            ended_at=row.ended_at or datetime.now(timezone.utc),
        )
        if row.contact_id:
            ContactRepository.set_status(db, row.contact_id, twilio_status.replace("-", "_"))
        CampaignRepository.increment_completed(db, row.campaign_id)
    log.info("Call %s ended without connecting: %s", twilio_call_sid, twilio_status)


def finalize_call(
    twilio_call_sid: str,
    transcript: str,
    duration_seconds: int,
    final_status: str = "completed",
) -> None:
    """Called when the media stream closes: store transcript, run lead
    extraction, update contact + campaign counters. Best-effort, never raises."""
    try:
        lead = extract_lead(transcript)
    except Exception as exc:  # extraction must never break logging
        log.error("Lead extraction crashed: %s", exc)
        lead = {}

    with session_scope() as db:
        row = CallLogRepository.get_by_call_sid(db, twilio_call_sid)
        if not row:
            log.warning("finalize_call: unknown call_sid=%s", twilio_call_sid)
            return

        ended = datetime.now(timezone.utc)
        CallLogRepository.update(
            db,
            row,
            call_status=final_status,
            ended_at=row.ended_at or ended,
            duration_seconds=duration_seconds,
            transcript=transcript,
            summary=lead.get("summary"),
        )

        if lead:
            LeadOutcomeRepository.create(
                db,
                outbound_call_log_id=row.id,
                qualified=lead.get("qualified"),
                lead_score=lead.get("lead_score"),
                interest_level=lead.get("interest_level"),
                budget=lead.get("budget"),
                preferred_brand=lead.get("preferred_brand"),
                appointment_requested=lead.get("appointment_requested"),
                followup_required=lead.get("followup_required"),
                extracted_json=lead,
            )

        if row.contact_id:
            ContactRepository.set_status(db, row.contact_id, "completed")
        CampaignRepository.increment_completed(db, row.campaign_id)

    log.info("Finalized call_sid=%s duration=%ds qualified=%s",
             twilio_call_sid, duration_seconds, lead.get("qualified"))
