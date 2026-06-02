"""Contact import — manual rows and CSV upload.

CSV format (header required): name,phone_number
Any additional columns are preserved into the contact's metadata JSON.
"""

import csv
import io
import logging

from repositories import CampaignRepository, ContactRepository
from utils.validators import normalize_phone

log = logging.getLogger("outbound.contacts")


class ContactImportError(ValueError):
    """Raised when contact input is malformed."""


def _clean_rows(rows: list[dict]) -> tuple[list[dict], list[str]]:
    """Validate/normalize rows. Returns (valid_rows, skipped_reasons)."""
    valid: list[dict] = []
    skipped: list[str] = []
    for idx, row in enumerate(rows, start=1):
        phone = normalize_phone(str(row.get("phone_number", "")))
        if not phone:
            skipped.append(f"row {idx}: invalid phone '{row.get('phone_number', '')}'")
            continue
        valid.append(
            {
                "name": (row.get("name") or "").strip() or None,
                "phone_number": phone,
                "metadata": row.get("metadata", {}),
            }
        )
    return valid, skipped


def add_contacts(db, campaign_id, rows: list[dict]) -> dict:
    """Add a list of {name, phone_number, metadata?} rows to a campaign."""
    valid, skipped = _clean_rows(rows)
    created = ContactRepository.bulk_create(db, campaign_id, valid) if valid else []
    CampaignRepository.refresh_total_contacts(db, campaign_id)
    log.info("Added %d contacts to campaign %s (%d skipped)", len(created), campaign_id, len(skipped))
    return {
        "added": len(created),
        "skipped": len(skipped),
        "skipped_reasons": skipped,
        "contacts": [c.to_dict() for c in created],
    }


def import_csv(db, campaign_id, csv_bytes: bytes) -> dict:
    """Parse a CSV upload (name,phone_number[,...]) and import the contacts."""
    try:
        text = csv_bytes.decode("utf-8-sig")  # handles Excel BOM
    except UnicodeDecodeError as exc:
        raise ContactImportError("CSV must be UTF-8 encoded") from exc

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames or "phone_number" not in [f.strip() for f in reader.fieldnames]:
        raise ContactImportError("CSV must include a 'phone_number' column header")

    rows: list[dict] = []
    for raw in reader:
        normalized = {(k or "").strip(): (v or "").strip() for k, v in raw.items()}
        name = normalized.pop("name", None)
        phone = normalized.pop("phone_number", "")
        # Everything left over becomes metadata.
        rows.append({"name": name, "phone_number": phone, "metadata": normalized})

    return add_contacts(db, campaign_id, rows)
