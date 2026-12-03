from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.schema import Prompt


async def get_prompt_text(db: AsyncSession, type_: str) -> str | None:
    """Prompt text saved for a type, or None if the type is missing or still empty."""
    text = (
        await db.execute(select(Prompt.prompt).where(Prompt.type == type_))
    ).scalar_one_or_none()
    return text.strip() if text and text.strip() else None
