"""Data-access layer over the Supabase REST client.

Every method takes the client as its first arg (named `db` for call-site
continuity with the previous SQLAlchemy version). Returns are wrapped in the
lightweight model Record classes so attribute access + to_dict() keep working.
"""

from database.connection import SupabaseClient
from models import (
    OutboundAgent,
    OutboundCallLog,
    OutboundCampaign,
    OutboundContact,
    OutboundLeadOutcome,
    OutboundPhoneNumber,
)

_AGENTS = "outbound_agents"
_PHONES = "outbound_phone_numbers"
_CAMPAIGNS = "outbound_campaigns"
_CONTACTS = "outbound_contacts"
_CALL_LOGS = "outbound_call_logs"
_LEADS = "outbound_lead_outcomes"


def _s(value) -> str:
    """Stringify ids/uuids for PostgREST filters."""
    return str(value)


# ── Agents ──────────────────────────────────────────────────────────────────
class AgentRepository:
    @staticmethod
    def create(db: SupabaseClient, **fields) -> OutboundAgent:
        return OutboundAgent(db.insert(_AGENTS, fields))

    @staticmethod
    def get(db: SupabaseClient, agent_id) -> OutboundAgent | None:
        row = db.select(_AGENTS, {"id": _s(agent_id)}, single=True)
        return OutboundAgent(row) if row else None

    @staticmethod
    def list_for_user(db: SupabaseClient, user_id) -> list[OutboundAgent]:
        rows = db.select(_AGENTS, {"user_id": _s(user_id)}, order="created_at.desc")
        return OutboundAgent.from_rows(rows)

    @staticmethod
    def update(db: SupabaseClient, agent: OutboundAgent, **fields) -> OutboundAgent:
        fields = {k: v for k, v in fields.items() if v is not None}
        if fields:
            updated = db.update(_AGENTS, {"id": _s(agent.id)}, fields)
            if updated:
                agent._row.update(updated[0])
        return agent


# ── Phone numbers ───────────────────────────────────────────────────────────
class PhoneNumberRepository:
    @staticmethod
    def create(db: SupabaseClient, **fields) -> OutboundPhoneNumber:
        return OutboundPhoneNumber(db.insert(_PHONES, fields))

    @staticmethod
    def get(db: SupabaseClient, number_id) -> OutboundPhoneNumber | None:
        row = db.select(_PHONES, {"id": _s(number_id)}, single=True)
        return OutboundPhoneNumber(row) if row else None

    @staticmethod
    def list_for_user(db: SupabaseClient, user_id) -> list[OutboundPhoneNumber]:
        rows = db.select(_PHONES, {"user_id": _s(user_id)}, order="created_at.desc")
        return OutboundPhoneNumber.from_rows(rows)

    @staticmethod
    def get_by_number(db: SupabaseClient, phone_number: str) -> OutboundPhoneNumber | None:
        row = db.select(_PHONES, {"phone_number": phone_number}, single=True)
        return OutboundPhoneNumber(row) if row else None

    @staticmethod
    def delete(db: SupabaseClient, number: OutboundPhoneNumber) -> None:
        db.delete(_PHONES, {"id": _s(number.id)})


# ── Campaigns ───────────────────────────────────────────────────────────────
class CampaignRepository:
    @staticmethod
    def create(db: SupabaseClient, **fields) -> OutboundCampaign:
        return OutboundCampaign(db.insert(_CAMPAIGNS, fields))

    @staticmethod
    def get(db: SupabaseClient, campaign_id) -> OutboundCampaign | None:
        row = db.select(_CAMPAIGNS, {"id": _s(campaign_id)}, single=True)
        return OutboundCampaign(row) if row else None

    @staticmethod
    def list_for_user(db: SupabaseClient, user_id) -> list[OutboundCampaign]:
        rows = db.select(_CAMPAIGNS, {"user_id": _s(user_id)}, order="created_at.desc")
        return OutboundCampaign.from_rows(rows)

    @staticmethod
    def set_status(db: SupabaseClient, campaign_id, status: str) -> None:
        db.update(_CAMPAIGNS, {"id": _s(campaign_id)}, {"status": status}, returning=False)

    @staticmethod
    def increment_completed(db: SupabaseClient, campaign_id) -> None:
        # PostgREST can't do `col = col + 1`, so read-modify-write. Fine for a
        # single in-process worker; revisit if scaling to multiple workers.
        row = db.select(_CAMPAIGNS, {"id": _s(campaign_id)}, select="completed_calls", single=True)
        current = (row or {}).get("completed_calls") or 0
        db.update(_CAMPAIGNS, {"id": _s(campaign_id)}, {"completed_calls": current + 1}, returning=False)

    @staticmethod
    def refresh_total_contacts(db: SupabaseClient, campaign_id) -> None:
        total = db.count(_CONTACTS, {"campaign_id": _s(campaign_id)})
        db.update(_CAMPAIGNS, {"id": _s(campaign_id)}, {"total_contacts": total}, returning=False)


