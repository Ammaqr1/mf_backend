import jwt

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decode_access_token
from app.db.db import get_db
from app.db.queries.credentials import get_credential_by_id
from app.db.queries.settings import REQUIRE_APPROVAL, get_bool


async def get_session_user(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    token = request.cookies.get("access_token")

    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
        )

    try:
        payload = decode_access_token(token)

    except jwt.PyJWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token",
        )

    user_id = payload.get("sub")

    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid access token",
        )

    credential = await get_credential_by_id(
        db=db,
        credential_id=user_id,
    )

    if not credential or credential.is_banned:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or access denied",
        )

    return credential


async def is_access_pending(db: AsyncSession, credential) -> bool:
    """True when admin approval is required and this account isn't approved yet."""
    if credential.is_admin or credential.email_verified:
        return False
    return await get_bool(db, REQUIRE_APPROVAL)


async def get_current_user(
    credential=Depends(get_session_user),
    db: AsyncSession = Depends(get_db),
):
    """Logged-in AND (if the admin switched approval on) approved."""
    if await is_access_pending(db, credential):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account is waiting for admin approval",
        )
    return credential
