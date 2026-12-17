"""HTTP API routes and Host PIN auth dependency for Session Engine & Host Control."""

import hmac
import sqlite3

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status

from app.apis.ws import get_ws_manager
from app.config import Settings
from app.database.db import get_db
from app.realtime.manager import ALL_ROLES, ConnectionManager, EVENT_SESSION_UPDATED
from app.schemas.realtime import AgentSummaryResponse, LobbyPerson, SessionSummaryResponse, UnfinishedResponse, WalkResponse
from app.schemas.session import AddSceneRequest, CreateSessionRequest, JumpRequest, ReorderStepsRequest, SessionStateResponse, StepResponse
from app.services import session_service, stats_service
from app.services.session_service import (
    EmptyQuestionSetError,
    InvalidLineupError,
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
    if isinstance(exc, InvalidLineupError):
        return HTTPException(status_code=422, detail=str(exc))
    raise exc


@router.post("", response_model=SessionStateResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_host_pin)])
def create_session_endpoint(payload: CreateSessionRequest, conn: sqlite3.Connection = Depends(get_db), settings: Settings = Depends(get_settings)) -> SessionStateResponse:
    """Create a new workshop session in LOBBY state."""
    try:
        return session_service.create_session(conn, payload.question_set_id, payload.title, settings.static_dir, payload.group_code)
    except QuestionSetNotFoundError as exc:
        raise _handle_domain_error(exc) from exc


@router.get("/{session_id}", response_model=SessionStateResponse)
def get_session_endpoint(session_id: str, conn: sqlite3.Connection = Depends(get_db), settings: Settings = Depends(get_settings)) -> SessionStateResponse:
    """Return the current persisted state of a session (public read for refresh)."""
    try:
        return session_service.get_session_state(conn, session_id, settings.static_dir)
    except SessionNotFoundError as exc:
        raise _handle_domain_error(exc) from exc


@router.get("/{session_id}/summary", response_model=SessionSummaryResponse)
def get_summary_endpoint(session_id: str, conn: sqlite3.Connection = Depends(get_db)) -> SessionSummaryResponse:
    """Results of every locked question (public, same rules as the big screen) for the end-of-session recap."""
    try:
        return stats_service.build_summary(conn, session_id)
    except SessionNotFoundError as exc:
        raise _handle_domain_error(exc) from exc


@router.get("/{session_id}/unfinished", response_model=UnfinishedResponse, dependencies=[Depends(require_host_pin)])
def get_unfinished_endpoint(session_id: str, conn: sqlite3.Connection = Depends(get_db)) -> UnfinishedResponse:
    """Who has not finished, for the warning before the host ends the session early (host only)."""
    try:
        return stats_service.build_unfinished(conn, session_id)
    except SessionNotFoundError as exc:
        raise _handle_domain_error(exc) from exc


@router.get("/{session_id}/agent-summary", response_model=AgentSummaryResponse)
def get_agent_summary_endpoint(session_id: str, question: str | None = None, hazard: str | None = None,
                               conn: sqlite3.Connection = Depends(get_db)) -> AgentSummaryResponse:
    """Recap by agent type of the locked questions after the routine question, or only ?question=<id>, or only one
    ?hazard=ความร้อน|น้ำท่วม (public: the big screen shows the current question's live while people answer, and each
    hazard's levels when the session ends)."""
    try:
        return stats_service.build_agent_summary(conn, session_id, question, hazard)
    except SessionNotFoundError as exc:
        raise _handle_domain_error(exc) from exc


@router.get("/{session_id}/people", response_model=list[LobbyPerson])
def list_people_endpoint(session_id: str, conn: sqlite3.Connection = Depends(get_db)) -> list[LobbyPerson]:
    """Who has joined, with their character and name (public: the big screen shows them while people join)."""
    try:
        return stats_service.list_lobby(conn, session_id)
    except SessionNotFoundError as exc:
        raise _handle_domain_error(exc) from exc


@router.get("/{session_id}/walk", response_model=WalkResponse)
def get_walk_endpoint(session_id: str, question: str, conn: sqlite3.Connection = Depends(get_db)) -> WalkResponse:
    """Where each person was and went for the current or a locked place question, with why they moved (public: the
    big screen walks their characters across a map, live while people answer)."""
    try:
        return stats_service.build_walk(conn, session_id, question)
    except SessionNotFoundError as exc:
        raise _handle_domain_error(exc) from exc


