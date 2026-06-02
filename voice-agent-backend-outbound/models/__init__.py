"""Record wrappers for Supabase REST rows (one class per table)."""

from models.outbound_agent import OutboundAgent
from models.outbound_call_log import OutboundCallLog
from models.outbound_campaign import OutboundCampaign
from models.outbound_contact import OutboundContact
from models.outbound_lead_outcome import OutboundLeadOutcome
from models.outbound_phone_number import OutboundPhoneNumber

__all__ = [
    "OutboundAgent",
    "OutboundCallLog",
    "OutboundCampaign",
    "OutboundContact",
    "OutboundLeadOutcome",
    "OutboundPhoneNumber",
]
