"""Shared FastAPI dependencies used by the route modules."""

from __future__ import annotations

import secrets

from fastapi import Header, Request

from .db import connect
from .errors import ApiError


def get_conn(request: Request):
    conn = connect(request.app.state.settings.db_path)
    try:
        yield conn
    finally:
        conn.close()


def require_ingest_key(
    request: Request,
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> None:
    expected = request.app.state.settings.ingest_api_key
    if not expected:
        return
    if not x_api_key or not secrets.compare_digest(x_api_key, expected):
        raise ApiError(
            status_code=401,
            code="invalid_api_key",
            message="Missing or invalid X-API-Key header.",
        )