@router.get("/{session_id}/scenes", response_model=list[str])
def list_scenes_endpoint(session_id: str, conn: sqlite3.Connection = Depends(get_db)) -> list[str]:
    """The lineup's scene links (public: the big screen loads them ahead so a scene opens without loading)."""
    try:
        return session_service.list_scene_urls(conn, session_id)
    except SessionNotFoundError as exc:
        raise _handle_domain_error(exc) from exc


@router.get("/{session_id}/steps", response_model=list[StepResponse], dependencies=[Depends(require_host_pin)])
def list_steps_endpoint(session_id: str, conn: sqlite3.Connection = Depends(get_db)) -> list[StepResponse]:
    """The lineup in order, for the host's jump list (host only: it shows questions not asked yet)."""
    try:
        return session_service.list_steps(conn, session_id)
    except SessionNotFoundError as exc:
        raise _handle_domain_error(exc) from exc


async def _broadcast_session_and_stats(ws_manager: ConnectionManager, conn: sqlite3.Connection, state: SessionStateResponse) -> None:
    """Broadcast updated session state to all roles and updated stats to host and screen."""
    await ws_manager.broadcast_to_roles(state.id, ALL_ROLES, EVENT_SESSION_UPDATED, state.model_dump())
    await stats_service.broadcast(ws_manager, conn, state.id)


async def _lineup_changed(ws_manager: ConnectionManager, conn: sqlite3.Connection, settings: Settings, set_id: str, session_id: str) -> list[StepResponse]:
    """Tell every open session on this lineup (step numbers may have moved), then return the new lineup."""
    for sid in session_service.open_session_ids_for_set(conn, set_id):
        state = session_service.get_session_state(conn, sid, settings.static_dir)
        await ws_manager.broadcast_to_roles(sid, ALL_ROLES, EVENT_SESSION_UPDATED, state.model_dump())
    return session_service.list_steps(conn, session_id)


@router.put("/{session_id}/steps", response_model=list[StepResponse], dependencies=[Depends(require_host_pin)])
async def reorder_steps_endpoint(session_id: str, payload: ReorderStepsRequest, conn: sqlite3.Connection = Depends(get_db), settings: Settings = Depends(get_settings), ws_manager: ConnectionManager = Depends(get_ws_manager)) -> list[StepResponse]:
    """Put the lineup in a new order (it belongs to the question set: every session using the set follows it)."""
    try:
        set_id = session_service.reorder_steps(conn, session_id, payload.question_ids)
    except (SessionNotFoundError, InvalidLineupError) as exc:
        raise _handle_domain_error(exc) from exc
    return await _lineup_changed(ws_manager, conn, settings, set_id, session_id)


@router.post("/{session_id}/steps/scene", response_model=list[StepResponse], status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_host_pin)])
async def add_scene_endpoint(session_id: str, payload: AddSceneRequest, conn: sqlite3.Connection = Depends(get_db), settings: Settings = Depends(get_settings), ws_manager: ConnectionManager = Depends(get_ws_manager)) -> list[StepResponse]:
    """Add a scene step (a page for the big screen's iframe) at the end of the lineup."""
    try:
        set_id = session_service.add_scene_step(conn, session_id, payload.text, payload.url)
    except (SessionNotFoundError, InvalidLineupError) as exc:
        raise _handle_domain_error(exc) from exc
    return await _lineup_changed(ws_manager, conn, settings, set_id, session_id)


@router.delete("/{session_id}/steps/{question_id}", response_model=list[StepResponse], dependencies=[Depends(require_host_pin)])
async def remove_scene_endpoint(session_id: str, question_id: str, conn: sqlite3.Connection = Depends(get_db), settings: Settings = Depends(get_settings), ws_manager: ConnectionManager = Depends(get_ws_manager)) -> list[StepResponse]:
    """Remove a scene step from the lineup (questions cannot be removed here: they may already have answers)."""
    try:
        set_id = session_service.remove_scene_step(conn, session_id, question_id)
    except (SessionNotFoundError, InvalidLineupError, InvalidStateTransitionError) as exc:
        raise _handle_domain_error(exc) from exc
    return await _lineup_changed(ws_manager, conn, settings, set_id, session_id)


