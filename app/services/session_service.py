"""Business logic and state machine rules for the Host-Paced Session Engine."""

from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import uuid

from app.database import session_repo
from app.database.db import resolve_image_url
from app.schemas.session import ChoiceResponse, FollowUpQuestionResponse, QuestionResponse, SessionStateResponse, StepResponse
from app.services.reason_wording import label_from

STATUS_LOBBY = "LOBBY"
STATUS_IN_PROGRESS = "IN_PROGRESS"
STATUS_ENDED = "ENDED"
TYPE_SCENE = "scene"


class SessionError(Exception):
    """Base domain exception for session engine operations."""


class SessionNotFoundError(SessionError):
    """Raised when a requested session ID does not exist."""


class QuestionSetNotFoundError(SessionError):
    """Raised when a requested question set ID does not exist."""


class EmptyQuestionSetError(SessionError):
    """Raised when attempting to start a session with zero questions."""


class InvalidStateTransitionError(SessionError):
    """Raised when an action violates the session state machine or bounds."""


class InvalidLineupError(SessionError):
    """Raised when a lineup edit names the wrong steps or a bad scene link."""


def _utc_now() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def _require_session(conn: sqlite3.Connection, session_id: str) -> dict:
    """Load a session or raise SessionNotFoundError."""
    session = session_repo.get_session(conn, session_id)
    if session is None:
        raise SessionNotFoundError(f"Session '{session_id}' not found")
    return session


def _choice_responses(conn: sqlite3.Connection, question_id: str, static_dir: Path) -> list[ChoiceResponse]:
    return [
        ChoiceResponse(
            id=choice["id"],
            order_index=choice["order_index"],
            label=choice["label"],
            image_url=resolve_image_url(choice["image_path"], static_dir, f"{question_id}:{choice['id']}"),
            label_from=label_from(question_id, choice["id"]),
        )
        for choice in session_repo.list_choices_for_question(conn, question_id)
    ]


def _follow_up_responses(conn: sqlite3.Connection, question_id: str, static_dir: Path) -> list[FollowUpQuestionResponse]:
    return [
        FollowUpQuestionResponse(
            id=follow_up["id"],
            order_index=follow_up["order_index"],
            type=follow_up["type"],
            text=follow_up["text"],
            image_url=resolve_image_url(follow_up["image_path"], static_dir, follow_up["id"]),
            choices=_choice_responses(conn, follow_up["id"], static_dir),
            show_if=follow_up["show_if"],
            only_if_changed=bool(follow_up["only_if_changed"]),
            only_if_same=bool(follow_up["only_if_same"]),
        )
        for follow_up in session_repo.list_follow_ups(conn, question_id)
    ]


def scene_url_for(question: dict, group_code: str | None) -> str | None:
    """A scene step's link for one session: {group} becomes the session's group (empty for a practice session)."""
    if question["type"] != TYPE_SCENE or not question.get("scene_url"):
        return None
    return question["scene_url"].replace("{group}", group_code or "")


def _build_session_state(conn: sqlite3.Connection, session_id: str, static_dir: Path) -> SessionStateResponse:
    """Assemble the canonical SessionStateResponse directly from SQLite."""
    session = _require_session(conn, session_id)
    questions = session_repo.list_questions_for_set(conn, session["question_set_id"])
    locked_ids = session_repo.list_locked_question_ids(conn, session_id)

    current_q_id = session["current_question_id"]
    current_q_response: QuestionResponse | None = None
    current_q_index: int | None = None

    if current_q_id is not None:
        for position, question in enumerate(questions, start=1):
            if question["id"] == current_q_id:
                current_q_index = position
                choices = _choice_responses(conn, current_q_id, static_dir)
                current_q_response = QuestionResponse(
                    id=question["id"],
                    order_index=question["order_index"],
                    type=question["type"],
                    text=question["text"],
                    image_url=resolve_image_url(question["image_path"], static_dir, current_q_id),
                    choices=choices,
                    follow_ups=_follow_up_responses(conn, current_q_id, static_dir),
                    scene_url=scene_url_for(question, session["group_code"]),
                )
                break

    return SessionStateResponse(
        id=session["id"],
        question_set_id=session["question_set_id"],
        title=session["title"],
        group_code=session["group_code"],
        status=session["status"],
        current_question_id=current_q_id,
        current_question_index=current_q_index,
        total_questions=len(questions),
        is_current_question_locked=(current_q_id in locked_ids) if current_q_id is not None else False,
        locked_question_ids=locked_ids,
        current_question=current_q_response,
        updated_at=session["updated_at"],
    )


