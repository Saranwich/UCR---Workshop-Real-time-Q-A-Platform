"""Pydantic schemas for Participant Onboarding, State Sync, and Response API."""

from pydantic import BaseModel, Field, field_validator

from app.schemas.session import SessionStateResponse

MIN_PARTICIPANT_AGE = 1
MAX_PARTICIPANT_AGE = 119
MAX_NICKNAME_LENGTH = 30
# Preset characters drawn on the phone (frontend/avatar.js keeps the same ids).
AVATAR_IDS = ("short", "bun", "long", "cap", "hat", "glasses")


def _known_avatar(value: str | None) -> str | None:
    if value is not None and value not in AVATAR_IDS:
        raise ValueError(f"avatar must be one of {', '.join(AVATAR_IDS)}")
    return value


class JoinSessionRequest(BaseModel):
    age: int = Field(ge=MIN_PARTICIPANT_AGE, le=MAX_PARTICIPANT_AGE)
    # Asked on the join form; optional here so older clients can still join. Blank becomes None.
    nickname: str | None = Field(default=None, max_length=MAX_NICKNAME_LENGTH)
    avatar: str | None = None

    @field_validator("nickname")
    @classmethod
    def blank_nickname_is_none(cls, value: str | None) -> str | None:
        cleaned = value.strip() if value is not None else ""
        return cleaned or None

    _check_avatar = field_validator("avatar")(_known_avatar)


class SetAvatarRequest(BaseModel):
    avatar: str

    _check_avatar = field_validator("avatar")(_known_avatar)


class ParticipantResponse(BaseModel):
    participant_id: str
    session_id: str
    age: int
    nickname: str | None = None
    avatar: str | None = None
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
    # The participant's choice on the daily-routine question (their agent type); None until they answer it.
    my_routine_choice_id: str | None = None
    # Typed follow-ups ("ไปที่ไหนคะ?") filled in with what they typed for the same follow-up at the level before:
    # follow-up id -> text. The phone puts it in the box to keep or change, so it need not be typed again.
    my_prefill: dict[str, str] = {}


class SubmitResponseRequest(BaseModel):
    participant_id: str
    question_id: str
    choice_ids: list[str] | None = None
    answer_text: str | None = None
    skip: bool = False  # a follow-up sent with nothing filled in: saved as answered with nothing, so the phone moves on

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
