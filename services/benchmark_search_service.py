"""AI web search for a benchmark's figures (Gemini + Google Search grounding).

The system prompt comes from the `prompts` table (type BENCHMARK_PROMPT); the
user message is the benchmark name and the NAV date. The reply is constrained
to `BenchmarkFigures` (1/3/5y returns), saved on the holdings that use that benchmark.
"""
import asyncio
import json
import logging
import re
from datetime import date, datetime

from google import genai
from google.genai import types
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.queries.prompts import get_prompt_text
from app.db.schema import MutualFundHolding
from app.services.ai_service import BENCHMARK_PROMPT, GEMINI_API_KEY

log = logging.getLogger(__name__)

MODEL = "gemini-3.1-flash-lite"
_MAX_PARALLEL = 3


class BenchmarkFigures(BaseModel):
    """Structured answer the model must return."""

    benchmark_name: str = Field(description="Benchmark name exactly as asked")
    return_1y: float | None = Field(
        default=None, description="1 year return in percent (absolute)"
    )
    return_3y: float | None = Field(
        default=None, description="3 year return in percent, annualised (CAGR)"
    )
    return_5y: float | None = Field(
        default=None, description="5 year return in percent, annualised (CAGR)"
    )


def _parse(text: str) -> BenchmarkFigures:
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    if not text.startswith("{"):  # tolerate prose around the JSON
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise ValueError("AI returned no JSON")
        text = text[start : end + 1]
    return BenchmarkFigures.model_validate(json.loads(text))


async def search_benchmark(
    system_prompt: str, benchmark: str, nav_date: date
) -> BenchmarkFigures:
    """One grounded Gemini call for one benchmark on one NAV date."""
    client = genai.Client(api_key=GEMINI_API_KEY)
    config = types.GenerateContentConfig(
        system_instruction=system_prompt,
        thinking_config=types.ThinkingConfig(thinking_level="MINIMAL"),
        tools=[types.Tool(google_search=types.GoogleSearch())],
        response_mime_type="application/json",
        response_schema=BenchmarkFigures,
    )
    user_msg = json.dumps(
        {"benchmark": benchmark, "nav_date": nav_date.isoformat()}, indent=2
    )
    resp = await client.aio.models.generate_content(
        model=MODEL, contents=user_msg, config=config
    )
    print("the resp is here bro",resp)
    figures = resp.parsed if isinstance(resp.parsed, BenchmarkFigures) else _parse(resp.text)
    return figures


_FIELD_MAP = {
    "return_1y": "benchmark_return_1y",
    "return_3y": "benchmark_return_3y",
    "return_5y": "benchmark_return_5y",
}


async def search_and_save_benchmarks(
    db: AsyncSession, user_id: str, nav_date: date | None = None
) -> dict:
    """Search the web for every distinct benchmark among the user's holdings and
    save the figures on those holdings. Only non-null figures overwrite. Raises
    ValueError if no benchmark prompt has been saved."""
    system_prompt = await get_prompt_text(db, BENCHMARK_PROMPT)
    if not system_prompt:
        raise ValueError(
            f"No prompt saved for type '{BENCHMARK_PROMPT}'. Add one on the Prompts page."
        )

    holdings = (
        (
            await db.execute(
                select(MutualFundHolding).where(
                    MutualFundHolding.user_id == user_id,
                    MutualFundHolding.benchmark_return_1y.is_(None),
                    MutualFundHolding.benchmark_return_3y.is_(None),
                    MutualFundHolding.benchmark_return_5y.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )


    # one search per (benchmark, date)
    groups: dict[tuple[str, date], list[MutualFundHolding]] = {}
    for h in holdings:
        d = nav_date or (h.nav_date.date() if isinstance(h.nav_date, datetime) else h.nav_date)
        if d is None:
            continue
        groups.setdefault((h.benchmark, d), []).append(h)

    sem = asyncio.Semaphore(_MAX_PARALLEL)

    async def run(key):
        async with sem:
            try:
                return key, await search_benchmark(system_prompt, *key), None
            except Exception as exc:  # one failing benchmark must not sink the rest
                log.warning("benchmark search failed for %s: %s", key, exc)
                return key, None, str(exc)

    results = await asyncio.gather(*(run(k) for k in groups))

    updated = 0
    report = []
    for (benchmark, d), figures, err in results:
        saved = False
        if figures is not None:
            values = {
                col: getattr(figures, f)
                for f, col in _FIELD_MAP.items()
                if getattr(figures, f) is not None
            }
            for h in groups[(benchmark, d)]:
                for col, v in values.items():
                    setattr(h, col, v)
                updated += 1
            saved = bool(values)
        report.append(
            {
                "benchmark": benchmark,
                "nav_date": d,
                "saved": saved,
                "error": err or (None if saved else "No figures found"),
            }
        )
    await db.commit()
    return {"updated_holdings": updated, "benchmarks": report}
