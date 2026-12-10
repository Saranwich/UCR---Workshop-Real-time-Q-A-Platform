"""HTTP API routes and Host PIN auth dependency for Session Engine & Host Control."""

import hmac
import sqlite3

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status

from app.config import Settings
from app.database.db import get_db
from app.schemas.session import CreateSessionRequest, SessionStateResponse
from app.services import session_service
from app.services.session_service import (
    EmptyQuestionSetError,
    InvalidStateTransitionError,
    QuestionSetNotFoundError,
    SessionNotFoundError,
)

router = APIRouter(prefix="/api/sessions", tags=["sessions"])


def get_settings(request: Request) -> Settings:
    """Retrieve application Settings attached to app.state."""
    return request.app.state.settings


def require_host_pin(x_host_pin: str | None = Header(default=None, alias="X-Host-Pin"), settings: Settings = Depends(get_settings)) -> None:
    """Verify X-Host-Pin header using constant-time comparison; fail closed if unconfigured."""
    if not settings.host_pin:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="HOST_PIN is not configured on the server",
        )
    if x_host_pin is None or not hmac.compare_digest(x_host_pin, settings.host_pin):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing Host PIN",
        )


def _handle_domain_error(exc: Exception) -> HTTPException:
    """Map domain exceptions from session_service to HTTPException."""
    if isinstance(exc, (SessionNotFoundError, QuestionSetNotFoundError)):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, EmptyQuestionSetError):
        return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    if isinstance(exc, InvalidStateTransitionError):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    raise exc


@router.post("", response_model=SessionStateResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_host_pin)])
def create_session_endpoint(payload: CreateSessionRequest, conn: sqlite3.Connection = Depends(get_db), settings: Settings = Depends(get_settings)) -> SessionStateResponse:
    """Create a new workshop session in LOBBY state."""
    try:
        return session_service.create_session(conn, payload.question_set_id, payload.title, settings.static_dir)
    except QuestionSetNotFoundError as exc:
        raise _handle_domain_error(exc) from exc


@router.get("/{session_id}", response_model=SessionStateResponse)
def get_session_endpoint(session_id: str, conn: sqlite3.Connection = Depends(get_db), settings: Settings = Depends(get_settings)) -> SessionStateResponse:
    """Return the current persisted state of a session (public read for refresh)."""
    try:
        return session_service.get_session_state(conn, session_id, settings.static_dir)
    except SessionNotFoundError as exc:
        raise _handle_domain_error(exc) from exc


@router.post("/{session_id}/start", response_model=SessionStateResponse, dependencies=[Depends(require_host_pin)])
def start_session_endpoint(session_id: str, conn: sqlite3.Connection = Depends(get_db), settings: Settings = Depends(get_settings)) -> SessionStateResponse:
    """Start a LOBBY session and point to its first question."""
    try:
        return session_service.start_session(conn, session_id, settings.static_dir)
    except (SessionNotFoundError, EmptyQuestionSetError, InvalidStateTransitionError) as exc:
        raise _handle_domain_error(exc) from exc


@router.post("/{session_id}/next", response_model=SessionStateResponse, dependencies=[Depends(require_host_pin)])
def next_question_endpoint(session_id: str, conn: sqlite3.Connection = Depends(get_db), settings: Settings = Depends(get_settings)) -> SessionStateResponse:
    """Advance to the next question."""
    try:
        return session_service.next_question(conn, session_id, settings.static_dir)
    except (SessionNotFoundError, InvalidStateTransitionError) as exc:
        raise _handle_domain_error(exc) from exc


@router.post("/{session_id}/prev", response_model=SessionStateResponse, dependencies=[Depends(require_host_pin)])
def prev_question_endpoint(session_id: str, conn: sqlite3.Connection = Depends(get_db), settings: Settings = Depends(get_settings)) -> SessionStateResponse:
    """Move back to the previous question (locked questions remain locked)."""
    try:
        return session_service.prev_question(conn, session_id, settings.static_dir)
    except (SessionNotFoundError, InvalidStateTransitionError) as exc:
        raise _handle_domain_error(exc) from exc


@router.post("/{session_id}/lock", response_model=SessionStateResponse, dependencies=[Depends(require_host_pin)])
def lock_question_endpoint(session_id: str, conn: sqlite3.Connection = Depends(get_db), settings: Settings = Depends(get_settings)) -> SessionStateResponse:
    """Permanently lock the current question (idempotent)."""
    try:
        return session_service.lock_current_question(conn, session_id, settings.static_dir)
    except (SessionNotFoundError, InvalidStateTransitionError) as exc:
        raise _handle_domain_error(exc) from exc


@router.post("/{session_id}/end", response_model=SessionStateResponse, dependencies=[Depends(require_host_pin)])
def end_session_endpoint(session_id: str, conn: sqlite3.Connection = Depends(get_db), settings: Settings = Depends(get_settings)) -> SessionStateResponse:
    """End the session permanently."""
    try:
        return session_service.end_session(conn, session_id, settings.static_dir)
    except (SessionNotFoundError, InvalidStateTransitionError) as exc:
        raise _handle_domain_error(exc) from exc
