"""Supabase REST (PostgREST) data access — same integration style as the inbound
system, which logs to Supabase over HTTP with SUPABASE_URL + SUPABASE_API_KEY.

There is no SQLAlchemy and no direct Postgres socket here. `get_db()` and
`session_scope()` yield a `SupabaseClient`; `commit()`/`rollback()` are no-ops
because every REST write is applied immediately (PostgREST has no transactions).
Keeping those method names means the repository/service call sites are unchanged.
"""

import contextlib
import json
import logging
import uuid
from collections.abc import Iterator
from datetime import date, datetime

import requests

from config import settings

log = logging.getLogger("outbound.supabase")


class SupabaseError(RuntimeError):
    """Raised when a Supabase REST call fails."""


def _json_default(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    raise TypeError(f"Type {type(value)} is not JSON serializable")


def _dumps(payload) -> str:
    return json.dumps(payload, default=_json_default)


class SupabaseClient:
    """Thin PostgREST wrapper. Filters are passed as {column: value} (eq match)."""

    def __init__(self) -> None:
        if not settings.SUPABASE_URL or not settings.SUPABASE_API_KEY:
            raise SupabaseError("SUPABASE_URL and SUPABASE_API_KEY must be configured")
        self._base = f"{settings.SUPABASE_URL}/rest/v1"
        self._session = requests.Session()
        self._session.headers.update(
            {
                "apikey": settings.SUPABASE_API_KEY,
                "Authorization": f"Bearer {settings.SUPABASE_API_KEY}",
                "Content-Type": "application/json",
            }
        )

    # ── transaction shims (no-ops for REST) ─────────────────────────────────
    def commit(self) -> None:  # noqa: D401 - intentional no-op
        pass

    def rollback(self) -> None:
        pass

    def close(self) -> None:
        with contextlib.suppress(Exception):
            self._session.close()

    # ── helpers ─────────────────────────────────────────────────────────────
    @staticmethod
    def _eq_params(filters: dict | None) -> list[tuple[str, str]]:
        params: list[tuple[str, str]] = []
        for column, value in (filters or {}).items():
            params.append((column, f"eq.{value}"))
        return params

    def _request(self, method: str, table: str, *, params=None, body=None, headers=None) -> requests.Response:
        url = f"{self._base}/{table}"
        try:
            resp = self._session.request(
                method,
                url,
                params=params,
                data=_dumps(body) if body is not None else None,
                headers=headers,
                timeout=20,
            )
        except requests.RequestException as exc:
            raise SupabaseError(f"{method} {table} failed: {exc}") from exc
        if not resp.ok:
            log.error("Supabase %s %s -> %s: %s", method, table, resp.status_code, resp.text[:300])
            raise SupabaseError(f"Supabase {method} {table} returned {resp.status_code}: {resp.text[:200]}")
        return resp

    # ── CRUD ────────────────────────────────────────────────────────────────
    def select(
        self,
        table: str,
        filters: dict | None = None,
        *,
        in_filters: dict | None = None,
        select: str = "*",
        order: str | None = None,
        limit: int | None = None,
        single: bool = False,
    ):
        params = self._eq_params(filters)
        for column, values in (in_filters or {}).items():
            joined = ",".join(str(v) for v in values)
            params.append((column, f"in.({joined})"))
        params.append(("select", select))
        if order:
            params.append(("order", order))
        if limit is not None:
            params.append(("limit", str(limit)))
        rows = self._request("GET", table, params=params).json()
        if single:
            return rows[0] if rows else None
        return rows

    def insert(self, table: str, row: dict, *, returning: bool = True) -> dict:
        headers = {"Prefer": "return=representation" if returning else "return=minimal"}
        resp = self._request("POST", table, body=row, headers=headers)
        if not returning:
            return {}
        data = resp.json()
        return data[0] if isinstance(data, list) else data

    def insert_many(self, table: str, rows: list[dict], *, returning: bool = True) -> list[dict]:
        if not rows:
            return []
        headers = {"Prefer": "return=representation" if returning else "return=minimal"}
        resp = self._request("POST", table, body=rows, headers=headers)
        return resp.json() if returning else []

    def update(self, table: str, filters: dict, values: dict, *, returning: bool = True) -> list[dict]:
        headers = {"Prefer": "return=representation" if returning else "return=minimal"}
        resp = self._request("PATCH", table, params=self._eq_params(filters), body=values, headers=headers)
        return resp.json() if returning else []

    def delete(self, table: str, filters: dict) -> None:
        self._request("DELETE", table, params=self._eq_params(filters), headers={"Prefer": "return=minimal"})

    def count(self, table: str, filters: dict | None = None) -> int:
        params = self._eq_params(filters)
        params.append(("select", "id"))
        resp = self._request("GET", table, params=params, headers={"Prefer": "count=exact"})
        # Content-Range header looks like "0-24/25"; fall back to row count.
        content_range = resp.headers.get("content-range", "")
        if "/" in content_range:
            with contextlib.suppress(ValueError):
                return int(content_range.split("/")[-1])
        return len(resp.json())


def get_db() -> Iterator[SupabaseClient]:
    """FastAPI dependency — yields a Supabase client."""
    client = SupabaseClient()
    try:
        yield client
    finally:
        client.close()


@contextlib.contextmanager
def session_scope() -> Iterator[SupabaseClient]:
    """Context manager for workers/services. commit/rollback are no-ops."""
    client = SupabaseClient()
    try:
        yield client
    finally:
        client.close()