def create_session(conn: sqlite3.Connection, question_set_id: str, title: str, static_dir: Path, group_code: str | None = None) -> SessionStateResponse:
    """Create a new session in LOBBY state for an existing question set."""
    if not session_repo.question_set_exists(conn, question_set_id):
        raise QuestionSetNotFoundError(f"Question set '{question_set_id}' not found")

    session_id = uuid.uuid4().hex[:8]
    session_repo.create_session(conn, session_id, question_set_id, title, _utc_now(), group_code)
    return _build_session_state(conn, session_id, static_dir)


def get_session_state(conn: sqlite3.Connection, session_id: str, static_dir: Path) -> SessionStateResponse:
    """Read the current persisted state of a session."""
    return _build_session_state(conn, session_id, static_dir)


def start_session(conn: sqlite3.Connection, session_id: str, static_dir: Path) -> SessionStateResponse:
    """Transition a session from LOBBY to IN_PROGRESS on its first question."""
    session = _require_session(conn, session_id)
    if session["status"] != STATUS_LOBBY:
        raise InvalidStateTransitionError(f"Cannot start session from status '{session['status']}'")

    questions = session_repo.list_questions_for_set(conn, session["question_set_id"])
    if not questions:
        raise EmptyQuestionSetError(f"Question set '{session['question_set_id']}' has no questions")

    session_repo.update_session_state(conn, session_id, STATUS_IN_PROGRESS, questions[0]["id"], _utc_now())
    return _build_session_state(conn, session_id, static_dir)


def _step_question(conn: sqlite3.Connection, session_id: str, static_dir: Path, delta: int) -> SessionStateResponse:
    """Move current_question_id forward (+1) or backward (-1) within IN_PROGRESS."""
    session = _require_session(conn, session_id)
    if session["status"] != STATUS_IN_PROGRESS:
        raise InvalidStateTransitionError(f"Cannot change question while session is '{session['status']}'")

    questions = session_repo.list_questions_for_set(conn, session["question_set_id"])
    question_ids = [q["id"] for q in questions]
    current_q_id = session["current_question_id"]
    if current_q_id not in question_ids:
        raise InvalidStateTransitionError("Session has no valid current question")

    target_idx = question_ids.index(current_q_id) + delta
    if target_idx < 0:
        raise InvalidStateTransitionError("Already at the first question")
    if target_idx >= len(question_ids):
        raise InvalidStateTransitionError("Already at the last question; call /end to finish the session")

    session_repo.update_session_state(conn, session_id, STATUS_IN_PROGRESS, question_ids[target_idx], _utc_now())
    return _build_session_state(conn, session_id, static_dir)


def next_question(conn: sqlite3.Connection, session_id: str, static_dir: Path) -> SessionStateResponse:
    """Advance to the next question in an IN_PROGRESS session."""
    return _step_question(conn, session_id, static_dir, delta=1)


def prev_question(conn: sqlite3.Connection, session_id: str, static_dir: Path) -> SessionStateResponse:
    """Move back to the previous question in an IN_PROGRESS session (locked questions remain locked)."""
    return _step_question(conn, session_id, static_dir, delta=-1)


def jump_to_step(conn: sqlite3.Connection, session_id: str, question_id: str, static_dir: Path) -> SessionStateResponse:
    """Move the room to any step of the lineup, out of order (locked questions stay locked)."""
    session = _require_session(conn, session_id)
    if session["status"] != STATUS_IN_PROGRESS:
        raise InvalidStateTransitionError(f"Cannot change step while session is '{session['status']}'")
    step_ids = [q["id"] for q in session_repo.list_questions_for_set(conn, session["question_set_id"])]
    if question_id not in step_ids:
        raise InvalidStateTransitionError(f"'{question_id}' is not a step of this session's lineup")

    session_repo.update_session_state(conn, session_id, STATUS_IN_PROGRESS, question_id, _utc_now())
    return _build_session_state(conn, session_id, static_dir)


def list_steps(conn: sqlite3.Connection, session_id: str) -> list[StepResponse]:
    """The session's lineup in order, for the host's jump list."""
    session = _require_session(conn, session_id)
    return [
        StepResponse(index=index, id=q["id"], type=q["type"], text=q["text"], scene_url=q.get("scene_url"))
        for index, q in enumerate(session_repo.list_questions_for_set(conn, session["question_set_id"]), start=1)
    ]


def list_scene_urls(conn: sqlite3.Connection, session_id: str) -> list[str]:
    """Every scene link of the session's lineup, in order and without repeats, so the big screen can load them ahead."""
    session = _require_session(conn, session_id)
    urls = (scene_url_for(q, session["group_code"]) for q in session_repo.list_questions_for_set(conn, session["question_set_id"]))
    return list(dict.fromkeys(url for url in urls if url))


