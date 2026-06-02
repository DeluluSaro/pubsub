"""Call-log read endpoints."""

import uuid

from fastapi import APIRouter, Depends, HTTPException

from api.deps import get_user_id
from database.connection import get_db
from repositories import CallLogRepository, CampaignRepository

router = APIRouter(tags=["calls"])


@router.get("/campaigns/{campaign_id}/calls")
def list_campaign_calls(
    campaign_id: uuid.UUID,
    user_id: uuid.UUID = Depends(get_user_id),
    db=Depends(get_db),
):
    campaign = CampaignRepository.get(db, campaign_id)
    if not campaign or campaign.user_id != user_id:
        raise HTTPException(status_code=404, detail="Campaign not found")
    return [c.to_dict() for c in CallLogRepository.list_for_campaign(db, campaign_id)]


@router.get("/calls/{call_id}")
def get_call(
    call_id: uuid.UUID,
    user_id: uuid.UUID = Depends(get_user_id),
    db=Depends(get_db),
):
    call = CallLogRepository.get(db, call_id)
    if not call:
        raise HTTPException(status_code=404, detail="Call not found")
    # Authorize via the owning campaign.
    campaign = CampaignRepository.get(db, call.campaign_id)
    if not campaign or campaign.user_id != user_id:
        raise HTTPException(status_code=404, detail="Call not found")
    return call.to_dict()
