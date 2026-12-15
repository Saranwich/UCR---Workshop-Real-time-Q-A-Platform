"""Service layer for assembling real-time session statistics from SQLite."""

import sqlite3

from app.database import participant_repo, session_repo, stats_repo
from app.schemas.realtime import ChoiceCount, FollowUpStats, QuestionResults, QuestionSummary, SessionStatsResponse, SessionSummaryResponse
from app.services.participant_service import QUESTION_TYPE_FREE_TEXT, follow_up_applies
from app.services.session_service import SessionNotFoundError


# The big screen needs no PIN, so anyone in the room can open it. It only gets results once the host
# locks the question, and a follow-up answered by fewer people than this shows no numbers.
MIN_GROUP_TO_SHOW = 3


def _question_stats(conn: sqlite3.Connection, session_id: str, question: dict) -> tuple[int, QuestionResults, list[FollowUpStats], set[str]]:
    """Return (answered_count, results, follow-up stats, IDs of participants complete on this question)."""
    question_id = question["id"]
    answered_count = stats_repo.count_responses_for_question(conn, session_id, question_id)

    # Follow-ups: who was asked (parent answer includes a trigger) and who answered.
    chosen = stats_repo.list_chosen_choice_ids(conn, session_id, question_id)
    compare_with = question.get("compare_with_question_id")
    previous = stats_repo.list_chosen_choice_ids(conn, session_id, compare_with) if compare_with else {}
    labels = {choice["id"]: choice["label"] for choice in session_repo.list_choices_for_question(conn, question_id)}
    complete = stats_repo.list_responder_ids(conn, session_id, question_id)
    follow_ups: list[FollowUpStats] = []
    for follow_up in session_repo.list_follow_ups(conn, question_id):
        eligible = {pid for pid, picked in chosen.items() if follow_up_applies(follow_up, picked, previous.get(pid))}
        answered = stats_repo.list_responder_ids(conn, session_id, follow_up["id"]) & eligible
        complete -= eligible - answered
        follow_ups.append(FollowUpStats(
            question_id=follow_up["id"],
            text=follow_up["text"].replace("{previous}", "…"),  # filled per person on the phone only
            show_if=follow_up["show_if"],
            show_if_labels=[labels[cid] for cid in follow_up["show_if"] if cid in labels],
            only_if_changed=bool(follow_up["only_if_changed"]),
            eligible_count=len(eligible),
            answered_count=len(answered),
            results=_question_results(conn, session_id, follow_up),
        ))
    return answered_count, _question_results(conn, session_id, question), follow_ups, complete


def build_session_stats(conn: sqlite3.Connection, session_id: str) -> SessionStatsResponse:
    """Build current participant counts and aggregated question results for a session (host view)."""
    session = session_repo.get_session(conn, session_id)
    if session is None:
        raise SessionNotFoundError(f"Session '{session_id}' not found")

    total_participants = stats_repo.count_participants(conn, session_id)
    current_q_id = session["current_question_id"]

    if current_q_id is None:
        return SessionStatsResponse(
            session_id=session_id,
            current_question_id=None,
            total_participants=total_participants,
            answered_count=0,
            results=None,
        )

    question = participant_repo.get_question(conn, current_q_id)
    assert question is not None
    if question["type"] == "scene":  # nothing to answer: no results, no completion
        return SessionStatsResponse(
            session_id=session_id,
            current_question_id=current_q_id,
            total_participants=total_participants,
            answered_count=0,
            results=None,
        )
    answered_count, results, follow_ups, complete = _question_stats(conn, session_id, question)
    changed_count, compared_count = _changed_counts(conn, session_id, question)

    return SessionStatsResponse(
        session_id=session_id,
        current_question_id=current_q_id,
        total_participants=total_participants,
        answered_count=answered_count,
        results=results,
        follow_ups=follow_ups,
        complete_count=len(complete),
        is_complete=total_participants > 0 and len(complete) >= total_participants,
        revealed=participant_repo.is_question_locked(conn, session_id, current_q_id),
        changed_count=changed_count,
        compared_count=compared_count,
    )


def _changed_counts(conn: sqlite3.Connection, session_id: str, question: dict) -> tuple[int | None, int | None]:
    """(changed, compared): of the people who answered this question and the one it is compared with, how many differ."""
    compare_with = question.get("compare_with_question_id")
    if not compare_with:
        return None, None
    now = stats_repo.list_chosen_choice_ids(conn, session_id, question["id"])
    before = stats_repo.list_chosen_choice_ids(conn, session_id, compare_with)
    both = now.keys() & before.keys()
    return sum(1 for pid in both if now[pid] != before[pid]), len(both)


def _screen_follow_ups(follow_ups: list[FollowUpStats]) -> list[FollowUpStats]:
    return [
        f.model_copy(update={"results": None, "small_group": True}) if f.answered_count < MIN_GROUP_TO_SHOW else f
        for f in follow_ups
    ]


async def broadcast(ws_manager, conn: sqlite3.Connection, session_id: str) -> None:
    """Broadcast fresh stats: everything to the host, the big-screen copy to screens."""
    stats = build_session_stats(conn, session_id)
    await ws_manager.broadcast_stats(session_id, stats, for_screen(stats))


def for_screen(stats: SessionStatsResponse) -> SessionStatsResponse:
    """Big-screen copy of the host stats: counts only until the question is locked, small follow-ups hidden."""
    if not stats.revealed:
        return stats.model_copy(update={"results": None, "follow_ups": [], "changed_count": None, "compared_count": None})
    return stats.model_copy(update={"follow_ups": _screen_follow_ups(stats.follow_ups)})


def build_summary(conn: sqlite3.Connection, session_id: str) -> SessionSummaryResponse:
    """Results of every locked main question, with the same rules as the big screen."""
    session = session_repo.get_session(conn, session_id)
    if session is None:
        raise SessionNotFoundError(f"Session '{session_id}' not found")
    locked = set(session_repo.list_locked_question_ids(conn, session_id))
    questions = []
    asked = [q for q in session_repo.list_questions_for_set(conn, session["question_set_id"]) if q["type"] != "scene"]
    for index, question in enumerate(asked, start=1):  # numbered among question steps, as the room saw them
        if question["id"] not in locked:
            continue
        answered_count, results, follow_ups, _ = _question_stats(conn, session_id, question)
        questions.append(QuestionSummary(
            question_id=question["id"],
            index=index,
            text=question["text"],
            answered_count=answered_count,
            results=results,
            follow_ups=_screen_follow_ups(follow_ups),
        ))
    return SessionSummaryResponse(session_id=session_id, title=session["title"], questions=questions)


def _question_results(conn: sqlite3.Connection, session_id: str, question: dict) -> QuestionResults:
    if question["type"] == QUESTION_TYPE_FREE_TEXT:
        choice_counts: list[ChoiceCount] = []
        free_text_answers = stats_repo.list_free_text_answers(conn, session_id, question["id"])
    else:
        raw_counts = stats_repo.list_choice_counts(conn, session_id, question["id"])
        choice_counts = [ChoiceCount(**item) for item in raw_counts]
        free_text_answers = []
    return QuestionResults(
        question_id=question["id"],
        question_type=question["type"],
        choice_counts=choice_counts,
        free_text_answers=free_text_answers,
    )