@router.post("/{session_id}/start", response_model=SessionStateResponse, dependencies=[Depends(require_host_pin)])
async def start_session_endpoint(session_id: str, conn: sqlite3.Connection = Depends(get_db), settings: Settings = Depends(get_settings), ws_manager: ConnectionManager = Depends(get_ws_manager)) -> SessionStateResponse:
    """Start a LOBBY session and point to its first question."""
    try:
        state = session_service.start_session(conn, session_id, settings.static_dir)
    except (SessionNotFoundError, EmptyQuestionSetError, InvalidStateTransitionError) as exc:
        raise _handle_domain_error(exc) from exc
    await _broadcast_session_and_stats(ws_manager, conn, state)
    return state


@router.post("/{session_id}/next", response_model=SessionStateResponse, dependencies=[Depends(require_host_pin)])
async def next_question_endpoint(session_id: str, conn: sqlite3.Connection = Depends(get_db), settings: Settings = Depends(get_settings), ws_manager: ConnectionManager = Depends(get_ws_manager)) -> SessionStateResponse:
    """Advance to the next question."""
    try:
        state = session_service.next_question(conn, session_id, settings.static_dir)
    except (SessionNotFoundError, InvalidStateTransitionError) as exc:
        raise _handle_domain_error(exc) from exc
    await _broadcast_session_and_stats(ws_manager, conn, state)
    return state


@router.post("/{session_id}/jump", response_model=SessionStateResponse, dependencies=[Depends(require_host_pin)])
async def jump_endpoint(session_id: str, payload: JumpRequest, conn: sqlite3.Connection = Depends(get_db), settings: Settings = Depends(get_settings), ws_manager: ConnectionManager = Depends(get_ws_manager)) -> SessionStateResponse:
    """Move the room to any step of the lineup (for example back to a scene step), then on from there."""
    try:
        state = session_service.jump_to_step(conn, session_id, payload.question_id, settings.static_dir)
    except (SessionNotFoundError, InvalidStateTransitionError) as exc:
        raise _handle_domain_error(exc) from exc
    await _broadcast_session_and_stats(ws_manager, conn, state)
    return state


@router.post("/{session_id}/prev", response_model=SessionStateResponse, dependencies=[Depends(require_host_pin)])
async def prev_question_endpoint(session_id: str, conn: sqlite3.Connection = Depends(get_db), settings: Settings = Depends(get_settings), ws_manager: ConnectionManager = Depends(get_ws_manager)) -> SessionStateResponse:
    """Move back to the previous question (locked questions remain locked)."""
    try:
        state = session_service.prev_question(conn, session_id, settings.static_dir)
    except (SessionNotFoundError, InvalidStateTransitionError) as exc:
        raise _handle_domain_error(exc) from exc
    await _broadcast_session_and_stats(ws_manager, conn, state)
    return state


@router.post("/{session_id}/lock", response_model=SessionStateResponse, dependencies=[Depends(require_host_pin)])
async def lock_question_endpoint(session_id: str, conn: sqlite3.Connection = Depends(get_db), settings: Settings = Depends(get_settings), ws_manager: ConnectionManager = Depends(get_ws_manager)) -> SessionStateResponse:
    """Permanently lock the current question (idempotent)."""
    try:
        state = session_service.lock_current_question(conn, session_id, settings.static_dir)
    except (SessionNotFoundError, InvalidStateTransitionError) as exc:
        raise _handle_domain_error(exc) from exc
    await _broadcast_session_and_stats(ws_manager, conn, state)
    return state


@router.post("/{session_id}/end", response_model=SessionStateResponse, dependencies=[Depends(require_host_pin)])
async def end_session_endpoint(session_id: str, conn: sqlite3.Connection = Depends(get_db), settings: Settings = Depends(get_settings), ws_manager: ConnectionManager = Depends(get_ws_manager)) -> SessionStateResponse:
    """End the session permanently."""
    try:
        state = session_service.end_session(conn, session_id, settings.static_dir)
    except (SessionNotFoundError, InvalidStateTransitionError) as exc:
        raise _handle_domain_error(exc) from exc
    await _broadcast_session_and_stats(ws_manager, conn, state)
    return state
