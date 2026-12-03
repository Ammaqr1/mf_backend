from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints.admin import require_admin
from app.core.dependecies import get_current_user
from app.db.db import get_db
from app.db.schema import Prompt
from app.schemas.prompts import PromptItem, PromptUpdate

router = APIRouter(prefix="/prompts", tags=["Prompts"])


@router.get("", response_model=list[PromptItem])
async def list_prompts(
    _user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Every prompt type (one row each), with its prompt text or null."""
    rows = await db.execute(select(Prompt).order_by(Prompt.created_at, Prompt.type))
    return rows.scalars().all()


@router.put("/{type}", response_model=PromptItem)
async def save_prompt(
    type: str,
    body: PromptUpdate,
    _admin=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Write or edit the prompt of an existing type."""
    row = (await db.execute(select(Prompt).where(Prompt.type == type))).scalar_one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown prompt type")
    row.prompt = body.prompt
    await db.commit()
    await db.refresh(row)
    return row
