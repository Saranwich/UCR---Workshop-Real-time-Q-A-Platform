from pydantic import BaseModel, Field, field_validator
from typing import Literal

GroupCode = Literal["lf", "krt", "agency"]

class CreateSessionRequest(BaseModel):
    question_set_id: str
    title: str
    group_code: GroupCode | None = None  # None for a practice session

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
    label_from: dict[str, str] = {}  # place left at the level before -> wording for a mover from there

class FollowUpQuestionResponse(BaseModel):
    id: str
    order_index: int
    type: Literal["single_choice", "multi_select", "free_text"]
    text: str
    image_url: str | None = None
    choices: list[ChoiceResponse]
    show_if: list[str]  # parent choice IDs that reveal this follow-up
    only_if_changed: bool = False  # also requires the parent answer to differ from the compared question
    only_if_same: bool = False  # also requires the parent answer to equal the compared question's

class QuestionResponse(BaseModel):
    id: str
    order_index: int
    type: Literal["single_choice", "multi_select", "free_text", "scene"]
    text: str  # for a scene step: its title
    image_url: str | None = None
    choices: list[ChoiceResponse]
    follow_ups: list[FollowUpQuestionResponse] = []
    scene_url: str | None = None  # scene steps only, with {group} already replaced

class JumpRequest(BaseModel):
    question_id: str

class StepResponse(BaseModel):
    index: int
    id: str
    type: Literal["single_choice", "multi_select", "free_text", "scene"]
    text: str
    scene_url: str | None = None  # as stored, with {group} not yet filled in

class ReorderStepsRequest(BaseModel):
    question_ids: list[str] = Field(min_length=1)

class AddSceneRequest(BaseModel):
    text: str = Field(min_length=1, max_length=200)
    url: str = Field(min_length=1, max_length=1000)

class SessionStateResponse(BaseModel):
    id: str
    question_set_id: str
    title: str
    group_code: GroupCode | None = None
    status: Literal["LOBBY", "IN_PROGRESS", "ENDED"]
    current_question_id: str | None = None
    current_question_index: int | None = None
    total_questions: int
    is_current_question_locked: bool
    locked_question_ids: list[str]
    current_question: QuestionResponse | None = None
    updated_at: str