def _check_scene_url(url: str) -> str:
    """A scene link is a page on this server ("/static/...") or an http(s) address; nothing else goes in the iframe."""
    url = url.strip()
    if url.startswith("/") and not url.startswith("//"):
        return url
    if url.startswith(("http://", "https://")):
        return url
    raise InvalidLineupError("ลิงก์หน้าฉากต้องขึ้นต้นด้วย / (หน้าในแอปนี้) หรือ http:// หรือ https://")


def reorder_steps(conn: sqlite3.Connection, session_id: str, question_ids: list[str]) -> str:
    """Put the lineup of the session's question set in the given order; follow-ups stay right after their question.

    The order belongs to the question set, so every session using that set follows it. Returns the set id.
    """
    session = _require_session(conn, session_id)
    set_id = session["question_set_id"]
    rows = session_repo.list_all_questions_for_set(conn, set_id)
    step_ids = [r["id"] for r in rows if r["parent_question_id"] is None]
    if len(question_ids) != len(set(question_ids)) or set(question_ids) != set(step_ids):
        raise InvalidLineupError("ลำดับใหม่ต้องมีทุกขั้นของชุดนี้ ขั้นละครั้ง (ลองรีเฟรชหน้าแล้วลากใหม่)")
    children: dict[str, list[str]] = {}
    for r in rows:
        if r["parent_question_id"] is not None:
            children.setdefault(r["parent_question_id"], []).append(r["id"])
    ordered: list[str] = []
    for step_id in question_ids:
        ordered.append(step_id)
        ordered.extend(children.get(step_id, []))
    session_repo.renumber_questions(conn, ordered)
    return set_id


def add_scene_step(conn: sqlite3.Connection, session_id: str, text: str, url: str) -> str:
    """Append a scene step (a page shown in the big screen's iframe) to the end of the lineup. Returns the set id."""
    session = _require_session(conn, session_id)
    text = text.strip()
    if not text:
        raise InvalidLineupError("ใส่ชื่อฉากด้วย")
    session_repo.insert_scene_step(conn, f"scene_{uuid.uuid4().hex[:8]}", session["question_set_id"], text, _check_scene_url(url))
    return session["question_set_id"]


def remove_scene_step(conn: sqlite3.Connection, session_id: str, question_id: str) -> str:
    """Remove a scene step from the lineup, unless a running session is showing it right now. Returns the set id."""
    session = _require_session(conn, session_id)
    set_id = session["question_set_id"]
    steps = {q["id"]: q for q in session_repo.list_questions_for_set(conn, set_id)}
    step = steps.get(question_id)
    if step is None or step["type"] != TYPE_SCENE:
        raise InvalidLineupError("ลบได้เฉพาะขั้นฉาก คำถามลบไม่ได้เพราะอาจมีคำตอบแล้ว")
    if any(s["current_question_id"] == question_id for s in session_repo.list_open_sessions_for_set(conn, set_id)):
        raise InvalidStateTransitionError("มี session กำลังเปิดฉากนี้อยู่ ไปขั้นอื่นก่อนแล้วค่อยลบ")
    if len(steps) == 1:
        raise InvalidLineupError("ลบไม่ได้ เพราะจะไม่เหลือขั้นในลำดับเลย")
    session_repo.delete_scene_step(conn, question_id)
    return set_id


def open_session_ids_for_set(conn: sqlite3.Connection, question_set_id: str) -> list[str]:
    """Sessions that follow this set's lineup and are not over, to tell them the lineup changed."""
    return [s["id"] for s in session_repo.list_open_sessions_for_set(conn, question_set_id)]


def lock_current_question(conn: sqlite3.Connection, session_id: str, static_dir: Path) -> SessionStateResponse:
    """Permanently lock the current question (idempotent)."""
    session = _require_session(conn, session_id)
    if session["status"] != STATUS_IN_PROGRESS:
        raise InvalidStateTransitionError(f"Cannot lock question while session is '{session['status']}'")

    current_q_id = session["current_question_id"]
    if current_q_id is None:
        raise InvalidStateTransitionError("Session has no active question to lock")
    current = session_repo.list_questions_for_set(conn, session["question_set_id"])
    if any(q["id"] == current_q_id and q["type"] == TYPE_SCENE for q in current):
        raise InvalidStateTransitionError("A scene step has no answers to lock")

    session_repo.lock_question(conn, session_id, current_q_id, _utc_now())
    return _build_session_state(conn, session_id, static_dir)


def end_session(conn: sqlite3.Connection, session_id: str, static_dir: Path) -> SessionStateResponse:
    """Transition a session from LOBBY or IN_PROGRESS to terminal ENDED state."""
    session = _require_session(conn, session_id)
    if session["status"] == STATUS_ENDED:
        raise InvalidStateTransitionError("Session is already ENDED")

    session_repo.update_session_state(conn, session_id, STATUS_ENDED, session["current_question_id"], _utc_now())
    return _build_session_state(conn, session_id, static_dir)

