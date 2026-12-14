from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependecies import get_current_user
from app.db.db import get_db
from app.db.schema import Label
from app.schemas.labels import LabelCreate, LabelItem

router = APIRouter(prefix="/labels", tags=["Labels"])


@router.get("", response_model=list[LabelItem])
async def list_labels(
    current_user=Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    rows = await db.execute(
        select(Label)
        .where(Label.credential_id == str(current_user.id))
        .order_by(Label.name)
    )
    return rows.scalars().all()


@router.post("", response_model=LabelItem, status_code=status.HTTP_201_CREATED)
async def create_label(
    body: LabelCreate,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    label = Label(credential_id=str(current_user.id), name=body.name, color=body.color)
    db.add(label)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "You already have a label with that name")
    await db.refresh(label)
    return label


@router.delete("/{label_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_label(
    label_id: str,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    label = (
        await db.execute(
            select(Label).where(
                Label.id == label_id, Label.credential_id == str(current_user.id)
            )
        )
    ).scalar_one_or_none()
    if not label:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Label not found")
    await db.delete(label)  # user_labels rows go with it (ON DELETE CASCADE)
    await db.commit()
