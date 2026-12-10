"""Service layer for assembling real-time session statistics from SQLite."""

import sqlite3

from app.database import participant_repo, session_repo, stats_repo
from app.schemas.realtime import ChoiceCount, QuestionResults, SessionStatsResponse
from app.services.participant_service import QUESTION_TYPE_FREE_TEXT
from app.services.session_service import SessionNotFoundError


def build_session_stats(conn: sqlite3.Connection, session_id: str) -> SessionStatsResponse:
    """Build current participant counts and aggregated question results for a session."""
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
    answered_count = stats_repo.count_responses_for_question(conn, session_id, current_q_id)

    if question["type"] == QUESTION_TYPE_FREE_TEXT:
        choice_counts: list[ChoiceCount] = []
        free_text_answers = stats_repo.list_free_text_answers(conn, session_id, current_q_id)
    else:
        raw_counts = stats_repo.list_choice_counts(conn, session_id, current_q_id)
        choice_counts = [ChoiceCount(**item) for item in raw_counts]
        free_text_answers = []

    return SessionStatsResponse(
        session_id=session_id,
        current_question_id=current_q_id,
        total_participants=total_participants,
        answered_count=answered_count,
        results=QuestionResults(
            question_id=current_q_id,
            question_type=question["type"],
            choice_counts=choice_counts,
            free_text_answers=free_text_answers,
        ),
    )
