"""Fight event ingestion routes."""

from __future__ import annotations

import logging

from fastapi import (
    APIRouter,
    Depends,
    Header,
    Query,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
)
from pydantic import AwareDatetime

from .. import repository as repo
from ..db import connect, utc_now
from ..dependencies import get_conn, require_ingest_key
from ..errors import ApiError
from ..schemas import (
    FightAlertEnvelope,
    FightAlertType,
    FightEventCreate,
    FightEventOut,
    FightIngestResponse,
    FightListResponse,
    FightReviewUpdate,
    FightSeverity,
    FightStatus,
)

router = APIRouter(prefix="/api/v1/fights", tags=["fights"])
ws_router = APIRouter(prefix="/api/v1/ws", tags=["fights"])

logger = logging.getLogger("fights.ws")


async def _broadcast_fight(
    request: Request,
    event: dict,
    alert_type: FightAlertType,
) -> None:
    try:
        envelope = FightAlertEnvelope(
            type=alert_type,
            event=FightEventOut(**event),
            timestamp=utc_now(),
        )
        await request.app.state.fight_manager.broadcast(
            event["camera_id"],
            envelope.model_dump(mode="json", exclude_none=True),
        )
    except Exception:
        logger.exception("fight alert broadcast failed")


@router.post(
    "/ingest",
    status_code=201,
    response_model=FightIngestResponse,
    dependencies=[Depends(require_ingest_key)],
    summary="Ingest one fight detection event from the AI pipeline",
    responses={
        200: {"description": "Duplicate event_id, already stored (idempotent)."},
        401: {"description": "Missing or invalid X-API-Key."},
        404: {"description": "camera_id is not registered or is disabled."},
        422: {"description": "Fight event payload failed validation."},
    },
)
async def ingest_fight_event(
    payload: FightEventCreate,
    response: Response,
    request: Request,
) -> FightIngestResponse:
    received_at = utc_now()
    conn = connect(request.app.state.settings.db_path)
    try:
        try:
            created = repo.insert_fight_event(conn, payload, received_at)
        except repo.UnknownCamera:
            raise ApiError(
                status_code=404,
                code="unknown_camera",
                message=(
                    f"Camera '{payload.camera_id}' is not registered or is disabled. "
                    "Register it with POST /api/v1/cameras first."
                ),
                details={"camera_id": payload.camera_id},
            )

        if created:
            event = repo.get_fight_event(conn, payload.event_id)
            assert event is not None
        else:
            existing = repo.get_fight_event(conn, payload.event_id)
            assert existing is not None
    finally:
        conn.close()

    if created:
        await _broadcast_fight(request, event, "fight_alert")
        response.status_code = 201
        return FightIngestResponse(
            status="accepted",
            event_id=payload.event_id,
            camera_id=payload.camera_id,
            duplicate=False,
            received_at=received_at,
        )

    response.status_code = 200
    return FightIngestResponse(
        status="accepted",
        event_id=payload.event_id,
        camera_id=payload.camera_id,
        duplicate=True,
        received_at=existing["received_at"],
    )


@router.get(
    "",
    response_model=FightListResponse,
    summary="List / filter fight events (newest first)",
    responses={422: {"description": "Invalid query parameter."}},
)
def list_fight_events(
    conn=Depends(get_conn),
    camera_id: str | None = None,
    status: FightStatus | None = None,
    severity: FightSeverity | None = None,
    min_confidence: float | None = Query(None, ge=0.0, le=1.0),
    from_ts: AwareDatetime | None = Query(None, alias="from"),
    to_ts: AwareDatetime | None = Query(None, alias="to"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> FightListResponse:
    if from_ts is not None and to_ts is not None and from_ts > to_ts:
        raise ApiError(
            status_code=422,
            code="validation_error",
            message="Request validation failed.",
            details=[
                {
                    "field": "to",
                    "message": "'to' must be greater than or equal to 'from'",
                }
            ],
        )

    items, total = repo.list_fight_events(
        conn,
        camera_id=camera_id,
        status=status,
        severity=severity,
        min_confidence=min_confidence,
        from_ts=from_ts,
        to_ts=to_ts,
        limit=limit,
        offset=offset,
    )
    return FightListResponse(
        items=[FightEventOut(**item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{event_id}",
    response_model=FightEventOut,
    summary="Read one fight event",
    responses={404: {"description": "event_id is not registered."}},
)
def read_fight_event(
    event_id: str, conn=Depends(get_conn)
) -> FightEventOut:
    event = repo.get_fight_event(conn, event_id)
    if event is None:
        raise ApiError(
            status_code=404,
            code="fight_not_found",
            message=f"No fight event with event_id {event_id}.",
            details={"event_id": event_id},
        )
    return FightEventOut(**event)


@router.patch(
    "/{event_id}",
    response_model=FightEventOut,
    summary="Review a fight event: confirm, dismiss or resolve",
    responses={
        404: {"description": "event_id is not registered."},
        409: {"description": "The event is already in a final state."},
        422: {"description": "Review body failed validation."},
    },
)
async def review_fight_event(
    event_id: str,
    payload: FightReviewUpdate,
    request: Request,
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
    x_reviewer: str | None = Header(default=None, alias="X-Reviewer"),
) -> FightEventOut:
    conn = connect(request.app.state.settings.db_path)
    try:
        try:
            event = repo.update_fight_event_review(
                conn,
                event_id=event_id,
                status=payload.status,
                reviewed_by=x_reviewer or x_user_id,
                note=payload.note,
            )
        except repo.FightNotFound:
            raise ApiError(
                status_code=404,
                code="fight_not_found",
                message=f"No fight event with event_id {event_id}.",
                details={"event_id": event_id},
            )
        except repo.InvalidFightTransition as exc:
            raise ApiError(
                status_code=409,
                code="invalid_status_transition",
                message=(
                    f"Fight event is already '{exc.current}'; "
                    "only 'active' events can be reviewed."
                ),
                details={"current": exc.current, "requested": exc.requested},
            )
    finally:
        conn.close()
    await _broadcast_fight(request, event, "fight_update")
    return FightEventOut(**event)


@ws_router.websocket("/fights")
async def fight_alerts(websocket: WebSocket) -> None:
    manager = websocket.app.state.fight_manager
    await manager.connect_global(websocket)
    try:
        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                break
            try:
                await manager.handle_client_message(websocket, message)
            except Exception:
                break
    except WebSocketDisconnect:
        pass
    finally:
        manager.disconnect_global(websocket)


@ws_router.websocket("/fights/{camera_id}")
async def camera_fight_alerts(
    websocket: WebSocket, camera_id: str
) -> None:
    conn = connect(websocket.app.state.settings.db_path)
    try:
        camera = repo.get_camera(conn, camera_id)
    finally:
        conn.close()

    if camera is None:
        await websocket.accept()
        await websocket.close(code=4404, reason="unknown_camera")
        return

    manager = websocket.app.state.fight_manager
    await manager.connect_camera(camera_id, websocket)
    try:
        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                break
            try:
                await manager.handle_client_message(websocket, message)
            except Exception:
                break
    except WebSocketDisconnect:
        pass
    finally:
        manager.disconnect_camera(camera_id, websocket)
