from datetime import date, datetime

from pydantic import BaseModel, ConfigDict

from app.schemas.labels import LabelItem


class InvestorSummary(BaseModel):
    id: str
    name: str | None
    email: str | None
    pan: str | None
    phone_no: int | None
    statement_from: datetime | None
    statement_to: datetime | None
    holdings_count: int
    total_cost: float
    market_value: float
    nav_date: datetime | None = None  # latest NAV date across holdings
    labels: list[LabelItem] = []  # the caller's labels on this investor


class HoldingItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    amc_name: str | None
    folio_no: str | None
    scheme_name: str | None
    scheme_type: str | None
    scheme_category: str | None
    sub_scheme_category: str | None
    isin: str | None
    benchmark: str | None
    benchmark_return_1y: float | None
    benchmark_return_3y: float | None
    benchmark_return_5y: float | None
    fund_1y_close: float | None
    fund_3y_close: float | None
    fund_5y_close: float | None
    nav_date: datetime | None
    nav_inr: float | None
    closing_units: float | None
    total_cost: float | None
    market_value: float | None


class TransactionItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    transaction_id: str
    scheme_id: str
    date: datetime | None
    description: str | None
    amount_inr: float | None
    units: float | None
    nav: float | None
    type: str | None


class InvestorDetail(InvestorSummary):
    address: str | None
    notes: str | None
    ai_notes: str | None
    holdings: list[HoldingItem]
    transactions: list[TransactionItem]


class InvestorNotes(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    notes: str | None = None
    ai_notes: str | None = None


class InvestorNotesUpdate(BaseModel):
    # send only the field(s) to change; omitted fields are left as they are
    notes: str | None = None
    ai_notes: str | None = None


class BenchmarkSearchRequest(BaseModel):
    nav_date: date | None = None  # omitted -> each holding's own NAV date


class BenchmarkSearchItem(BaseModel):
    benchmark: str
    nav_date: date
    saved: bool
    error: str | None = None


class BenchmarkSearchResult(BaseModel):
    updated_holdings: int
    benchmarks: list[BenchmarkSearchItem]



class BenchmarkJob(BaseModel):
    """Background benchmark lookup: poll until status is done or error."""

    status: str  # idle | running | done | error
    result: BenchmarkSearchResult | None = None
    error: str | None = None


class ShareInvite(BaseModel):
    email: str
