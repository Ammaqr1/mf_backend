"""AMFI benchmark 1/3/5 year returns, looked up by benchmark name for a NAV date.

Uses amfipy's FundPerformanceClient (pip install amfipy). One report date
covers every scheme, so the whole report is fetched once and cached per date.
"""
import logging
from datetime import datetime, timedelta
from functools import lru_cache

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
    if n is not None and n <= _MIN_PLAUSIBLE_RETURN:
        return None
    return n


def _norm(name: str | None) -> str:
    return " ".join((name or "").lower().split())


def _fetch_report(client: FundPerformanceClient, report_date: str) -> list[dict]:
    rows: list[dict] = []
    for cat in client.filters()["investmentTypeList"]:
        for sub in client.sub_categories(cat["id"]):
            try:
                rows += client.fetch(
                    maturity_type=1,
                    category=cat["id"],
                    sub_category=sub.get("id"),
                    mf_id=0,
                    report_date=report_date,
                )
            except httpx.HTTPStatusError:  # empty/invalid combo
                continue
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
    try:
        for back in range(_MAX_WALK_BACK_DAYS + 1):
            d = nav_date - timedelta(days=back)
            if d.weekday() >= 5:
                continue
            table = _benchmark_returns_for(d.strftime("%d-%b-%Y"))
            # print('the key si ', key, f'and teh empty is {empty}')
            # print("so the table and out  is ", table[key])
            if table:
                return table.get(key, empty)
    except Exception as exc:
        log.warning("benchmark returns lookup failed: %s", exc)
    return empty


def clear_benchmark_cache() -> None:
    """Call once the loop over all funds is done to free the cached reports."""
    _benchmark_returns_for.cache_clear()


if __name__ == "__main__":
    print(get_benchmark_returns("Domestic Prices of physical Silver", datetime(2026, 10, 23)))