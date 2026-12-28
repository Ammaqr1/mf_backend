from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependecies import get_current_user
from app.db.db import get_db
from app.db.queries.settings import CRITIC_MODEL, REQUIRE_APPROVAL, get_bool, set_bool, set_str
from app.db.schema import Credentials, Document
from app.services.ai_service import AVAILABLE_MODELS, MODEL_IDS, get_critic_model
from app.schemas.common import Page, PageParams, make_page

router = APIRouter(prefix="/admin", tags=["Admin"])


async def require_admin(current_user=Depends(get_current_user)):
    if not current_user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admin access required")
    return current_user


class AccountOut(BaseModel):
    id: str
    name: str
    email: EmailStr
    email_verified: bool
    is_admin: bool
    is_banned: bool
    created_at: datetime | None = None

    model_config = {"from_attributes": True}


class AccountUpdate(BaseModel):
    # every field optional: send only what you want to change
    is_admin: bool | None = None
    is_banned: bool | None = None
    # "approved" — lets the account in when approval is required
    email_verified: bool | None = None


class UploadStatsOut(BaseModel):
    id: str
    name: str
    email: EmailStr
    is_admin: bool
    is_banned: bool
    today: int
    last_7_days: int
    last_30_days: int
    total: int
    last_upload_at: datetime | None = None


class BucketOut(BaseModel):
    label: str
    count: int


class RecentDocOut(BaseModel):
    id: str
    filename: str | None
    status: str
    size_bytes: int | None
    created_at: datetime
    error_message: str | None = None


class UploadDetailOut(BaseModel):
    id: str
    name: str
    email: EmailStr
    total: int
    total_bytes: int
    by_status: dict[str, int]
    by_day: list[BucketOut]  # last 14 days, oldest first
    by_week: list[BucketOut]  # last 8 weeks (Mon-Sun), oldest first
    by_month: list[BucketOut]  # last 6 months, oldest first
    recent: list[RecentDocOut]  # newest 20


class SettingsOut(BaseModel):
    require_approval: bool


@router.get("/settings", response_model=SettingsOut)
async def get_settings(
    _admin=Depends(require_admin), db: AsyncSession = Depends(get_db)
):
    return SettingsOut(require_approval=await get_bool(db, REQUIRE_APPROVAL))


