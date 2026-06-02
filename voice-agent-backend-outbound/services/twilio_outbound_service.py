"""Twilio outbound calling — one client per phone-number record.

The auth token is decrypted only here, at the moment a client is built, and is
never logged. Each campaign dials from its own bound Twilio number/account.
"""

import logging

from twilio.base.exceptions import TwilioRestException
from twilio.rest import Client

from config import settings
from models.outbound_phone_number import OutboundPhoneNumber
from utils.encryption import decrypt

log = logging.getLogger("outbound.twilio")


class TwilioOutboundError(RuntimeError):
    """Raised when a Twilio call cannot be placed."""


def _client_for(phone: OutboundPhoneNumber) -> Client:
    """Construct a Twilio client using the phone record's credentials."""
    auth_token = decrypt(phone.auth_token_encrypted)
    return Client(phone.account_sid, auth_token)


def _webhook_base() -> str:
    if not settings.PUBLIC_BASE_URL:
        raise TwilioOutboundError(
            "PUBLIC_BASE_URL must be set to place outbound calls "
            "(Twilio needs an absolute webhook URL)"
        )
    return settings.PUBLIC_BASE_URL


def place_call(phone: OutboundPhoneNumber, to_number: str, call_ref: str) -> str:
    """Create an outbound call and return the Twilio Call SID.

    `call_ref` is an opaque id (we use the contact id) that is embedded in the
    TwiML webhook URL so the media stream can load the right agent/contact.
    """
    base = _webhook_base()
    twiml_url = f"{base}/twilio/outbound/{call_ref}"
    status_callback = f"{base}/twilio/outbound/{call_ref}/status"

    client = _client_for(phone)
    try:
        call = client.calls.create(
            to=to_number,
            from_=phone.phone_number,
            url=twiml_url,
            method="POST",
            status_callback=status_callback,
            status_callback_method="POST",
            status_callback_event=["initiated", "ringing", "answered", "completed"],
        )
    except TwilioRestException as exc:
        # exc.msg never contains the token; safe to log.
        log.error("Twilio call failed to %s from %s: %s", to_number, phone.phone_number, exc.msg)
        raise TwilioOutboundError(f"Twilio rejected the call: {exc.msg}") from exc

    log.info("Placed outbound call sid=%s to=%s from=%s", call.sid, to_number, phone.phone_number)
    return call.sid


# Twilio call states that mean the call is over.
TERMINAL_STATUSES = {"completed", "busy", "no-answer", "failed", "canceled"}
# Terminal states where no media stream ever connected (no transcript/lead).
UNCONNECTED_STATUSES = {"busy", "no-answer", "failed", "canceled"}


def get_call_status(phone: OutboundPhoneNumber, call_sid: str) -> str:
    """Fetch the current Twilio status for a call SID. Returns 'unknown' on error."""
    try:
        call = _client_for(phone).calls(call_sid).fetch()
        return call.status or "unknown"
    except TwilioRestException as exc:
        log.warning("Could not fetch status for call %s: %s", call_sid, exc.msg)
        return "unknown"
