from sqlalchemy.ext.asyncio import AsyncSession

from app.db.schema import AppSetting

REQUIRE_APPROVAL = "require_approval"
CRITIC_MODEL = "critic_model"


async def get_bool(db: AsyncSession, key: str, default: bool = False) -> bool:
    row = await db.get(AppSetting, key)
    if row is None:
        return default
    return row.value == "true"


async def set_bool(db: AsyncSession, key: str, value: bool) -> None:
    row = await db.get(AppSetting, key)
    if row is None:
        db.add(AppSetting(key=key, value="true" if value else "false"))
    else:
        row.value = "true" if value else "false"
    await db.commit()


async def get_str(db: AsyncSession, key: str, default: str | None = None) -> str | None:
    row = await db.get(AppSetting, key)
    return row.value if row and row.value else default


async def set_str(db: AsyncSession, key: str, value: str) -> None:
    row = await db.get(AppSetting, key)
    if row is None:
        db.add(AppSetting(key=key, value=value))
    else:
        row.value = value
    await db.commit()
