"""Agent CRUD endpoints."""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from api.deps import get_user_id
from database.connection import get_db
from repositories import AgentRepository

router = APIRouter(prefix="/agents", tags=["agents"])


class AgentCreate(BaseModel):
    agent_name: str = Field(..., min_length=1)
    voice_name: str | None = None
    objective: str | None = None
    opening_prompt: str | None = None
    qualification_prompt: str | None = None
    objection_prompt: str | None = None
    closing_prompt: str | None = None


class AgentUpdate(BaseModel):
    agent_name: str | None = None
    voice_name: str | None = None
    objective: str | None = None
    opening_prompt: str | None = None
    qualification_prompt: str | None = None
    objection_prompt: str | None = None
    closing_prompt: str | None = None
    status: str | None = None


@router.post("", status_code=201)
def create_agent(
    body: AgentCreate,
    user_id: uuid.UUID = Depends(get_user_id),
    db=Depends(get_db),
):
    agent = AgentRepository.create(db, user_id=user_id, **body.model_dump())
    db.commit()
    return agent.to_dict()


@router.get("")
def list_agents(
    user_id: uuid.UUID = Depends(get_user_id),
    db=Depends(get_db),
):
    return [a.to_dict() for a in AgentRepository.list_for_user(db, user_id)]


@router.get("/{agent_id}")
def get_agent(
    agent_id: uuid.UUID,
    user_id: uuid.UUID = Depends(get_user_id),
    db=Depends(get_db),
):
    agent = AgentRepository.get(db, agent_id)
    if not agent or agent.user_id != user_id:
        raise HTTPException(status_code=404, detail="Agent not found")
    return agent.to_dict()


@router.put("/{agent_id}")
def update_agent(
    agent_id: uuid.UUID,
    body: AgentUpdate,
    user_id: uuid.UUID = Depends(get_user_id),
    db=Depends(get_db),
):
    agent = AgentRepository.get(db, agent_id)
    if not agent or agent.user_id != user_id:
        raise HTTPException(status_code=404, detail="Agent not found")
    AgentRepository.update(db, agent, **body.model_dump(exclude_unset=True))
    db.commit()
    return agent.to_dict()
