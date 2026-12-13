from pydantic import BaseModel, field_validator
from typing import Literal

class CreateSessionRequest(BaseModel):
    question_set_id: str
    title: str

    @field_validator("question_set_id", "title")
    @classmethod
    def must_not_be_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field must not be empty")
        return cleaned

class ChoiceResponse(BaseModel):
    id: str
    order_index: int
    label: str
    image_url: str | None = None

class FollowUpQuestionResponse(BaseModel):
    id: str
    order_index: int
    type: Literal["single_choice", "multi_select", "free_text"]
    text: str
    image_url: str | None = None
    choices: list[ChoiceResponse]
    show_if: list[str]  # parent choice IDs that reveal this follow-up

class QuestionResponse(BaseModel):
    id: str
    order_index: int
    type: Literal["single_choice", "multi_select", "free_text"]
    text: str
    image_url: str | None = None
    choices: list[ChoiceResponse]
    follow_ups: list[FollowUpQuestionResponse] = []

class SessionStateResponse(BaseModel):
    id: str
    question_set_id: str
    title: str
    status: Literal["LOBBY", "IN_PROGRESS", "ENDED"]
    current_question_id: str | None = None
    current_question_index: int | None = None
    total_questions: int
    is_current_question_locked: bool
    locked_question_ids: list[str]
    current_question: QuestionResponse | None = None
    updated_at: str
