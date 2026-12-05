from db import engine
from schema import (
    Base,
    User,
    Credentials,
    MutualFundHolding,
    MutualFundTransaction

)
import asyncio
import sys
import os
from dotenv import load_dotenv
load_dotenv()
DATABASE_URL = os.getenv("DATABASE_URL")



async def create_tables():
    # Import models so they register on Base.metadata
    _ = (
        User,
        Credentials,
        MutualFundHolding,
        MutualFundTransaction
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    print("Tables created successfully:")
    for table in Base.metadata.sorted_tables:
        print(f"  - {table.name}")

async def reset_tables():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

if __name__ == "__main__":
    if len(sys.argv) > 1:
        if sys.argv[1] == 'reset':
            asyncio.run(reset_tables())
    else:
        asyncio.run(create_tables())
        
