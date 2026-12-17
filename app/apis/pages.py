"""HTML page serving routes and offline SVG QR code generator for Frontend 3 Views."""

import io
import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import FileResponse
import segno

from app.config import PROJECT_ROOT
from app.database import session_repo
from app.database.db import get_db

FRONTEND_DIR = PROJECT_ROOT / "frontend"

router = APIRouter(tags=["frontend"])


@router.get("/host", include_in_schema=False)
def host_page() -> FileResponse:
    """Serve the Host Control Panel HTML page."""
    return FileResponse(FRONTEND_DIR / "host.html")


@router.get("/s/{session_id}", include_in_schema=False)
def participant_page(session_id: str) -> FileResponse:
    """Serve the Participant Mobile HTML page."""
    _ = session_id
    return FileResponse(FRONTEND_DIR / "participant.html")


@router.get("/screen/{session_id}", include_in_schema=False)
def screen_page(session_id: str) -> FileResponse:
    """Serve the Big Screen pure-listener HTML page."""
    _ = session_id
    return FileResponse(FRONTEND_DIR / "screen.html")


@router.get("/combined", include_in_schema=False)
def combined_page() -> FileResponse:
    """Serve the combined summary: the big screen's end-of-session recap for ?sessions=<id>,<id> taken as one room."""
    return FileResponse(FRONTEND_DIR / "screen.html")


@router.get("/api/sessions/{session_id}/qr.svg")
def session_qr_svg(session_id: str, request: Request, conn: sqlite3.Connection = Depends(get_db)) -> Response:
    """Generate an offline SVG QR code pointing to the participant join URL."""
    if session_repo.get_session(conn, session_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Session '{session_id}' not found")

    join_url = f"{str(request.base_url).rstrip('/')}/s/{session_id}"
    qr = segno.make(join_url)
    buffer = io.BytesIO()
    qr.save(buffer, kind="svg", scale=6, border=2)
    return Response(content=buffer.getvalue(), media_type="image/svg+xml")
