import re
from datetime import datetime

from pydantic import BaseModel, ConfigDict, field_validator

_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


class LabelItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    color: str
    created_at: datetime | None = None


class LabelCreate(BaseModel):
    name: str
    color: str = "#6366f1"

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = v.strip()
        if not 1 <= len(v) <= 40:
            raise ValueError("Label name must be 1-40 characters")
        return v

    @field_validator("color")
    @classmethod
    def _color(cls, v: str) -> str:
        if not _HEX.match(v):
            raise ValueError("Color must be a hex value like #6366f1")
        return v


class InvestorLabelsUpdate(BaseModel):
    label_ids: list[str]
