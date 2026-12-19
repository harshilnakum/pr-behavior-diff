from typing import Any, Literal

from pydantic import BaseModel


class DiffItem(BaseModel):
    diff_id: str
    layer: Literal["http", "postgres", "kafka"]
    target: str
    change_type: Literal["added", "removed", "modified", "status_changed"]
    old_value: Any = None
    new_value: Any = None
    triggering_request_id: str
