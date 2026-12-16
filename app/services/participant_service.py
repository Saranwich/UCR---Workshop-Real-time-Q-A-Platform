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
    STATUS_LOBBY,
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


def follow_up_applies(follow_up: dict, picked: set[str], previous: set[str] | None) -> bool:
    """Whether a participant is asked a follow-up: their answer includes a trigger choice and, for an
    only-if-changed (only-if-same) follow-up, it differs from (equals) their answer to the earlier question it is
    compared with."""
    if not set(follow_up["show_if"]) & picked:
        return False
    if follow_up.get("only_if_changed"):
        return previous is not None and previous != picked
    if follow_up.get("only_if_same"):
        return previous is not None and previous == picked
    return True


def _previous_choice_ids(conn: sqlite3.Connection, session_id: str, participant_id: str, question: dict) -> set[str] | None:
    """The participant's choices on the question this one is compared with, or None if there is none."""
    compare_with = question.get("compare_with_question_id")
    if not compare_with:
        return None
    row = participant_repo.get_response(conn, session_id, participant_id, compare_with)
    return set(row["choice_ids"]) if row is not None else None


def _utc_now() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def _to_participant_response(row: dict) -> ParticipantResponse:
    return ParticipantResponse(
        participant_id=row["id"],
        session_id=row["session_id"],
        age=row["age"],
        nickname=row["nickname"],
        avatar=row["avatar"],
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

    # A multi-select question takes an optional typed "อื่น ๆ" next to its ticks; single choice does not.
    if has_text and question_type != QUESTION_TYPE_MULTI:
        raise InvalidResponsePayloadError(f"{question_type} questions do not accept answer_text")

    if not normalized_choices:
        return (False, [], cleaned_text) if has_text else (True, [], None)

    if question_type == QUESTION_TYPE_SINGLE and len(normalized_choices) > 1:
        raise InvalidResponsePayloadError("single_choice questions accept at most one choice_id")

    if len(set(normalized_choices)) != len(normalized_choices):
        raise InvalidResponsePayloadError("Duplicate choice_ids are not allowed")

    unknown_choices = [cid for cid in normalized_choices if cid not in valid_choice_ids]
    if unknown_choices:
        raise InvalidResponsePayloadError(f"Invalid choice_id(s) for this question: {', '.join(unknown_choices)}")

    return False, normalized_choices, cleaned_text or None


def join_session(conn: sqlite3.Connection, session_id: str, age: int, nickname: str | None = None, avatar: str | None = None) -> ParticipantResponse:
    """Register an anonymous participant into a LOBBY or IN_PROGRESS session."""
    session = session_repo.get_session(conn, session_id)
    if session is None:
        raise SessionNotFoundError(f"Session '{session_id}' not found")
    if session["status"] == STATUS_ENDED:
        raise ResponseNotAllowedError("Cannot join a session that has already ended")

    participant_id = f"{PARTICIPANT_ID_PREFIX}{uuid.uuid4().hex[:PARTICIPANT_ID_HEX_LENGTH]}"
    row = participant_repo.create_participant(conn, participant_id, session_id, age, _utc_now(), nickname, avatar)
    return _to_participant_response(row)


def get_participant_state(conn: sqlite3.Connection, session_id: str, participant_id: str, static_dir: Path) -> ParticipantStateResponse:
    """Return participant profile, current session state, and own response for the current question."""
    session_state = session_service.get_session_state(conn, session_id, static_dir)
    participant_row = participant_repo.get_participant_in_session(conn, session_id, participant_id)
    if participant_row is None:
        raise ParticipantNotFoundError(f"Participant '{participant_id}' not found in session '{session_id}'")

    my_response_row: dict | None = None
    follow_up_rows: list[dict] = []
    previous: set[str] | None = None
    prefill: dict[str, str] = {}
    if session_state.current_question_id is not None:
        current = participant_repo.get_question(conn, session_state.current_question_id)
        if current is not None:
            previous = _previous_choice_ids(conn, session_id, participant_id, current)
            prefill = _prefill(conn, session_id, participant_id, current)
        my_response_row = participant_repo.get_response(
            conn,
            session_id,
            participant_id,
            session_state.current_question_id,
        )
        for follow_up in session_state.current_question.follow_ups if session_state.current_question else []:
            row = participant_repo.get_response(conn, session_id, participant_id, follow_up.id)
            if row is not None:
                follow_up_rows.append(row)

    return ParticipantStateResponse(
        participant=_to_participant_response(participant_row),
        session=session_state,
        my_response=_to_my_response_detail(my_response_row),
        my_follow_up_responses=[_to_my_response_detail(row) for row in follow_up_rows],
        my_previous_choice_ids=sorted(previous) if previous is not None else None,
        my_routine_choice_id=participant_repo.get_routine_choice_id(conn, session_id, participant_id),
        my_prefill=prefill,
    )


def _prefill(conn: sqlite3.Connection, session_id: str, participant_id: str, question: dict) -> dict[str, str]:
    """For each typed follow-up of this level, what the participant typed for the follow-up shown for the same
    choices at the level it is compared with (e.g. "ไปที่ไหนคะ?" under "ไปที่อื่น"), so they need not type it again."""
    compare_with = question.get("compare_with_question_id")
    if not compare_with:
        return {}
    before = {
        frozenset(f["show_if"]): f["id"]
        for f in session_repo.list_follow_ups(conn, compare_with) if f["type"] == QUESTION_TYPE_FREE_TEXT and f["show_if"]
    }
    prefill = {}
    for f in session_repo.list_follow_ups(conn, question["id"]):
        earlier = before.get(frozenset(f["show_if"])) if f["type"] == QUESTION_TYPE_FREE_TEXT else None
        row = participant_repo.get_response(conn, session_id, participant_id, earlier) if earlier else None
        if row is not None and row["answer_text"]:
            prefill[f["id"]] = row["answer_text"]
    return prefill


def set_avatar(conn: sqlite3.Connection, session_id: str, participant_id: str, avatar: str) -> ParticipantResponse:
    """Change which preset character the participant's phone shows; only before the session starts."""
    session = session_repo.get_session(conn, session_id)
    if session is None:
        raise SessionNotFoundError(f"Session '{session_id}' not found")
    if session["status"] != STATUS_LOBBY:
        raise ResponseNotAllowedError("The character can only be changed before the session starts")
    if participant_repo.get_participant_in_session(conn, session_id, participant_id) is None:
        raise ParticipantNotFoundError(f"Participant '{participant_id}' not found in session '{session_id}'")
    participant_repo.set_avatar(conn, session_id, participant_id, avatar)
    row = participant_repo.get_participant_in_session(conn, session_id, participant_id)
    assert row is not None
    return _to_participant_response(row)


def submit_response(conn: sqlite3.Connection, session_id: str, participant_id: str, question_id: str, choice_ids: list[str] | None,
                    answer_text: str | None, skip: bool = False) -> SubmitResponseResult:
    """Validate guards and question type, then atomically upsert or clear the participant's response.
    skip: a follow-up ("why?", "where?") sent empty is kept as answered with nothing, so the step counts as done
    and the phone moves on; the main question cannot be skipped."""
    session = session_repo.get_session(conn, session_id)
    if session is None:
        raise SessionNotFoundError(f"Session '{session_id}' not found")

    participant = participant_repo.get_participant_in_session(conn, session_id, participant_id)
    if participant is None:
        raise ParticipantNotFoundError(f"Participant '{participant_id}' not found in session '{session_id}'")

    if session["status"] != STATUS_IN_PROGRESS:
        raise ResponseNotAllowedError(f"Cannot submit responses while session is {session['status']}")

    current_q_id = session["current_question_id"]
    question = participant_repo.get_question(conn, question_id)
    is_follow_up = question is not None and current_q_id is not None and question["parent_question_id"] == current_q_id
    if current_q_id != question_id and not is_follow_up:
        raise ResponseNotAllowedError("Responses are only accepted for the current active question or its follow-ups")

    # A follow-up shares its parent's lock: locking the current question closes the whole step.
    if participant_repo.is_question_locked(conn, session_id, current_q_id):
        raise ResponseNotAllowedError(f"Question '{current_q_id}' is permanently locked")

    assert question is not None
    if question["type"] == "scene":
        raise ResponseNotAllowedError("A scene step takes no answers")
    if is_follow_up:
        parent = participant_repo.get_question(conn, current_q_id)
        assert parent is not None
        parent_response = participant_repo.get_response(conn, session_id, participant_id, current_q_id)
        follow_up = next(f for f in session_repo.list_follow_ups(conn, current_q_id) if f["id"] == question_id)
        previous = _previous_choice_ids(conn, session_id, participant_id, parent)
        if parent_response is None or not follow_up_applies(follow_up, set(parent_response["choice_ids"]), previous):
            raise ResponseNotAllowedError("This follow-up only applies to participants whose answer to the current question reveals it")
    valid_choice_ids = {choice["id"] for choice in session_repo.list_choices_for_question(conn, question_id)}

    is_clear, normalized_choices, normalized_text = _validate_answer_for_question(
        question["type"],
        valid_choice_ids,
        choice_ids,
        answer_text,
    )

    # Changing the main answer removes the follow-up answers it no longer reveals.
    stale: list[str] = []
    if not is_follow_up:
        previous = _previous_choice_ids(conn, session_id, participant_id, question)
        stale = [
            follow_up["id"]
            for follow_up in session_repo.list_follow_ups(conn, question_id)
            if not follow_up_applies(follow_up, set(normalized_choices), previous)
        ]

    if is_clear and skip and is_follow_up:
        is_clear = False  # skipped: an empty answer, not a cleared one

    if is_clear:
        participant_repo.delete_response(conn, session_id, participant_id, question_id, stale)
        return SubmitResponseResult(question_id=question_id, my_response=None)

    saved_row = participant_repo.upsert_response(
        conn,
        session_id,
        participant_id,
        question_id,
        normalized_text,
        normalized_choices,
        _utc_now(),
        stale,
    )
    return SubmitResponseResult(
        question_id=question_id,
        my_response=_to_my_response_detail(saved_row),
    )
