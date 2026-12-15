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


class FollowUpStats(BaseModel):
    question_id: str
    text: str
    show_if: list[str]  # parent choice IDs that reveal this follow-up
    show_if_labels: list[str]
    only_if_changed: bool = False  # asked only of people whose answer differs from the previous level
    eligible_count: int  # participants whose parent answer reveals this follow-up
    answered_count: int  # of those, how many answered it
    results: QuestionResults | None
    small_group: bool = False  # big screen only: too few answered to show numbers without identifying people


class SessionStatsResponse(BaseModel):
    session_id: str
    current_question_id: str | None = None
    total_participants: int
    answered_count: int
    results: QuestionResults | None = None
    follow_ups: list[FollowUpStats] = []
    complete_count: int = 0  # participants who answered the question and every follow-up it revealed
    is_complete: bool = False  # everyone who joined is complete: safe to press Next
    revealed: bool = False  # current question is locked: the big screen may show its results
    # Hazard levels: of the participants who answered both this question and the one it is compared with,
    # how many changed their answer. None when the question has no comparison.
    changed_count: int | None = None
    compared_count: int | None = None


class QuestionSummary(BaseModel):
    question_id: str
    index: int
    text: str
    answered_count: int
    results: QuestionResults
    follow_ups: list[FollowUpStats]


class SessionSummaryResponse(BaseModel):
    session_id: str
    title: str
    questions: list[QuestionSummary]  # locked (revealed) main questions only, in order
