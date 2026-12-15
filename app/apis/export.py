"""Host-only routes for the model export (a zip of CSV files) and the note-taker's discussion notes."""

from datetime import datetime
import io
import sqlite3
import zipfile

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field

from app.apis.sessions import require_host_pin
from app.database.db import get_db
from app.services import export_service, notes_service
from app.services.export_service import ExportNotSupportedError
from app.services.notes_service import InvalidNoteError
from app.services.session_service import SessionNotFoundError

router = APIRouter(tags=["export"], dependencies=[Depends(require_host_pin)])


class AddNoteRequest(BaseModel):
    tag: str
    text: str = Field(min_length=1, max_length=2000)


def _error(exc: Exception) -> HTTPException:
    if isinstance(exc, SessionNotFoundError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.get("/api/export")
def export_endpoint(sessions: str = Query(..., description="Session ids, comma separated"), conn: sqlite3.Connection = Depends(get_db)) -> Response:
    """The model's files for these sessions combined, as one zip."""
    session_ids = list(dict.fromkeys(s.strip() for s in sessions.split(",") if s.strip()))
    try:
        files = export_service.build_export(conn, session_ids)
    except (SessionNotFoundError, ExportNotSupportedError) as exc:
        raise _error(exc) from exc
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    name = f"ucr-export-{datetime.now().strftime('%Y%m%d-%H%M')}.zip"
    return Response(buffer.getvalue(), media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/api/sessions/{session_id}/notes")
def list_notes_endpoint(session_id: str, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """The session's notes, newest first, and the tags to pick from."""
    try:
        return {"tags": export_service.NOTE_TAGS, "notes": notes_service.list_notes(conn, session_id)}
    except SessionNotFoundError as exc:
        raise _error(exc) from exc


@router.post("/api/sessions/{session_id}/notes", status_code=status.HTTP_201_CREATED)
def add_note_endpoint(session_id: str, payload: AddNoteRequest, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Save a note on the step on screen now (never shown on the big screen)."""
    try:
        return {"tags": export_service.NOTE_TAGS, "notes": notes_service.add_note(conn, session_id, payload.tag, payload.text)}
    except (SessionNotFoundError, InvalidNoteError) as exc:
        raise _error(exc) from exc


@router.delete("/api/sessions/{session_id}/notes/{note_id}")
def delete_note_endpoint(session_id: str, note_id: int, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    try:
        return {"tags": export_service.NOTE_TAGS, "notes": notes_service.delete_note(conn, session_id, note_id)}
    except (SessionNotFoundError, InvalidNoteError) as exc:
        raise _error(exc) from exc