@router.put("/settings", response_model=SettingsOut)
async def update_settings(
    body: SettingsOut,
    _admin=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    await set_bool(db, REQUIRE_APPROVAL, body.require_approval)
    return body


class AiModelInfo(BaseModel):
    id: str
    name: str
    input: float | None  # USD per 1M input tokens
    output: float | None  # USD per 1M output tokens
    note: str = ""


class AiModelOut(BaseModel):
    model: str
    models: list[AiModelInfo]


class AiModelIn(BaseModel):
    model: str


@router.get("/ai-model", response_model=AiModelOut)
async def get_ai_model(
    _admin=Depends(require_admin), db: AsyncSession = Depends(get_db)
):
    return AiModelOut(model=await get_critic_model(db), models=AVAILABLE_MODELS)


@router.put("/ai-model", response_model=AiModelOut)
async def set_ai_model(
    body: AiModelIn,
    _admin=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    if body.model not in MODEL_IDS:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Unknown model")
    await set_str(db, CRITIC_MODEL, body.model)
    return AiModelOut(model=body.model, models=AVAILABLE_MODELS)


@router.get("/accounts", response_model=Page[AccountOut])
async def list_accounts(
    params: PageParams = Depends(),
    _admin=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    total = (
        await db.execute(select(func.count()).select_from(Credentials))
    ).scalar_one()
    rows = await db.execute(
        select(Credentials)
        .order_by(Credentials.created_at, Credentials.id)
        .limit(params.per_page)
        .offset(params.offset)
    )
    return make_page(list(rows.scalars().all()), params, total)


@router.get("/upload-stats", response_model=Page[UploadStatsOut])
async def upload_stats(
    params: PageParams = Depends(),
    q: str | None = None,
    _admin=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Every account with how many documents it uploaded: today, last 7 days,
    last 30 days, and in total (deleted documents are not counted)."""
    now = datetime.now()
    start_today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week_ago = now - timedelta(days=7)
    month_ago = now - timedelta(days=30)

    conds = []
    if q and q.strip():
        like = f"%{q.strip()}%"
        conds.append(or_(Credentials.name.ilike(like), Credentials.email.ilike(like)))

    total = (
        await db.execute(select(func.count()).select_from(Credentials).where(*conds))
    ).scalar_one()
    stmt = (
        select(
            Credentials,
            func.count(Document.id).filter(Document.created_at >= start_today),
            func.count(Document.id).filter(Document.created_at >= week_ago),
            func.count(Document.id).filter(Document.created_at >= month_ago),
            func.count(Document.id),
            func.max(Document.created_at),
        )
        .outerjoin(
            Document,
            (Document.credential_id == Credentials.id) & Document.deleted_at.is_(None),
        )
        .where(*conds)
        .group_by(Credentials.id)
        .order_by(func.count(Document.id).desc(), Credentials.name, Credentials.id)
        .limit(params.per_page)
        .offset(params.offset)
    )
    items = [
        UploadStatsOut(
            id=c.id,
            name=c.name,
            email=c.email,
            is_admin=c.is_admin,
            is_banned=c.is_banned,
            today=today,
            last_7_days=wk,
            last_30_days=mo,
            total=tot,
            last_upload_at=last,
        )
        for c, today, wk, mo, tot, last in (await db.execute(stmt)).all()
    ]
    return make_page(items, params, total)


@router.get("/upload-stats/{account_id}", response_model=UploadDetailOut)
async def upload_detail(
    account_id: str,
    _admin=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """One account's upload summary: status split, uploads per day / week / month,
    and its newest documents."""
    account = (
        await db.execute(select(Credentials).where(Credentials.id == account_id))
    ).scalar_one_or_none()
    if not account:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Account not found")
    docs = (
        (
            await db.execute(
                select(Document)
                .where(Document.credential_id == account_id, Document.deleted_at.is_(None))
                .order_by(Document.created_at.desc())
            )
        )
        .scalars()
        .all()
    )

    today = datetime.now().date()
    days = [today - timedelta(days=i) for i in range(13, -1, -1)]
    this_monday = today - timedelta(days=today.weekday())
    weeks = [this_monday - timedelta(weeks=i) for i in range(7, -1, -1)]
    months = []
    y, m = today.year, today.month
    for _ in range(6):
        months.append((y, m))
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    months.reverse()

    day_n = {d: 0 for d in days}
    week_n = {w: 0 for w in weeks}
    month_n = {k: 0 for k in months}
    by_status: dict[str, int] = {}
    for d in docs:
        by_status[d.status] = by_status.get(d.status, 0) + 1
        day = d.created_at.date()
        if day in day_n:
            day_n[day] += 1
        monday = day - timedelta(days=day.weekday())
        if monday in week_n:
            week_n[monday] += 1
        if (day.year, day.month) in month_n:
            month_n[(day.year, day.month)] += 1

    return UploadDetailOut(
        id=account.id,
        name=account.name,
        email=account.email,
        total=len(docs),
        total_bytes=sum(d.size_bytes or 0 for d in docs),
        by_status=by_status,
        by_day=[BucketOut(label=d.strftime("%d %b"), count=n) for d, n in day_n.items()],
        by_week=[
            BucketOut(label=f"{w.strftime('%d %b')}", count=n) for w, n in week_n.items()
        ],
        by_month=[
            BucketOut(label=datetime(y, m, 1).strftime("%b %Y"), count=n)
            for (y, m), n in month_n.items()
        ],
        recent=[
            RecentDocOut(
                id=d.id,
                filename=d.original_filename,
                status=d.status,
                size_bytes=d.size_bytes,
                created_at=d.created_at,
                error_message=d.error_message,
            )
            for d in docs[:20]
        ],
    )


@router.patch("/accounts/{account_id}", response_model=AccountOut)
async def set_admin(
    account_id: str,
    body: AccountUpdate,
    admin=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    if account_id == str(admin.id) and (
        body.is_admin is not None or body.is_banned is not None
    ):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "You can't change your own admin or ban status",
        )
    account = (
        await db.execute(select(Credentials).where(Credentials.id == account_id))
    ).scalar_one_or_none()
    if not account:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Account not found")
    for field, value in body.model_dump(exclude_none=True).items():
        setattr(account, field, value)
    await db.commit()
    await db.refresh(account)
    return account
