from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependecies import get_current_user
from app.db.db import get_db
from app.db.schema import Credentials, Document, InvestorShare, Label, MutualFundHolding, MutualFundTransaction, User, UserLabel
from app.services.ai_service import generate_user_ai_notes
from app.services.benchmark_jobs import KINDS, get_job, start_job
from app.schemas.common import Page, PageParams, make_page
from app.schemas.labels import InvestorLabelsUpdate, LabelItem
from app.schemas.users import (
    InvestorDetail,
    InvestorNotes,
    InvestorNotesUpdate,
    BenchmarkSearchRequest,
    BenchmarkJob,
    InvestorSummary,
    ShareInvite,
)

router = APIRouter(prefix="/users", tags=["Users"])


def _summary(
    user: User, count: int, cost: float, value: float, nav_date=None, labels=None
) -> dict:
    return {
        "id": user.id,
        "name": user.name,
        "email": user.email,
        "pan": user.pan,
        "phone_no": user.phone_no,
        "statement_from": user.statement_from,
        "statement_to": user.statement_to,
        "holdings_count": count,
        "total_cost": cost,
        "market_value": value,
        "nav_date": nav_date,
        "labels": labels or [],
    }


async def _labels_for(db: AsyncSession, current_user, user_ids: list[str]) -> dict:
    """{investor id: [the caller's labels on it]} for the given investors."""
    if not user_ids:
        return {}
    rows = await db.execute(
        select(UserLabel.user_id, Label)
        .join(Label, Label.id == UserLabel.label_id)
        .where(
            UserLabel.user_id.in_(user_ids),
            Label.credential_id == str(current_user.id),
        )
        .order_by(Label.name)
    )
    out: dict = {}
    for uid, label in rows.all():
        out.setdefault(uid, []).append(label)
    return out


def _access_cond(current_user):
    """Admins see every investor; everyone else only the ones their own uploads
    created or last refreshed (one investor per PAN, so a PAN first imported by
    another account still shows up for whoever uploaded its latest statement)."""
    if current_user.is_admin:
        return None
    me = str(current_user.id)
    return or_(
        User.credentials_id == me,
        User.id.in_(
            select(InvestorShare.user_id).where(
                InvestorShare.shared_with_id == me,
                InvestorShare.status == "accepted",
            )
        ),
        User.reference.in_(select(Document.id).where(Document.credential_id == me)),
    )


