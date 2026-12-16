"""HTTP API routes for Participant Onboarding, State Sync, and Response Submission."""

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, status

from app.apis.sessions import get_settings
from app.apis.ws import get_ws_manager
from app.config import Settings
from app.database.db import get_db
from app.realtime.manager import ConnectionManager
from app.schemas.participant import (
    JoinSessionRequest,
    ParticipantResponse,
    ParticipantStateResponse,
    SetAvatarRequest,
    SubmitResponseRequest,
    SubmitResponseResult,
)
from app.services import participant_service, stats_service
from app.services.participant_service import (
    InvalidResponsePayloadError,
    ParticipantNotFoundError,
    ResponseNotAllowedError,
)
from app.services.session_service import SessionNotFoundError

router = APIRouter(prefix="/api/sessions", tags=["participants"])


def _handle_domain_error(exc: Exception) -> HTTPException:
    """Map participant domain exceptions to HTTPException status codes."""
    if isinstance(exc, (SessionNotFoundError, ParticipantNotFoundError)):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, ResponseNotAllowedError):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    if isinstance(exc, InvalidResponsePayloadError):
        return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc))
    raise exc


@router.post("/{session_id}/join", response_model=ParticipantResponse, status_code=status.HTTP_201_CREATED)
async def join_session_endpoint(session_id: str, payload: JoinSessionRequest, conn: sqlite3.Connection = Depends(get_db), ws_manager: ConnectionManager = Depends(get_ws_manager)) -> ParticipantResponse:
    """Register an anonymous participant in a workshop session."""
    try:
        participant = participant_service.join_session(conn, session_id, payload.age, payload.nickname, payload.avatar)
    except (SessionNotFoundError, ResponseNotAllowedError) as exc:
        raise _handle_domain_error(exc) from exc
    await stats_service.broadcast(ws_manager, conn, session_id)
    return participant


@router.get("/{session_id}/participants/{participant_id}", response_model=ParticipantStateResponse)
def get_participant_state_endpoint(session_id: str, participant_id: str, conn: sqlite3.Connection = Depends(get_db), settings: Settings = Depends(get_settings)) -> ParticipantStateResponse:
    """Return latest session state and the participant's own response for reconnect/refresh."""
    try:
        return participant_service.get_participant_state(conn, session_id, participant_id, settings.static_dir)
    except (SessionNotFoundError, ParticipantNotFoundError) as exc:
        raise _handle_domain_error(exc) from exc


@router.put("/{session_id}/participants/{participant_id}/avatar", response_model=ParticipantResponse)
def set_avatar_endpoint(session_id: str, participant_id: str, payload: SetAvatarRequest, conn: sqlite3.Connection = Depends(get_db)) -> ParticipantResponse:
    """Change the participant's character before the session starts (only their own phone shows it, so nothing is broadcast)."""
    try:
        return participant_service.set_avatar(conn, session_id, participant_id, payload.avatar)
    except (SessionNotFoundError, ParticipantNotFoundError, ResponseNotAllowedError) as exc:
        raise _handle_domain_error(exc) from exc


@router.put("/{session_id}/responses", response_model=SubmitResponseResult)
async def submit_response_endpoint(session_id: str, payload: SubmitResponseRequest, conn: sqlite3.Connection = Depends(get_db), ws_manager: ConnectionManager = Depends(get_ws_manager)) -> SubmitResponseResult:
    """Submit, overwrite, or clear the participant's response for the current unlocked question."""
    try:
        result = participant_service.submit_response(
            conn,
            session_id,
            payload.participant_id,
            payload.question_id,
            payload.choice_ids,
            payload.answer_text,
            skip=payload.skip,
        )
    except (SessionNotFoundError, ParticipantNotFoundError, ResponseNotAllowedError, InvalidResponsePayloadError) as exc:
        raise _handle_domain_error(exc) from exc
    await stats_service.broadcast(ws_manager, conn, session_id)
    return result
