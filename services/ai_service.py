import json
import os

from fastapi.concurrency import run_in_threadpool
from google import genai
from google.genai import types
from pydantic import BaseModel, Field
from dotenv import load_dotenv
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.queries.prompts import get_prompt_text
from app.db.queries.settings import CRITIC_MODEL, get_str

load_dotenv()

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")

# type of the row in the `prompts` table that holds this system prompt
CRITIC_FINDING_PROMPT_TYPE = "Critic finding prompt"
BENCHMARK_PROMPT = "Benchmark"


# Models an admin can pick for critic findings. Prices are USD per 1M tokens
# (None = not published / not known). `note` is shown next to the price.
AVAILABLE_MODELS = [
    {"id": "gemini-4-neon", "name": "Gemini Neon", "input": 3.00, "output": 15.00,
     "note": "Frontier-level intelligence, fast task completion."},
    {"id": "gemini-helium", "name": "Gemini Helium", "input": 1.50, "output": 7.50,
     "note": "Best-in-class intelligence with speed and efficiency for high-volume workloads."},
    {"id": "gemini-4-hydrogen", "name": "Gemini Hydrogen", "input": 1.50, "output": 7.50,
     "note": "Efficient model for fast, dependable execution."},
    {"id": "gemini-4-carbon", "name": "Gemini Carbon", "input": 4.00, "output": 20.00,
     "note": "Most intelligent frontier model, for long-horizon tasks."},
    {"id": "gemini-3.8-flash", "name": "Gemini 3.8 Flash", "input": 0.75, "output": 3.75,
     "note": "Promotional price through Dec 31, 2026."},
    {"id": "gemini-3.5-flash-lite", "name": "Gemini 3.5 Flash Lite", "input": 0.30, "output": 2.50,
     "note": "Fastest, most cost-effective 3.5 model."},
    {"id": "gemini-3.1-pro-preview", "name": "Gemini 3.1 Pro Preview", "input": 2.00, "output": 12.00,
     "note": "Price for prompts up to 200K tokens (4.00 / 18.00 above that)."},
    {"id": "gemini-3.1-flash-lite", "name": "Gemini 3.1 Flash Lite", "input": 0.25, "output": 1.50,
     "note": "Most cost-efficient model, for high-volume tasks. Audio input is $0.50."},
]
MODEL_IDS = {m["id"] for m in AVAILABLE_MODELS}


async def get_critic_model(db: AsyncSession) -> str:
    """The model saved in the DB (app_settings.critic_model, set from the AI model
    page and seeded by migration). Nothing in code needs switching."""
    chosen = await get_str(db, CRITIC_MODEL)
    if chosen not in MODEL_IDS:
        raise ValueError(
            "No valid AI model saved. Pick one on the AI model page (admin)."
        )
    return chosen


def generate(
    contents: list | str | None = None,
    system_prompt: str | None = None,
    response_schema: type | dict | None = None,
    *,
    model: str,
) -> str:
    """Run Gemini on `contents`, with `system_prompt` as the system instruction.

    If `response_schema` (Pydantic model class or JSON schema dict) is given, the
    reply is constrained to that schema and returned as a JSON string; parse it with
    `json.loads` or `Model.model_validate_json`.
    """
    client = genai.Client(api_key=GEMINI_API_KEY)

    extra = {}
    if response_schema is not None:
        extra["response_mime_type"] = "application/json"
        extra["response_schema"] = response_schema
    config = types.GenerateContentConfig(
        system_instruction=system_prompt,
        thinking_config=types.ThinkingConfig(thinking_level="MINIMAL"),
        tools=[types.Tool(googleSearch=types.GoogleSearch())],
        **extra,
    )

    out = ""
    for chunk in client.models.generate_content_stream(
        model=model,
        contents=contents or [],
        config=config,
    ):
        if text := chunk.text:
            out += text
    return out


class PointwiseOutput(BaseModel):
    """Bullet-point answer: 2 to 5 points."""

    points: list[str] = Field(min_length=2, max_length=5)

    def as_bullets(self) -> str:
        return "\n".join(f"* {p}" for p in self.points)


def generate_points(
    contents: list | str | None = None,
    system_prompt: str | None = None,
    *,
    model: str,
) -> str:
    """Gemini reply as 2-5 markdown bullet points ("* point"), via structured output."""
    raw = generate(contents, system_prompt, response_schema=PointwiseOutput, model=model)
    return PointwiseOutput.model_validate_json(raw).as_bullets()


async def generate_critic_findings(
    db: AsyncSession, contents: list | str
) -> str:
    """Load the 'critic finding prompt' from the prompts table and use it as the
    system prompt. Raises ValueError if no prompt has been written for it yet."""
    system_prompt = await get_prompt_text(db, CRITIC_FINDING_PROMPT_TYPE)
    print("the system prompt is", system_prompt)
    if not system_prompt:
        raise ValueError(
            f"No prompt saved for type '{CRITIC_FINDING_PROMPT_TYPE}'. "
            "Add one on the Prompts page."
        )
    model = await get_critic_model(db)
    return await run_in_threadpool(
        lambda: generate_points(contents, system_prompt, model=model)
    )


# holding fields sent to the model
HOLDING_AI_FIELDS = [
    "scheme_name", "scheme_code", "isin", "amc_name", "scheme_category",
    "sub_scheme_category", "benchmark",
    "closing_units", "total_cost", "market_value", "nav_inr", "nav_date",
    "fund_1y_close", "fund_3y_close", "fund_5y_close",
    "benchmark_return_1y", "benchmark_return_3y", "benchmark_return_5y",
    "last_updated_nav",
]


def holdings_to_prompt_data(holdings) -> str:
    """JSON list of the HOLDING_AI_FIELDS of each holding."""
    data = [{f: getattr(h, f, None) for f in HOLDING_AI_FIELDS} for h in holdings]
    return json.dumps(data, default=str, indent=2)


async def generate_user_ai_notes(
    db: AsyncSession, user, holdings, commit: bool = True
) -> str:
    """Run the critic prompt on all of the user's holdings via Gemini and set the
    bullet points on `user.ai_notes`. With commit=False the caller owns the commit."""
    notes = await generate_critic_findings(db, holdings_to_prompt_data(holdings))
    user.ai_notes = notes
    if commit:
        await db.commit()
        await db.refresh(user)
    return notes