@router.get("", response_model=Page[InvestorSummary])
async def list_investors(
    params: PageParams = Depends(),
    q: str | None = None,
    label_id: str | None = None,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # admins see every investor; everyone else only their own
    conds = [User.deleted_at.is_(None)]
    if (access := _access_cond(current_user)) is not None:
        conds.append(access)
    if q and q.strip():
        like = f"%{q.strip()}%"
        conds.append(
            or_(User.name.ilike(like), User.pan.ilike(like), User.email.ilike(like))
        )

    if label_id:
        # only the caller's own labels count
        conds.append(
            User.id.in_(
                select(UserLabel.user_id)
                .join(Label, Label.id == UserLabel.label_id)
                .where(
                    UserLabel.label_id == label_id,
                    Label.credential_id == str(current_user.id),
                )
            )
        )

    total = (
        await db.execute(select(func.count()).select_from(User).where(*conds))
    ).scalar_one()

    stmt = (
        select(
            User,
            func.count(MutualFundHolding.id),
            func.coalesce(func.sum(MutualFundHolding.total_cost), 0.0),
            func.coalesce(func.sum(MutualFundHolding.market_value), 0.0),
            func.max(MutualFundHolding.nav_date),
        )
        .outerjoin(MutualFundHolding, MutualFundHolding.user_id == User.id)
        .where(*conds)
        .group_by(User.id)
        .order_by(User.created_at.desc(), User.id)
        .limit(params.per_page)
        .offset(params.offset)
    )
    rows = (await db.execute(stmt)).all()
    labels_by_user = await _labels_for(db, current_user, [r[0].id for r in rows])
    items = [
        _summary(u, int(c), float(cost), float(val), nav, labels_by_user.get(u.id))
        for u, c, cost, val, nav in rows
    ]
    return make_page(items, params, total)


@router.get("/shares/incoming")
async def incoming_invites(
    current_user=Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    """Invites sent to the caller that are waiting for a reply."""
    rows = await db.execute(
        select(InvestorShare, User, Credentials)
        .join(User, User.id == InvestorShare.user_id)
        .join(Credentials, Credentials.id == InvestorShare.invited_by_id)
        .where(
            InvestorShare.shared_with_id == str(current_user.id),
            InvestorShare.status == "pending",
            User.deleted_at.is_(None),
        )
        .order_by(InvestorShare.created_at.desc())
    )
    return [
        {
            "id": sh.id,
            "investor": {"id": u.id, "name": u.name, "pan": u.pan},
            "invited_by": {"id": c.id, "name": c.name, "email": c.email},
            "created_at": sh.created_at,
        }
        for sh, u, c in rows.all()
    ]


async def _reply_target(db, current_user, share_id: str) -> InvestorShare:
    share = await db.get(InvestorShare, share_id)
    if share is None or share.shared_with_id != str(current_user.id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invite not found")
    return share


@router.post("/shares/{share_id}/accept")
async def accept_invite(
    share_id: str,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    share = await _reply_target(db, current_user, share_id)
    share.status = "accepted"
    await db.commit()
    return {"id": share.id, "investor_id": share.user_id, "status": share.status}


@router.post("/shares/{share_id}/decline", status_code=status.HTTP_204_NO_CONTENT)
async def decline_invite(
    share_id: str,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await db.delete(await _reply_target(db, current_user, share_id))
    await db.commit()


@router.get("/{user_id}/shares")
async def list_investor_shares(
    user_id: str,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Who this investor is shared with (anyone with access may look)."""
    await _own_investor(db, current_user, user_id)
    rows = await db.execute(
        select(InvestorShare, Credentials)
        .join(Credentials, Credentials.id == InvestorShare.shared_with_id)
        .where(InvestorShare.user_id == user_id)
        .order_by(InvestorShare.created_at)
    )
    return [
        {"id": sh.id, "status": sh.status, "name": c.name, "email": c.email}
        for sh, c in rows.all()
    ]


@router.get("/{user_id}/share-candidates")
async def share_candidates(
    user_id: str,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Accounts this investor could still be shared with (not the caller, not banned,
    not already invited)."""
    await _own_investor(db, current_user, user_id)
    rows = await db.execute(
        select(Credentials)
        .where(
            Credentials.id != str(current_user.id),
            Credentials.is_banned.is_(False),
            Credentials.id.not_in(
                select(InvestorShare.shared_with_id).where(InvestorShare.user_id == user_id)
            ),
        )
        .order_by(Credentials.name)
    )
    return [{"id": c.id, "name": c.name, "email": c.email} for c in rows.scalars()]


@router.post("/{user_id}/shares", status_code=status.HTTP_201_CREATED)
async def invite_to_investor(
    user_id: str,
    body: ShareInvite,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Invite another account (by email) to work on this investor."""
    await _own_investor(db, current_user, user_id)
    target = (
        await db.execute(
            select(Credentials).where(func.lower(Credentials.email) == body.email.strip().lower())
        )
    ).scalar_one_or_none()
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No account with that email")
    if target.id == str(current_user.id):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You already have access")
    if (
        await db.execute(
            select(InvestorShare.id).where(
                InvestorShare.user_id == user_id, InvestorShare.shared_with_id == target.id
            )
        )
    ).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "Already invited")
    share = InvestorShare(
        user_id=user_id, invited_by_id=str(current_user.id), shared_with_id=target.id
    )
    db.add(share)
    await db.commit()
    return {"id": share.id, "status": share.status, "name": target.name, "email": target.email}


@router.delete("/{user_id}/shares/{share_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_share(
    user_id: str,
    share_id: str,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Revoke an invite / remove someone's access."""
    await _own_investor(db, current_user, user_id)
    share = await db.get(InvestorShare, share_id)
    if share is None or share.user_id != user_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Share not found")
    await db.delete(share)
    await db.commit()


@router.get("/{user_id}/added-by")
async def investor_added_by(
    user_id: str,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Admin only: who added this investor, and every account's labels on it."""
    if not current_user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admin access required")
    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Investor not found")

    def _acct(c):
        return {"id": c.id, "name": c.name, "email": c.email} if c else None

    added_by = None
    if user.credentials_id:
        added_by = _acct(await db.get(Credentials, user.credentials_id))
    last_upload = None
    if user.reference:
        doc = await db.get(Document, user.reference)
        if doc:
            last_upload = _acct(await db.get(Credentials, doc.credential_id))

    rows = await db.execute(
        select(Credentials, Label)
        .join(Label, Label.credential_id == Credentials.id)
        .join(UserLabel, UserLabel.label_id == Label.id)
        .where(UserLabel.user_id == user_id)
        .order_by(Credentials.name, Label.name)
    )
    by_acct: dict = {}
    for c, label in rows.all():
        entry = by_acct.setdefault(c.id, {**_acct(c), "labels": []})
        entry["labels"].append({"id": label.id, "name": label.name, "color": label.color})
    return {
        "added_by": added_by,
        "last_upload_by": last_upload,
        "labels_by_account": list(by_acct.values()),
    }


@router.get("/{user_id}", response_model=InvestorDetail)
async def get_investor(
    user_id: str,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    user = await _own_investor(db, current_user, user_id)

    holdings = (
        (
            await db.execute(
                select(MutualFundHolding)
                .where(MutualFundHolding.user_id == user.id)
                .order_by(MutualFundHolding.market_value.desc().nulls_last())
            )
        )
        .scalars()
        .all()
    )
    ids = [h.id for h in holdings]
    transactions = []
    if ids:
        transactions = (
            (
                await db.execute(
                    select(MutualFundTransaction)
                    .where(MutualFundTransaction.scheme_id.in_(ids))
                    .order_by(MutualFundTransaction.date)
                )
            )
            .scalars()
            .all()
        )

    cost = sum(h.total_cost or 0 for h in holdings)
    value = sum(h.market_value or 0 for h in holdings)
    return {
        **_summary(
            user,
            len(holdings),
            cost,
            value,
            max((h.nav_date for h in holdings if h.nav_date), default=None),
        ),
        "address": user.address,
        "notes": user.notes,
        "ai_notes": user.ai_notes,
        "holdings": holdings,
        "transactions": transactions,
    }


async def _own_investor(db: AsyncSession, current_user, user_id: str) -> User:
    conds = [User.id == user_id, User.deleted_at.is_(None)]
    if (access := _access_cond(current_user)) is not None:
        conds.append(access)
    user = (await db.execute(select(User).where(*conds))).scalar_one_or_none()
    if not user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Investor not found")
    return user


@router.put("/{user_id}/labels", response_model=list[LabelItem])
async def set_investor_labels(
    user_id: str,
    body: InvestorLabelsUpdate,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Replace the caller's labels on this investor with `label_ids`."""
    await _own_investor(db, current_user, user_id)  # 404 unless the caller may see it
    mine = (
        (
            await db.execute(
                select(Label).where(Label.credential_id == str(current_user.id))
            )
        )
        .scalars()
        .all()
    )
    mine_by_id = {l.id: l for l in mine}
    wanted = set(body.label_ids)
    if not wanted <= mine_by_id.keys():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Unknown label")
    existing = set(
        (
            await db.execute(
                select(UserLabel.label_id).where(
                    UserLabel.user_id == user_id,
                    UserLabel.label_id.in_(mine_by_id.keys()),
                )
            )
        ).scalars()
    )
    for lid in wanted - existing:
        db.add(UserLabel(user_id=user_id, label_id=lid))
    for lid in existing - wanted:
        await db.delete(await db.get(UserLabel, (user_id, lid)))
    await db.commit()
    return sorted((mine_by_id[l] for l in wanted), key=lambda l: l.name)


@router.post("/{user_id}/ai-notes", response_model=InvestorNotes)
async def generate_investor_ai_notes(
    user_id: str,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Generate AI notes (2-5 bullet points) from all of the investor's holdings."""
    user = await _own_investor(db, current_user, user_id)
    holdings = (
        (
            await db.execute(
                select(MutualFundHolding).where(MutualFundHolding.user_id == user.id)
            )
        )
        .scalars()
        .all()
    )
    try:
        await generate_user_ai_notes(db, user, holdings)
    except ValueError as e:  # no prompt saved yet
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))
    return user


@router.post("/{user_id}/benchmark-search", response_model=BenchmarkJob)
async def search_investor_benchmarks(
    user_id: str,
    body: BenchmarkSearchRequest,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Start the AI web search for the benchmark figures of the investor's holdings
    as of `nav_date` (each holding's own NAV date if omitted). Returns immediately;
    poll GET /{user_id}/benchmark-status/ai."""
    user = await _own_investor(db, current_user, user_id)
    return start_job(user.id, "ai", body.nav_date)


@router.post("/{user_id}/benchmark-amfi", response_model=BenchmarkJob)
async def refresh_investor_benchmarks_amfi(
    user_id: str,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Start updating the 1/3/5y benchmark returns from the AMFI report. Returns
    immediately; poll GET /{user_id}/benchmark-status/amfi."""
    user = await _own_investor(db, current_user, user_id)
    return start_job(user.id, "amfi")


@router.post("/{user_id}/nav-refresh", response_model=BenchmarkJob)
async def refresh_investor_nav_data(
    user_id: str,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Retry fetching scheme details, past NAVs and benchmark returns. Poll
    GET /{user_id}/benchmark-status/nav."""
    user = await _own_investor(db, current_user, user_id)
    return start_job(user.id, "nav")


@router.get("/{user_id}/benchmark-status/{kind}", response_model=BenchmarkJob)
async def benchmark_job_status(
    user_id: str,
    kind: str,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if kind not in KINDS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown benchmark job")
    user = await _own_investor(db, current_user, user_id)
    return get_job(user.id, kind)


@router.put("/{user_id}/notes", response_model=InvestorNotes)
async def update_investor_notes(
    user_id: str,
    body: InvestorNotesUpdate,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    user = await _own_investor(db, current_user, user_id)
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(user, field, value)
    await db.commit()
    await db.refresh(user)
    return user
