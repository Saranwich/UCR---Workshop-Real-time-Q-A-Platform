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
    only_if_same: bool = False  # asked only of people whose answer is the same as at the previous level
    eligible_count: int  # participants whose parent answer reveals this follow-up
    answered_count: int  # of those, how many answered it
    results: QuestionResults | None
    small_group: bool = False  # big screen only: too few answered to show numbers without identifying people


class AgentResults(BaseModel):
    """How one agent type (an answer to the daily-routine question) answered the current question."""
    agent: int | None  # the routine choice's number (Agent 1, 2, ...); None = did not answer the routine question
    choice_id: str | None  # routine choice id; None as above
    label: str
    answered_count: int
    choice_counts: list[ChoiceCount] | None  # None on the big screen when the group is too small to show
    small_group: bool = False


class UnfinishedStep(BaseModel):
    question_id: str
    index: int  # numbered among question steps, as the room saw them
    text: str
    missing: int  # participants without a full answer (follow-ups they were asked included)


class UnfinishedResponse(BaseModel):
    """For the host's End button: who has not finished, so ending early is a choice, not an accident."""
    session_id: str
    total_participants: int
    steps: list[UnfinishedStep] = []  # asked questions someone has not finished
    not_asked: int = 0  # question steps the room has not reached yet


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
    live: bool = False  # a place question after the daily-routine one: the big screen shows its map while people answer
    # Hazard levels: of the participants who answered both this question and the one it is compared with,
    # how many changed their answer. None when the question has no comparison.
    changed_count: int | None = None
    compared_count: int | None = None
    # Questions after the daily-routine question: the answers split by agent type. Empty otherwise.
    by_agent: list[AgentResults] = []


class QuestionSummary(BaseModel):
    question_id: str
    index: int
    text: str
    answered_count: int
    results: QuestionResults
    follow_ups: list[FollowUpStats]
    by_agent: list[AgentResults] = []


class SessionSummaryResponse(BaseModel):
    session_id: str
    title: str
    questions: list[QuestionSummary]  # locked (revealed) main questions only, in order


class AgentLevel(BaseModel):
    question_id: str
    answered_count: int  # people of this agent type who answered this level
    counts: dict[str, int]  # place choice id -> people
    top: list[str]  # most chosen place ids (ties included); empty when nobody answered
    # Why they picked each place: place choice id -> its reasons, most given first, and how many of the people
    # there gave any reason (the base for each reason's share).
    reasons: dict[str, list["AgentReason"]] = {}
    reasoned: dict[str, int] = {}


class AgentReason(BaseModel):
    label: str  # the reason choice picked (movers' wording), or "อื่น ๆ" for a typed reason; factors are export-only
    count: int


AgentLevel.model_rebuild()


class AgentSummary(BaseModel):
    agent: int | None  # Agent 1, 2, ... (routine choice number); None = did not answer the routine question
    choice_id: str | None
    label: str
    people: int
    levels: list[AgentLevel]
    reasons: list[AgentReason]  # most given first
    # People who gave any reason, counted once per level: the base for each reason's share ("60% said ...").
    reasoned: int = 0


class SummaryLevel(BaseModel):
    question_id: str
    hazard: str  # e.g. "ความร้อน 1/3"; the question text when the level is not a known hazard level
    title: str


class SummaryPlace(BaseModel):
    choice_id: str
    label: str


class AgentSummaryResponse(BaseModel):
    """End-of-session recap by agent type: every locked question after the daily-routine question."""
    session_id: str
    title: str
    places: list[SummaryPlace]  # every place across the levels, in first-seen order (sets the colours)
    levels: list[SummaryLevel]
    agents: list[AgentSummary]


class WalkPerson(BaseModel):
    key: str  # stable per person on the screen; not the participant id, which would let others answer as them
    nickname: str
    avatar: str  # character preset, the same one their phone shows
    agent: str | None  # routine choice id, which gives the outfit colour; None if they skipped it
    from_place: str  # where they were at the previous level (the first place, home, at a hazard's first level)
    to_place: str
    reason: str | None  # why they are there: the first reason they ticked, or what they typed; None if not asked
    reasons: list[str] = []  # every reason they ticked, then what they typed
    answered: bool = True  # False: answered the level before but not this one yet, so still standing where they were
    pending: bool = False  # picked a place but has not finished the reason questions it brings up


class LobbyPerson(BaseModel):
    key: str  # the same key the walk uses for this person (never the participant id)
    nickname: str
    avatar: str  # character preset, the same one their phone shows


class WalkResponse(BaseModel):
    question_id: str
    first_level: bool = False  # no previous level to compare with: everyone starts at the first place (home)
    places: list[SummaryPlace]
    people: list[WalkPerson]