# ── Contacts ────────────────────────────────────────────────────────────────
class ContactRepository:
    @staticmethod
    def bulk_create(db: SupabaseClient, campaign_id, rows: list[dict]) -> list[OutboundContact]:
        payload = [
            {
                "campaign_id": _s(campaign_id),
                "name": row.get("name"),
                "phone_number": row["phone_number"],
                "metadata": row.get("metadata", {}),
            }
            for row in rows
        ]
        created = db.insert_many(_CONTACTS, payload)
        return OutboundContact.from_rows(created)

    @staticmethod
    def get(db: SupabaseClient, contact_id) -> OutboundContact | None:
        row = db.select(_CONTACTS, {"id": _s(contact_id)}, single=True)
        return OutboundContact(row) if row else None

    @staticmethod
    def list_for_campaign(db: SupabaseClient, campaign_id) -> list[OutboundContact]:
        rows = db.select(_CONTACTS, {"campaign_id": _s(campaign_id)}, order="created_at.asc")
        return OutboundContact.from_rows(rows)

    @staticmethod
    def count_for_campaign(db: SupabaseClient, campaign_id) -> int:
        return db.count(_CONTACTS, {"campaign_id": _s(campaign_id)})

    @staticmethod
    def fetch_pending(db: SupabaseClient, campaign_id, limit: int) -> list[OutboundContact]:
        rows = db.select(
            _CONTACTS,
            {"campaign_id": _s(campaign_id), "status": "pending"},
            order="created_at.asc",
            limit=limit,
        )
        return OutboundContact.from_rows(rows)

    @staticmethod
    def set_status(db: SupabaseClient, contact_id, status: str) -> None:
        db.update(_CONTACTS, {"id": _s(contact_id)}, {"status": status}, returning=False)


# ── Call logs ───────────────────────────────────────────────────────────────
class CallLogRepository:
    @staticmethod
    def create(db: SupabaseClient, **fields) -> OutboundCallLog:
        return OutboundCallLog(db.insert(_CALL_LOGS, fields))

    @staticmethod
    def get(db: SupabaseClient, call_log_id) -> OutboundCallLog | None:
        row = db.select(_CALL_LOGS, {"id": _s(call_log_id)}, single=True)
        return OutboundCallLog(row) if row else None

    @staticmethod
    def get_by_call_sid(db: SupabaseClient, call_sid: str) -> OutboundCallLog | None:
        row = db.select(_CALL_LOGS, {"twilio_call_sid": call_sid}, single=True)
        return OutboundCallLog(row) if row else None

    @staticmethod
    def list_for_campaign(db: SupabaseClient, campaign_id) -> list[OutboundCallLog]:
        rows = db.select(_CALL_LOGS, {"campaign_id": _s(campaign_id)}, order="created_at.desc")
        return OutboundCallLog.from_rows(rows)

    @staticmethod
    def update(db: SupabaseClient, call_log: OutboundCallLog, **fields) -> OutboundCallLog:
        updated = db.update(_CALL_LOGS, {"id": _s(call_log.id)}, fields)
        if updated:
            call_log._row.update(updated[0])
        return call_log


# ── Lead outcomes ───────────────────────────────────────────────────────────
class LeadOutcomeRepository:
    @staticmethod
    def create(db: SupabaseClient, **fields) -> OutboundLeadOutcome:
        return OutboundLeadOutcome(db.insert(_LEADS, fields))

    @staticmethod
    def list_for_campaign(db: SupabaseClient, campaign_id) -> list[OutboundLeadOutcome]:
        # No SQL join over REST: first the campaign's call-log ids, then the
        # outcomes referencing them.
        call_logs = db.select(_CALL_LOGS, {"campaign_id": _s(campaign_id)}, select="id")
        ids = [r["id"] for r in call_logs]
        if not ids:
            return []
        rows = db.select(
            _LEADS,
            in_filters={"outbound_call_log_id": ids},
            order="created_at.desc",
        )
        return OutboundLeadOutcome.from_rows(rows)
