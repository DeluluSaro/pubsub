"""Shared FastAPI dependencies for the API layer."""

import uuid

from fastapi import Header, HTTPException


def get_user_id(x_user_id: str = Header(..., alias="X-User-Id")) -> str:
    """Resolve the calling user from the X-User-Id header.

    Returns the UUID as a string (Supabase REST stores/returns UUIDs as strings,
    so string comparison keeps ownership checks correct). V1 keeps auth minimal:
    the frontend forwards the user's UUID. Swap for real JWT verification later.
    """
    try:
        return str(uuid.UUID(x_user_id))
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=401, detail="Invalid or missing X-User-Id header") from exc
