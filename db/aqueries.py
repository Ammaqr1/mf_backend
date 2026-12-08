from datetime import datetime
from sqlalchemy import select, update, delete
from sqlalchemy.ext.asyncio import AsyncSession

from db.schema import BenchmarkHistory

async def create_benchmark_history(db : AsyncSession, date : datetime, benchmark_data : str , is_holiday : bool, is_error : bool) -> None:
    benchmark_history = BenchmarkHistory(
        date = date,
        benchmark_data = benchmark_data,
        is_holiday = is_holiday,
        is_error = is_error
    )
    db.add(benchmark_history)
    await db.flush()




