from typing import Any, Literal

from pydantic import BaseModel, Field


class DiffItem(BaseModel):
    diff_id: str
    layer: Literal["http", "postgres", "kafka"]
    target: str
    change_type: Literal["added", "removed", "modified", "status_changed"]
    old_value: Any = None
    new_value: Any = None
    triggering_request_id: str


class Review(BaseModel):
    diff_id: str
    label: Literal["INTENDED", "UNINTENDED", "UNSURE"]
    reason: str = Field(default="", max_length=500)


class AgentAnswer(BaseModel):
    reviews: list[Review]
    summary: str = Field(default="", max_length=1500)


class AgentResult(BaseModel):
    status: str
    reviews: list[Review] = Field(default_factory=list)
    summary: str = ""
    error: str = ""
    turns: int = 0
    tool_calls: int = 0
    tokens: int = 0
    seconds: float = 0.0
    trace: list[dict[str, Any]] = Field(default_factory=list)
