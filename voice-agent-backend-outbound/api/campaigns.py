"""Campaign endpoints: CRUD, start/pause, stats, leads."""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from api.deps import get_user_id
from database.connection import get_db
from repositories import CampaignRepository, LeadOutcomeRepository
from services import campaign_service
from workers import worker_manager

router = APIRouter(prefix="/campaigns", tags=["campaigns"])


class CampaignCreate(BaseModel):
    campaign_name: str = Field(..., min_length=1)
    outbound_agent_id: uuid.UUID
    outbound_phone_number_id: uuid.UUID
    objective: str | None = None


def _owned_campaign(db, campaign_id: uuid.UUID, user_id: str):
    campaign = CampaignRepository.get(db, campaign_id)
    if not campaign or campaign.user_id != user_id:
        raise HTTPException(status_code=404, detail="Campaign not found")
    return campaign


@router.post("", status_code=201)
def create_campaign(
    body: CampaignCreate,
    user_id: uuid.UUID = Depends(get_user_id),
    db=Depends(get_db),
):
    try:
        campaign = campaign_service.create_campaign(db, user_id, body.model_dump())
    except campaign_service.CampaignError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    db.commit()
    return campaign.to_dict()


@router.get("")
def list_campaigns(
    user_id: uuid.UUID = Depends(get_user_id),
    db=Depends(get_db),
):
    return [c.to_dict() for c in CampaignRepository.list_for_user(db, user_id)]


@router.get("/{campaign_id}")
def get_campaign(
    campaign_id: uuid.UUID,
    user_id: uuid.UUID = Depends(get_user_id),
    db=Depends(get_db),
):
    return _owned_campaign(db, campaign_id, user_id).to_dict()


# start/pause are async so worker_manager (which uses asyncio.create_task) runs
# on the event loop — sync endpoints execute in a threadpool with no running loop.
@router.post("/{campaign_id}/start")
async def start_campaign(
    campaign_id: uuid.UUID,
    user_id: uuid.UUID = Depends(get_user_id),
    db=Depends(get_db),
):
    _owned_campaign(db, campaign_id, user_id)
    ok, reason = campaign_service.can_start(db, campaign_id)
    if not ok:
        raise HTTPException(status_code=409, detail=reason)
    worker_manager.start(campaign_id)
    return {"status": "running", "campaign_id": str(campaign_id)}


@router.post("/{campaign_id}/pause")
async def pause_campaign(
    campaign_id: uuid.UUID,
    user_id: uuid.UUID = Depends(get_user_id),
    db=Depends(get_db),
):
    _owned_campaign(db, campaign_id, user_id)
    worker_manager.pause(campaign_id)
    return {"status": "paused", "campaign_id": str(campaign_id)}


@router.get("/{campaign_id}/leads")
def get_campaign_leads(
    campaign_id: uuid.UUID,
    user_id: uuid.UUID = Depends(get_user_id),
    db=Depends(get_db),
):
    _owned_campaign(db, campaign_id, user_id)
    return [o.to_dict() for o in LeadOutcomeRepository.list_for_campaign(db, campaign_id)]


@router.get("/{campaign_id}/stats")
def get_campaign_stats(
    campaign_id: uuid.UUID,
    user_id: uuid.UUID = Depends(get_user_id),
    db=Depends(get_db),
):
    _owned_campaign(db, campaign_id, user_id)
    return campaign_service.compute_stats(db, campaign_id)
