"""Business logic for anonymous participant onboarding, reconnect sync, and anti-bias responses."""

from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import uuid

from app.database import participant_repo, session_repo
from app.schemas.participant import (
    MyResponseDetail,
    ParticipantResponse,
    ParticipantStateResponse,
    SubmitResponseResult,
)
from app.services import session_service
from app.services.session_service import (
    STATUS_ENDED,
    STATUS_IN_PROGRESS,
    SessionNotFoundError,
)

QUESTION_TYPE_SINGLE = "single_choice"
QUESTION_TYPE_MULTI = "multi_select"
QUESTION_TYPE_FREE_TEXT = "free_text"
PARTICIPANT_ID_PREFIX = "p_"
PARTICIPANT_ID_HEX_LENGTH = 12


class ParticipantError(Exception):
    """Base domain exception for participant flow operations."""


class ParticipantNotFoundError(ParticipantError):
    """Raised when a participant does not exist in the specified session."""


class ResponseNotAllowedError(ParticipantError):
    """Raised when joining or answering violates session state or lock rules."""


class InvalidResponsePayloadError(ParticipantError):
    """Raised when a submitted answer does not match the question type or choices."""


def _utc_now() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def _to_participant_response(row: dict) -> ParticipantResponse:
    return ParticipantResponse(
        participant_id=row["id"],
        session_id=row["session_id"],
        age=row["age"],
        created_at=row["created_at"],
    )


def _to_my_response_detail(row: dict | None) -> MyResponseDetail | None:
    if row is None:
        return None
    return MyResponseDetail(
        question_id=row["question_id"],
        choice_ids=row["choice_ids"],
        answer_text=row["answer_text"],
        updated_at=row["updated_at"],
    )


def _validate_answer_for_question(question_type: str, valid_choice_ids: set[str], choice_ids: list[str] | None, answer_text: str | None) -> tuple[bool, list[str], str | None]:
    """Validate and normalize an answer payload against question type and valid choices.

    Returns (is_clear, normalized_choice_ids, normalized_answer_text).
    """
    normalized_choices = list(choice_ids) if choice_ids is not None else []
    cleaned_text = answer_text.strip() if answer_text is not None else ""
    has_text = bool(cleaned_text)

    if question_type == QUESTION_TYPE_FREE_TEXT:
        if normalized_choices:
            raise InvalidResponsePayloadError("free_text questions do not accept choice_ids")
        if not has_text:
            return True, [], None
        return False, [], cleaned_text

    if has_text:
        raise InvalidResponsePayloadError(f"{question_type} questions do not accept answer_text")

    if not normalized_choices:
        return True, [], None

    if question_type == QUESTION_TYPE_SINGLE and len(normalized_choices) > 1:
        raise InvalidResponsePayloadError("single_choice questions accept at most one choice_id")

    if len(set(normalized_choices)) != len(normalized_choices):
        raise InvalidResponsePayloadError("Duplicate choice_ids are not allowed")

    unknown_choices = [cid for cid in normalized_choices if cid not in valid_choice_ids]
    if unknown_choices:
        raise InvalidResponsePayloadError(f"Invalid choice_id(s) for this question: {', '.join(unknown_choices)}")

    return False, normalized_choices, None


def join_session(conn: sqlite3.Connection, session_id: str, age: int) -> ParticipantResponse:
    """Register an anonymous participant into a LOBBY or IN_PROGRESS session."""
    session = session_repo.get_session(conn, session_id)
    if session is None:
        raise SessionNotFoundError(f"Session '{session_id}' not found")
    if session["status"] == STATUS_ENDED:
        raise ResponseNotAllowedError("Cannot join a session that has already ended")

    participant_id = f"{PARTICIPANT_ID_PREFIX}{uuid.uuid4().hex[:PARTICIPANT_ID_HEX_LENGTH]}"
    row = participant_repo.create_participant(conn, participant_id, session_id, age, _utc_now())
    return _to_participant_response(row)


def get_participant_state(conn: sqlite3.Connection, session_id: str, participant_id: str, static_dir: Path) -> ParticipantStateResponse:
    """Return participant profile, current session state, and own response for the current question."""
    session_state = session_service.get_session_state(conn, session_id, static_dir)
    participant_row = participant_repo.get_participant_in_session(conn, session_id, participant_id)
    if participant_row is None:
        raise ParticipantNotFoundError(f"Participant '{participant_id}' not found in session '{session_id}'")

    my_response_row: dict | None = None
    if session_state.current_question_id is not None:
        my_response_row = participant_repo.get_response(
            conn,
            session_id,
            participant_id,
            session_state.current_question_id,
        )

    return ParticipantStateResponse(
        participant=_to_participant_response(participant_row),
        session=session_state,
        my_response=_to_my_response_detail(my_response_row),
    )


def submit_response(conn: sqlite3.Connection, session_id: str, participant_id: str, question_id: str, choice_ids: list[str] | None, answer_text: str | None) -> SubmitResponseResult:
    """Validate guards and question type, then atomically upsert or clear the participant's response."""
    session = session_repo.get_session(conn, session_id)
    if session is None:
        raise SessionNotFoundError(f"Session '{session_id}' not found")

    participant = participant_repo.get_participant_in_session(conn, session_id, participant_id)
    if participant is None:
        raise ParticipantNotFoundError(f"Participant '{participant_id}' not found in session '{session_id}'")

    if session["status"] != STATUS_IN_PROGRESS:
        raise ResponseNotAllowedError(f"Cannot submit responses while session is {session['status']}")

    if session["current_question_id"] != question_id:
        raise ResponseNotAllowedError("Responses are only accepted for the current active question")

    if participant_repo.is_question_locked(conn, session_id, question_id):
        raise ResponseNotAllowedError(f"Question '{question_id}' is permanently locked")

    question = participant_repo.get_question(conn, question_id)
    assert question is not None
    valid_choice_ids = {choice["id"] for choice in session_repo.list_choices_for_question(conn, question_id)}

    is_clear, normalized_choices, normalized_text = _validate_answer_for_question(
        question["type"],
        valid_choice_ids,
        choice_ids,
        answer_text,
    )

    if is_clear:
        participant_repo.delete_response(conn, session_id, participant_id, question_id)
        return SubmitResponseResult(question_id=question_id, my_response=None)

    saved_row = participant_repo.upsert_response(
        conn,
        session_id,
        participant_id,
        question_id,
        normalized_text,
        normalized_choices,
        _utc_now(),
    )
    return SubmitResponseResult(
        question_id=question_id,
        my_response=_to_my_response_detail(saved_row),
    )
