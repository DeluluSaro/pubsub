"""outbound_phone_numbers row — a Twilio number + encrypted credentials.

`to_dict()` deliberately drops the encrypted token so it never reaches a client.
"""

from models._base import Record

TABLE = "outbound_phone_numbers"


class OutboundPhoneNumber(Record):
    def to_dict(self) -> dict:
        data = super().to_dict()
        data.pop("auth_token_encrypted", None)
        return data
