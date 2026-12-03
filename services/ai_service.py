import json
import os

from fastapi.concurrency import run_in_threadpool
from google import genai
from google.genai import types
from groq import Groq
from pydantic import BaseModel, Field
from dotenv import load_dotenv
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.queries.prompts import get_prompt_text

load_dotenv()

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY")

# type of the row in the `prompts` table that holds this system prompt
CRITIC_FINDING_PROMPT_TYPE = "critic finding prompt"
BENCHMARK_PROMPT = "benchmark"


def generate(contents: list | str | None = None, system_prompt: str | None = None) -> str:
    """Run Gemini on `contents`, with `system_prompt` as the system instruction."""
    client = genai.Client(
        api_key=GEMINI_API_KEY,
    )

    model = "gemini-3.1-flash-lite"
    tools = [
        types.Tool(googleSearch=types.GoogleSearch()),
    ]
    generate_content_config = types.GenerateContentConfig(
        system_instruction=system_prompt,
        thinking_config=types.ThinkingConfig(
            thinking_level="MINIMAL",
        ),
        tools=tools,
    )

    out = ""
    for chunk in client.models.generate_content_stream(
        model=model,
        contents=contents or [],
        config=generate_content_config,
    ):
        if text := chunk.text:
            out += text
    return out


class PointwiseOutput(BaseModel):
    """Bullet-point answer: 2 to 5 points."""

    points: list[str] = Field(min_length=2, max_length=5)

    def as_bullets(self) -> str:
        return "\n".join(f"* {p}" for p in self.points)


def generate_groq_points(contents: list | str | None = None, system_prompt: str | None = None) -> str:
    """Groq reply as 2-5 markdown bullet points ("* point")."""
    raw = generate_groq(contents, system_prompt, response_schema=PointwiseOutput)
    data = PointwiseOutput.model_validate_json(raw)
    return data.as_bullets()


def generate_groq(
    contents: list | str | None = None,
    system_prompt: str | None = None,
    response_schema: type | dict | None = None,
) -> str:
    """Run Groq (gpt-oss-120b) on `contents`, with `system_prompt` as the system message.

    If `response_schema` (Pydantic model class or JSON schema dict) is given, the
    reply is constrained to that schema and returned as a JSON string; parse it with
    `json.loads` or `Model.model_validate_json`.

    `contents` may be a string, or a list of strings / {"role", "content"} dicts.
    """
    client = Groq(api_key=GROQ_API_KEY)

    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    if isinstance(contents, str):
        messages.append({"role": "user", "content": contents})
    else:
        for item in contents or []:
            if isinstance(item, str):
                messages.append({"role": "user", "content": item})
            else:
                messages.append(item)

    extra = {}
    if response_schema is not None:
        # Accept a Pydantic model class or a ready-made JSON schema dict.
        schema = (
            response_schema.model_json_schema()
            if hasattr(response_schema, "model_json_schema")
            else response_schema
        )
        extra["response_format"] = {
            "type": "json_schema",
            "json_schema": {
                "name": schema.get("title", "response"),
                "schema": schema,
            },
        }

    completion = client.chat.completions.create(
        model="openai/gpt-oss-120b",
        messages=messages,
        temperature=1,
        max_completion_tokens=2048,
        top_p=1,
        reasoning_effort="medium",
        stream=True,
        stop=None,
        **extra,
    )

    out = ""
    for chunk in completion:
        out += chunk.choices[0].delta.content or ""
    return out


async def generate_critic_findings(
    db: AsyncSession, contents: list | str, provider: str = "gemini"
) -> str:
    """Load the 'critic finding prompt' from the prompts table and use it as the
    system prompt. Raises ValueError if no prompt has been written for it yet."""
    system_prompt = await get_prompt_text(db, CRITIC_FINDING_PROMPT_TYPE)
    if not system_prompt:
        raise ValueError(
            f"No prompt saved for type '{CRITIC_FINDING_PROMPT_TYPE}'. "
            "Add one on the Prompts page."
        )
    fn = generate_groq_points if provider == "groq" else generate
    return await run_in_threadpool(fn, contents, system_prompt)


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
    """Run the critic prompt on all of the user's holdings via Groq and set the
    bullet points on `user.ai_notes`. With commit=False the caller owns the commit."""
    notes = await generate_critic_findings(
        db, holdings_to_prompt_data(holdings), provider="groq"
    )
    user.ai_notes = notes
    if commit:
        await db.commit()
        await db.refresh(user)
    return notes
