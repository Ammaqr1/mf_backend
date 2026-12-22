"""AMFI benchmark 1/3/5 year returns, looked up by benchmark name for a NAV date.

Uses amfipy's FundPerformanceClient (pip install amfipy). One report date
covers every scheme, so the whole report is fetched once and cached per date.
"""
import ast
import asyncio
import logging
import time
from datetime import date, datetime, timedelta
from functools import lru_cache
import requests

import anyio.from_thread
import httpx
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from amfipy.fund_performance import FundPerformanceClient

from app.db.queries.documents import create_benchmark_history, get_benchmark_data
from app.db.db import SessionLocal
from app.db.schema import MutualFundHolding


log = logging.getLogger(__name__)

_MAX_WALK_BACK_DAYS = 5  # nav_date may be a holiday / not yet published


_MIN_PLAUSIBLE_RETURN = -95.0  # AMFI sometimes publishes ~-99.9 for a bad base value


def _num(value) -> float | None:
    try:
        n = None if value is None else float(value)
    except (TypeError, ValueError):
        return None
    # if n is not None and n <= _MIN_PLAUSIBLE_RETURN:
    #     return None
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


_TIGZIG_ATTEMPTS = 3


def _tigzig_get(url: str, **kwargs) -> dict:
    """GET a tigzig endpoint, trying up to 3 times. Raises the last error."""
    for attempt in range(_TIGZIG_ATTEMPTS):
        try:
            resp = requests.get(url, headers={"accept": "application/json"}, timeout=(5, 10), **kwargs)
            resp.raise_for_status()
            return resp.json()
        except (requests.RequestException, ValueError) as exc:
            if attempt == _TIGZIG_ATTEMPTS - 1:
                raise
            log.warning("tigzig %s failed (%s); attempt %d/%d", url, exc, attempt + 1, _TIGZIG_ATTEMPTS)
            time.sleep(1.0 * (attempt + 1))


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


_report_cache: dict[date, dict] = {}  # parsed report per date, shared by all holdings


def _db_call(fn, *args):
    """Run an async DB helper from sync code. Works from the threadpool the
    import / jobs run in (hops back onto the event loop), or standalone."""
    try:
        return anyio.from_thread.run(fn, *args)
    except RuntimeError:  # not in a worker thread (e.g. __main__)
        return asyncio.run(fn(*args))


async def _load_saved_report(d: date) -> str | None:
    async with SessionLocal() as db:
        return await get_benchmark_data(db, d)


async def _save_report(d: date, data: str) -> None:
    async with SessionLocal() as db:
        try:
            await create_benchmark_history(db, d, data, False, False)
            await db.commit()
        except Exception as exc:  # e.g. another import saved the same date first
            await db.rollback()
            log.warning("could not save benchmark report for %s: %s", d, exc)


def get_benchmark_returns(
    benchmark: str | None, nav_date: datetime | None
) -> dict[str, float | None]:
    """Benchmark 1/3/5y returns as of the CAS nav_date (walks back over
    non-trading days). Returns Nones if unavailable; never raises."""
    empty = {"1y": None, "3y": None, "5y": None}
    if not benchmark or nav_date is None:
        return empty
    key = _norm(benchmark)
    for back in range(_MAX_WALK_BACK_DAYS + 1):
        d = nav_date - timedelta(days=back)
        if d.weekday() >= 5:
            continue
        try:
            print('the day here is', d.strftime("%Y-%b-%d"))
            day = d.date()
            if day in _report_cache:
                table = _report_cache[day]
            else:
                benchmark_data = _db_call(_load_saved_report, day)
                if benchmark_data:
                    print("Already benchmark data is present in the database")
                    table = ast.literal_eval(benchmark_data)
                else:
                    print("Benchmark data is not present in the database, fetching from AMFI")
                    # only a live fetch needs AMFI; fails fast if it is blocked
                    ensure_amfi_reachable()
                    table = _benchmark_returns_for(d.strftime("%d-%b-%Y"))
                    if table:  # empty report = holiday / not published: don't store
                        _db_call(_save_report, day, str(table))
                if table:
                    if len(_report_cache) >= 8:  # keep memory bounded
                        _report_cache.pop(next(iter(_report_cache)))
                    _report_cache[day] = table
        except Exception as exc:
            log.warning("benchmark returns lookup failed: %s", exc)
            return empty
        if table:
            return table.get(key, empty)
    return empty


_NAV_WINDOW_DAYS = 7 

def _years_before(d: datetime, years: int) -> datetime:
    try:
        return d.replace(year=d.year - years)
    except ValueError:  # 29-Feb -> 28-Feb
        return d.replace(year=d.year - years, day=28)


def get_past_navs(
    scheme_code: str | int | None, nav_date: datetime | None
) -> dict[str, float | None]:
    """Fund NAV 1/3/5 years before nav_date, from the tigzig NAV endpoint.

    For each horizon takes the last NAV on or before the target date (within
    a week, to skip weekends/holidays). Returns Nones if unavailable (e.g. the
    fund is younger than the horizon); never raises."""
    out: dict[str, float | None] = {"1y": None, "3y": None, "5y": None}
    if not scheme_code or nav_date is None:
        return out
    for label, years in (("1y", 1), ("3y", 3), ("5y", 5)):
        target = _years_before(nav_date, years)
        try:
            payload = _tigzig_get(
                "https://api.tigzig.com/mf/v1/nav",
                params={
                    "scheme": scheme_code,
                    "since": (target - timedelta(days=_NAV_WINDOW_DAYS)).strftime("%Y-%m-%d"),
                    "to": target.strftime("%Y-%m-%d"),
                },
            )
            rows = [
                r for r in payload.get("data") or []
                if r.get("nav") and r["nav"] > 0  # AMFI has 0.00 placeholder rows
            ]

            if rows:
                out[label] = float(max(rows, key=lambda r: r["date"])["nav"])
        except Exception as exc:
            log.warning("past NAV lookup failed (%s, %s): %s", scheme_code, label, exc)
    return out


