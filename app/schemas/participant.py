"""Pydantic schemas for Participant Onboarding, State Sync, and Response API."""

from pydantic import BaseModel, Field, field_validator

from app.schemas.session import SessionStateResponse

MIN_PARTICIPANT_AGE = 1
MAX_PARTICIPANT_AGE = 119


class JoinSessionRequest(BaseModel):
    age: int = Field(ge=MIN_PARTICIPANT_AGE, le=MAX_PARTICIPANT_AGE)


class ParticipantResponse(BaseModel):
    participant_id: str
    session_id: str
    age: int
    created_at: str


class MyResponseDetail(BaseModel):
    question_id: str
    choice_ids: list[str]
    answer_text: str | None = None
    updated_at: str


class ParticipantStateResponse(BaseModel):
    participant: ParticipantResponse
    session: SessionStateResponse
    my_response: MyResponseDetail | None = None
    my_follow_up_responses: list[MyResponseDetail] = []
    # The participant's choices on the earlier question the current one is compared with (hazard levels);
    # None when the question has no comparison or they did not answer it.
    my_previous_choice_ids: list[str] | None = None


class SubmitResponseRequest(BaseModel):
    participant_id: str
    question_id: str
    choice_ids: list[str] | None = None
    answer_text: str | None = None

    @field_validator("participant_id", "question_id")
    @classmethod
    def must_not_be_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field must not be empty")
        return cleaned


class SubmitResponseResult(BaseModel):
    question_id: str
    my_response: MyResponseDetail | None = None
