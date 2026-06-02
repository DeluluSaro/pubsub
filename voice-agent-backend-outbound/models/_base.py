"""Lightweight record base for Supabase REST rows.

PostgREST already returns JSON-friendly values (UUIDs and timestamps as strings,
JSONB as dicts), so a row needs no type coercion — we just wrap it for attribute
access and provide a `to_dict()` for API responses.
"""


class Record:
    """Wraps a dict row, exposing its keys as read-only attributes."""

    def __init__(self, row: dict):
        # Bypass __getattr__ recursion by writing straight to __dict__.
        object.__setattr__(self, "_row", dict(row or {}))

    def __getattr__(self, name: str):
        try:
            return self._row[name]
        except KeyError as exc:
            raise AttributeError(name) from exc

    def get(self, name: str, default=None):
        return self._row.get(name, default)

    def to_dict(self) -> dict:
        return dict(self._row)

    @classmethod
    def from_rows(cls, rows: list[dict]) -> list:
        return [cls(r) for r in (rows or [])]

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}({self._row!r})"
