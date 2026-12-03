"""AMFI benchmark 1/3/5 year returns, looked up by benchmark name for a NAV date.

Uses amfipy's FundPerformanceClient (pip install amfipy). One report date
covers every scheme, so the whole report is fetched once and cached per date.
"""
import logging
import time
from datetime import datetime, timedelta
from functools import lru_cache
import requests

import httpx
from amfipy.fund_performance import FundPerformanceClient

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


def _fetch_report(client: FundPerformanceClient, report_date: str) -> list[dict]:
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
        # print("the curr si ", cur)
        for k, v in vals.items():  # same benchmark repeats across schemes
            if cur[k] is None:
                cur[k] = v


    return out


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
            table = _benchmark_returns_for(d.strftime("%d-%b-%Y"))
        except Exception as exc:
            log.warning("benchmark returns lookup failed: %s", exc)
            return empty
        if table:
            return table.get(key, empty)
    return empty


_NAV_WINDOW_DAYS = 7  # look back this far for a trading day on/before the target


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
            resp = requests.get(
                "https://api.tigzig.com/mf/v1/nav",
                params={
                    "scheme": scheme_code,
                    "since": (target - timedelta(days=_NAV_WINDOW_DAYS)).strftime("%Y-%m-%d"),
                    "to": target.strftime("%Y-%m-%d"),
                },
                headers={"accept": "application/json"},
                timeout=15,
            )
            resp.raise_for_status()
            rows = [
                r for r in resp.json().get("data") or []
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



def get_scheme_details(scheme_code: str | int) -> dict:
    """Fetch scheme details (AUM, expense ratio, managers, benchmark, ...)
    for an AMFI scheme code from the tigzig MF API."""
    url = f"https://api.tigzig.com/mf/v1/schemes/{scheme_code}/details"
    headers = {"accept": "application/json"}

    response = requests.get(url, headers=headers, timeout=15)
    response.raise_for_status()

    return response.json().get("data") or {}['data']





if __name__ == "__main__":
    print(get_benchmark_returns("Domestic Prices of physical Silver", datetime(2026, 10, 23)))
    # data = get_past_navs("125354", datetime(2025,10,23))
    # print("the data is ",data)