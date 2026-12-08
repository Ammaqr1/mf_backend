import requests
from datetime import datetime, timedelta
from db.aqueries import create_benchmark_history
from amfipy.fund_performance import FundPerformanceClient
from functools import lru_cache
import logging
import httpx
import time 

log = logging.getLogger(__name__)

_MAX_WALK_BACK_DAYS = 5

def get_nse_holidays() -> set[str]:
    """
    Fetches the official list of trading holidays for the Indian markets using the public Upstox API.
    Returns a set of date strings in 'YYYY-MM-DD' format.
    """
    try:
        # Official public Upstox holidays endpoint
        url = "https://api.upstox.com/v2/market/holidays"
        response = requests.get(url, timeout=10)
        if response.status_code == 200:
            data = response.json()
            # Upstox returns data inside a list under the 'data' key
            holiday_list = data.get("data", [])
            holidays = set()
            for item in holiday_list:
                # Extract date which is normally in 'YYYY-MM-DD' format
                date_str = item.get("date")
                if date_str:
                    try:
                        # Standardizing date format to YYYY-MM-DD
                        parsed_date = datetime.strptime(date_str, "%Y-%m-%d")
                        holidays.add(parsed_date.strftime("%Y-%m-%d"))
                    except Exception:
                        continue
            return holidays
        else:
            print(f"Upstox API returned status code: {response.status_code}")
    except Exception as e:
        print(f"Could not fetch market holiday list from Upstox: {e}")

    return set()

def is_market_holiday(nav_date: datetime, holiday_set: set[str] = None) -> bool:
    """
    Returns True if the nav_date falls on a weekend or an official trading holiday.
    """
    # Weekends (Saturday and Sunday)
    if nav_date.weekday() >= 5:
        return True

    # Check against fetched holiday list
    if holiday_set:
        date_str = nav_date.strftime("%Y-%m-%d")
        return date_str in holiday_set

    return False


def _num(value) -> float | None:
    try:
        n = None if value is None else float(value)
    except (TypeError, ValueError):
        return None
    return n


def _norm(name: str | None) -> str:
    return " ".join((name or "").lower().split())


_RETRIES = 4
_BACKOFF_SECONDS = 2.0


def _retry(fn, *args, **kwargs):
    """Call fn, retrying transient AMFI failures (5xx, 429, network errors)
    with exponential backoff. 4xx (other than 429) raise immediately."""
    for attempt in range(_RETRIES):
        try:
            return fn(*args, **kwargs)
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            if code < 500 and code != 429:
                raise
            err = exc
        except httpx.TransportError as exc:
            err = exc
        if attempt == _RETRIES - 1:
            raise err
        delay = _BACKOFF_SECONDS * (2 ** attempt)
        log.warning("AMFI request failed (%s); retry in %.0fs", err, delay)
        time.sleep(delay)


_AMFI_PING_URL = "https://www.amfiindia.com/gateway/pollingsebi/api/amfi/fundperformancefilters"
_AMFI_COOLDOWN_SECONDS = 600
_amfi_down_until = 0.0


def ensure_amfi_reachable() -> None:
    """Fail in ~5s (not minutes) when AMFI can't be reached from this server.

    amfipy uses a 60s timeout x 4 retries per call, so a blocked IP (AMFI drops
    many datacenter ranges) would hang every lookup for minutes. After a failure
    the result is remembered for a few minutes so a CAS import with many
    schemes doesn't pay the 5s for each one."""
    global _amfi_down_until
    if time.monotonic() < _amfi_down_until:
        raise RuntimeError("AMFI is unreachable from this server (blocked or down)")
    try:
        httpx.post(
            _AMFI_PING_URL,
            json={},
            timeout=5,
            headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.amfiindia.com/"},
        ).raise_for_status()
    except httpx.HTTPError as exc:
        _amfi_down_until = time.monotonic() + _AMFI_COOLDOWN_SECONDS
        log.warning("AMFI preflight failed: %r", exc)
        raise RuntimeError("AMFI is unreachable from this server (blocked or down)") from exc


def _fetch_report(client: FundPerformanceClient, report_date: str) -> list[dict]:
    # ensure_amfi_reachable()
    rows: list[dict] = []
    for cat in _retry(client.filters)["investmentTypeList"]:
        for sub in _retry(client.sub_categories, cat["id"]):
            try:
                rows += _retry(
                    client.fetch,
                    maturity_type=1,
                    category=cat["id"],
                    sub_category=sub.get("id"),
                    mf_id=0,
                    report_date=report_date,
                )
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code >= 500:
                    raise  # AMFI down: don't cache a partial report
                continue  # 4xx: empty/invalid combo
    return rows


@lru_cache(maxsize=8)
def _benchmark_returns_for(report_date: str) -> dict[str, dict[str, float | None]]:
    """{normalised benchmark name: {"1y","3y","5y"}} for one DD-Mon-YYYY date."""
    out: dict[str, dict[str, float | None]] = {}
    for r in _fetch_report(FundPerformanceClient(), report_date):
        key = _norm(r.get("benchmark"))
        if not key:
            continue
        vals = {
            "1y": _num(r.get("return1YearBenchmark")),
            "3y": _num(r.get("return3YearBenchmark")),
            "5y": _num(r.get("return5YearBenchmark")),
        }
        cur = out.setdefault(key, {"1y": None, "3y": None, "5y": None})
        for k, v in vals.items():  # same benchmark repeats across schemes
            if cur[k] is None:
                cur[k] = v


    return out



async def store_benchmark_history():
    """
    Fetches the benchmark returns for yesterday and stores them in the database.
    If anything goes wrong while fetching, a row is stored with is_error=True.
    """
    today = datetime.now() - timedelta(days=1)  # Use yesterday's date for benchmark returns
    is_holiday = False
    is_error = False
    benchmark_data = None

    try:
        is_holiday = is_market_holiday(today, get_nse_holidays())
        if is_holiday:
            return
        benchmark_data = _benchmark_returns_for(today.strftime("%d-%b-%Y"))
        if not benchmark_data:  # None or empty: nothing usable came back
            is_error = True
    except Exception:
        log.exception("Failed to fetch benchmark returns")
        is_error = True

    from db.db import SessionLocal
    async with SessionLocal() as session:
        await create_benchmark_history(
            session, today, str(benchmark_data), is_holiday, is_error
        )
        await session.commit()

# Quick Demo
if __name__ == "__main__":
    import asyncio
    asyncio.run(store_benchmark_history())