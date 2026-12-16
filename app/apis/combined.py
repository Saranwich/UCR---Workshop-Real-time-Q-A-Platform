"""Several sessions (one per community) as one room, for the combined summary page (/combined?sessions=a,b)."""

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.database.db import get_db
from app.schemas.realtime import AgentSummaryResponse, WalkResponse
from app.services import stats_service
from app.services.session_service import SessionNotFoundError

router = APIRouter(prefix="/api/combined", tags=["combined"])


def _ids(sessions: str) -> list[str]:
    ids = list(dict.fromkeys(s.strip() for s in sessions.split(",") if s.strip()))
    if not ids:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No sessions given")
    return ids


@router.get("/agent-summary", response_model=AgentSummaryResponse)
def combined_agent_summary(sessions: str = Query(..., description="Session ids, comma separated"), hazard: str | None = None,
                           conn: sqlite3.Connection = Depends(get_db)) -> AgentSummaryResponse:
    """The recap by agent type of these sessions together, or of one ?hazard= (public, like each session's own)."""
    try:
        return stats_service.build_combined_agent_summary(conn, _ids(sessions), hazard)
    except SessionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/walk", response_model=WalkResponse)
def combined_walk(question: str, sessions: str = Query(..., description="Session ids, comma separated"),
                  conn: sqlite3.Connection = Depends(get_db)) -> WalkResponse:
    """Everyone from these sessions on one place question's map."""
    try:
        return stats_service.build_combined_walk(conn, _ids(sessions), question)
    except SessionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
