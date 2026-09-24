"""clarifier contracts, pure pydantic so engine and db speak one language."""

from __future__ import annotations

from pydantic import BaseModel, Field


class ClarifierQuestion(BaseModel):
    # one atomic question per step, nothing more
    step_index: int = Field(ge=0)
    question_text: str = Field(min_length=1)
    reasoning: str = ""
    options: list[str] = Field(default_factory=list, max_length=4)


class ConversationTurn(BaseModel):
    # a finished step, question plus what the user said
    step_index: int = Field(ge=0)
    question_text: str = Field(min_length=1)
    reasoning: str = ""
    options: list[str] = Field(default_factory=list)
    answer_text: str = ""


class TaskNode(BaseModel):
    # one atomic work item, deps are ids of other nodes
    id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    depends_on: list[str] = Field(default_factory=list)


class SpecResult(BaseModel):
    # final output of the interview, markdown plus task graph
    title: str = Field(min_length=1)
    spec_markdown: str = Field(min_length=1)
    task_tree: list[TaskNode] = Field(default_factory=list)


class LlmQuestionJson(BaseModel):
    # strict shape we demand from the model, parsed from raw text
    question: str = ""
    reasoning: str = ""
    options: list[str] = Field(default_factory=list, max_length=4)
    needs_more: bool = True
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
