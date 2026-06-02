"""Twilio phone-number / credential management endpoints.

The auth token is encrypted at rest and never returned in any response.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from api.deps import get_user_id
from database.connection import SupabaseError, get_db
from repositories import PhoneNumberRepository
from utils.encryption import encrypt
from utils.validators import is_valid_account_sid, normalize_phone

router = APIRouter(prefix="/phone-numbers", tags=["phone-numbers"])


class PhoneNumberCreate(BaseModel):
    phone_number: str = Field(..., description="E.164 number, e.g. +919876543210")
    account_sid: str
    auth_token: str
    provider: str = "twilio"


@router.post("", status_code=201)
def add_phone_number(
    body: PhoneNumberCreate,
    user_id: str = Depends(get_user_id),
    db=Depends(get_db),
):
    phone = normalize_phone(body.phone_number)
    if not phone:
        raise HTTPException(status_code=422, detail="phone_number is not a valid E.164 number")
    if body.provider == "twilio" and not is_valid_account_sid(body.account_sid):
        raise HTTPException(status_code=422, detail="account_sid is not a valid Twilio SID")
    if not body.auth_token:
        raise HTTPException(status_code=422, detail="auth_token is required")

    if PhoneNumberRepository.get_by_number(db, phone):
        raise HTTPException(status_code=409, detail="That phone number is already registered")

    try:
        record = PhoneNumberRepository.create(
            db,
            user_id=user_id,
            phone_number=phone,
            provider=body.provider,
            account_sid=body.account_sid,
            auth_token_encrypted=encrypt(body.auth_token),
        )
    except SupabaseError as exc:
        # The UNIQUE(phone_number) constraint can still trip on a race.
        if "23505" in str(exc) or "duplicate" in str(exc).lower():
            raise HTTPException(status_code=409, detail="That phone number is already registered")
        raise HTTPException(status_code=502, detail="Database error while saving the number")
    return record.to_dict()


@router.get("")
def list_phone_numbers(
    user_id: str = Depends(get_user_id),
    db=Depends(get_db),
):
    return [p.to_dict() for p in PhoneNumberRepository.list_for_user(db, user_id)]


@router.delete("/{number_id}", status_code=204)
def delete_phone_number(
    number_id: uuid.UUID,
    user_id: str = Depends(get_user_id),
    db=Depends(get_db),
):
    record = PhoneNumberRepository.get(db, number_id)
    if not record or record.user_id != user_id:
        raise HTTPException(status_code=404, detail="Phone number not found")
    PhoneNumberRepository.delete(db, record)
    db.commit()