def clear_benchmark_cache() -> None:
    """Call once the loop over all funds is done to free the cached reports."""
    _benchmark_returns_for.cache_clear()
    _report_cache.clear()



async def refresh_amfi_benchmarks(db: AsyncSession, user_id: str) -> dict:
    """Re-run the AMFI lookup (same as the CAS import) for every holding of the
    user and save the 1/3/5y benchmark returns. Only non-null values overwrite."""
    holdings = (
        (
            await db.execute(
                select(MutualFundHolding).where(
                    MutualFundHolding.user_id == user_id,
                    MutualFundHolding.benchmark.is_not(None),
                    MutualFundHolding.nav_date.is_not(None),
                )
            )
        )
        .scalars()
        .all()
    )

    def lookup() -> dict:
        # blocking HTTP; one AMFI report per date is cached across holdings.
        # Reports saved in benchmark_history are used without calling AMFI, so
        # this works even when AMFI blocks the server's IP.
        try:
            out = {
                h.id: get_benchmark_returns(h.benchmark, h.nav_date) for h in holdings
            }
        finally:
            clear_benchmark_cache()
        # raise (-> job status "error") instead of reporting a silent "0 updated"
        found = any(v is not None for r in out.values() for v in r.values())
        if holdings and not found and time.monotonic() < _amfi_down_until:
            raise RuntimeError("AMFI is unreachable from this server (blocked or down)")
        return out

    returns = await run_in_threadpool(lookup)

    updated = 0
    report: dict[tuple, dict] = {}
    for h in holdings:
        r = returns[h.id]
        saved = False
        for k in ("1y", "3y", "5y"):
            if r[k] is not None:
                setattr(h, f"benchmark_return_{k}", r[k])
                saved = True
        updated += saved
        d = h.nav_date.date() if isinstance(h.nav_date, datetime) else h.nav_date
        item = report.setdefault(
            (h.benchmark, d),
            {"benchmark": h.benchmark, "nav_date": d, "saved": False,
             "error": "Not in the AMFI report"},
        )
        if saved:
            item["saved"], item["error"] = True, None
    await db.commit()
    return {"updated_holdings": updated, "benchmarks": list(report.values())}


def get_scheme_details(scheme_code: str | int) -> dict:
    """Fetch scheme details (AUM, expense ratio, managers, benchmark, ...)
    for an AMFI scheme code from the tigzig MF API. Retried 3 times; if it
    still fails returns {} so the holding is saved without it (use the
    "Retry NAV data" button later)."""
    try:
        payload = _tigzig_get(f"https://api.tigzig.com/mf/v1/schemes/{scheme_code}/details")
    except Exception as exc:
        log.warning("scheme details failed after retries (%s): %s", scheme_code, exc)
        return {}
    return payload.get("data") or {}


async def refresh_nav_data(db: AsyncSession, user_id: str) -> dict:
    """Retry the data fetches of the CAS import for every holding of the user:
    scheme details (category, benchmark, NAV), past 1/3/5y NAVs, then the AMFI
    benchmark returns. Only non-null values overwrite what is saved."""
    holdings = (
        (await db.execute(select(MutualFundHolding).where(MutualFundHolding.user_id == user_id)))
        .scalars()
        .all()
    )

    def lookup() -> dict:
        out = {}
        for h in holdings:
            if not h.scheme_code:
                continue
            details = get_scheme_details(h.scheme_code)
            nav_date = h.nav_date
            navs = get_past_navs(h.scheme_code, nav_date)
            out[h.id] = (details, navs)
        return out

    fetched = await run_in_threadpool(lookup)

    updated = 0
    report = []
    for h in holdings:
        if h.id not in fetched:
            continue
        details, navs = fetched[h.id]
        saved = False
        if details:
            category = details.get("category_group_clean")
            if category == "Fund of Funds Scheme (Domestic)":
                category = "Other Scheme"
            for field, value in (
                ("scheme_category", category),
                ("sub_scheme_category", details.get("category_sub")),
                ("benchmark", (details.get("amfi_daily") or {}).get("benchmark")),
            ):
                if value:
                    setattr(h, field, value)
                    saved = True
        for k, v in navs.items():
            if v is not None:
                setattr(h, f"fund_{k}_close", v)
                saved = True
        updated += saved
        if not saved:
            report.append({
                "benchmark": h.scheme_name or str(h.scheme_code),
                "nav_date": (h.nav_date.date() if h.nav_date else date.today()),
                "saved": False,
                "error": "Could not fetch NAV data after 3 attempts",
            })
    await db.commit()

    # benchmark names may have just been filled in: fetch their returns too
    try:
        bench = await refresh_amfi_benchmarks(db, user_id)
        report += [b for b in bench["benchmarks"] if not b["saved"]]
        updated = max(updated, bench["updated_holdings"])
    except Exception as exc:
        report.append({"benchmark": "AMFI benchmark returns", "nav_date": date.today(),
                       "saved": False, "error": str(exc)})
    return {"updated_holdings": updated, "benchmarks": report}


if __name__ == "__main__":
    print(get_benchmark_returns("Domestic Prices of physical Silver", datetime(2026, 10, 23)))
    # data = get_past_navs("125354", datetime(2025,10,23))
    # print("the data is ",data)