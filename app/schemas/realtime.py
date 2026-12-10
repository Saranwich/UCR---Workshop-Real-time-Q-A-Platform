"""Pydantic schemas for real-time WebSocket events and statistics payloads."""

from typing import Literal

from pydantic import BaseModel


class ChoiceCount(BaseModel):
    choice_id: str
    label: str
    count: int


class QuestionResults(BaseModel):
    question_id: str
    question_type: Literal["single_choice", "multi_select", "free_text"]
    choice_counts: list[ChoiceCount]
    free_text_answers: list[str]


class SessionStatsResponse(BaseModel):
    session_id: str
    current_question_id: str | None = None
    total_participants: int
    answered_count: int
    results: QuestionResults | None = None
