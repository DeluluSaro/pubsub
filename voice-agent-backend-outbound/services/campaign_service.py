"""Campaign business logic: validation, start/pause, and analytics."""

import logging

from repositories import (
    AgentRepository,
    CallLogRepository,
    CampaignRepository,
    ContactRepository,
    LeadOutcomeRepository,
    PhoneNumberRepository,
)

log = logging.getLogger("outbound.campaign")


class CampaignError(ValueError):
    """Raised on invalid campaign operations."""


def create_campaign(db, user_id, payload: dict):
    """Validate the agent + phone-number bindings, then create the campaign."""
    agent = AgentRepository.get(db, payload["outbound_agent_id"])
    if not agent or str(agent.user_id) != str(user_id):
        raise CampaignError("outbound_agent_id does not exist for this user")

    phone = PhoneNumberRepository.get(db, payload["outbound_phone_number_id"])
    if not phone or str(phone.user_id) != str(user_id):
        raise CampaignError("outbound_phone_number_id does not exist for this user")

    return CampaignRepository.create(
        db,
        user_id=user_id,
        outbound_agent_id=agent.id,
        outbound_phone_number_id=phone.id,
        campaign_name=payload["campaign_name"],
        objective=payload.get("objective"),
        status="draft",
    )


def can_start(db, campaign_id) -> tuple[bool, str]:
    """Guard checks before a campaign may begin dialing."""
    campaign = CampaignRepository.get(db, campaign_id)
    if not campaign:
        return False, "Campaign not found"
    if campaign.status == "running":
        return False, "Campaign is already running"
    pending = [c for c in ContactRepository.list_for_campaign(db, campaign_id) if c.status == "pending"]
    if not pending:
        return False, "No pending contacts to call"
    return True, ""


def compute_stats(db, campaign_id) -> dict:
    """Aggregate analytics for a campaign."""
    campaign = CampaignRepository.get(db, campaign_id)
    if not campaign:
        raise CampaignError("Campaign not found")

    contacts = ContactRepository.list_for_campaign(db, campaign_id)
    call_logs = CallLogRepository.list_for_campaign(db, campaign_id)
    outcomes = LeadOutcomeRepository.list_for_campaign(db, campaign_id)

    contact_status_counts: dict[str, int] = {}
    for c in contacts:
        contact_status_counts[c.status] = contact_status_counts.get(c.status, 0) + 1

    qualified = sum(1 for o in outcomes if o.qualified)
    scores = [o.lead_score for o in outcomes if o.lead_score is not None]
    durations = [c.duration_seconds for c in call_logs if c.duration_seconds is not None]

    return {
        "campaign_id": str(campaign.id),
        "status": campaign.status,
        "total_contacts": len(contacts),
        "completed_calls": campaign.completed_calls,
        "contact_status_counts": contact_status_counts,
        "calls_logged": len(call_logs),
        "leads_extracted": len(outcomes),
        "qualified_leads": qualified,
        "avg_lead_score": round(sum(scores) / len(scores), 1) if scores else None,
        "avg_duration_seconds": round(sum(durations) / len(durations), 1) if durations else None,
    }
