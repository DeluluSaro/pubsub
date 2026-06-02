"""Contact endpoints: manual add, CSV upload, list."""

import uuid

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from api.deps import get_user_id
from database.connection import get_db
from repositories import CampaignRepository, ContactRepository
from services import contact_service

router = APIRouter(prefix="/campaigns", tags=["contacts"])


class ContactIn(BaseModel):
    name: str | None = None
    phone_number: str = Field(..., min_length=3)
    metadata: dict = Field(default_factory=dict)


class ContactsCreate(BaseModel):
    contacts: list[ContactIn]


def _owned_campaign(db, campaign_id: uuid.UUID, user_id: str):
    campaign = CampaignRepository.get(db, campaign_id)
    if not campaign or campaign.user_id != user_id:
        raise HTTPException(status_code=404, detail="Campaign not found")
    return campaign


@router.post("/{campaign_id}/contacts", status_code=201)
def add_contacts(
    campaign_id: uuid.UUID,
    body: ContactsCreate,
    user_id: uuid.UUID = Depends(get_user_id),
    db=Depends(get_db),
):
    _owned_campaign(db, campaign_id, user_id)
    rows = [c.model_dump() for c in body.contacts]
    result = contact_service.add_contacts(db, campaign_id, rows)
    db.commit()
    return result


@router.post("/{campaign_id}/csv-upload", status_code=201)
async def upload_csv(
    campaign_id: uuid.UUID,
    file: UploadFile = File(...),
    user_id: uuid.UUID = Depends(get_user_id),
    db=Depends(get_db),
):
    _owned_campaign(db, campaign_id, user_id)
    raw = await file.read()
    try:
        result = contact_service.import_csv(db, campaign_id, raw)
    except contact_service.ContactImportError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    db.commit()
    return result


@router.get("/{campaign_id}/contacts")
def list_contacts(
    campaign_id: uuid.UUID,
    user_id: uuid.UUID = Depends(get_user_id),
    db=Depends(get_db),
):
    _owned_campaign(db, campaign_id, user_id)
    return [c.to_dict() for c in ContactRepository.list_for_campaign(db, campaign_id)]
