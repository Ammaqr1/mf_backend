from datetime import datetime

from pydantic import BaseModel, ConfigDict


class PromptItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    type: str
    prompt: str | None = None  # None until a prompt has been written
    created_at: datetime | None = None
    updated_at: datetime | None = None


class PromptUpdate(BaseModel):
    prompt: str
