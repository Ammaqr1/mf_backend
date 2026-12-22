from datetime import date as date_type, datetime, timezone

from sqlalchemy import (
    Date,
    String,
    BigInteger,
    Float,
    Boolean,
    DateTime,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.schema import ForeignKey

from cuid2 import Cuid


class Base(DeclarativeBase):
    pass


CUID_LEN = 32



_CUID = Cuid(length=24)


def generate_cuid() -> str:
    return _CUID.generate()



# software account credentials
class Credentials(Base):
    __tablename__ = "credentials"

    id: Mapped[str] = mapped_column(
        String(CUID_LEN), primary_key=True, default=generate_cuid
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    # store a password hash here, never the plain password
    password: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.now, onupdate=datetime.now
    )
    is_banned: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    email: Mapped[str] = mapped_column(
        String(255), nullable=False, unique=True, index=True
    )
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False)

    users: Mapped[list["User"]] = relationship(back_populates="credential")
    documents: Mapped[list["Document"]] = relationship(
        back_populates="credential",
        cascade="all, delete-orphan",
    )

    refresh_tokens: Mapped[list["RefreshToken"]] = relationship(
        back_populates="credential",
        cascade="all, delete-orphan",
    )

class User(Base):
    __tablename__ = "user"
    # one investor profile per PAN (NULL PANs are not constrained)
    id: Mapped[str] = mapped_column(
        String(CUID_LEN), primary_key=True, default=generate_cuid
    )
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    email: Mapped[str | None] = mapped_column(
        String(255), nullable=True, unique=False, index=True
    )
    phone_no: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    pan: Mapped[str | None] = mapped_column(
        String(10), nullable=True, unique=True, index=True
    )
    address: Mapped[str | None] = mapped_column(
        String(455), nullable=True, unique=False, index=True
    )
    # the document (statement PDF) this investor was extracted from
    reference: Mapped[str | None] = mapped_column(
        String(CUID_LEN),
        ForeignKey("documents.id", ondelete="SET NULL"),
        nullable=True,
        unique=False,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.now, onupdate=datetime.now
    )
    statement_from: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    statement_to: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # advisor notes and AI-generated notes for this investor
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, default=None
    )

    credentials_id: Mapped[str | None] = mapped_column(
        String(CUID_LEN), ForeignKey("credentials.id"), nullable=True
    )
    credential: Mapped["Credentials | None"] = relationship(back_populates="users")
    holdings: Mapped[list["MutualFundHolding"]] = relationship(
        back_populates="user"
    )
    document: Mapped["Document | None"] = relationship(back_populates="users")


# uploaded statement PDF (file lives in S3, this row tracks it)
class Document(Base):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(
        String(CUID_LEN), primary_key=True, default=generate_cuid
    )

    # who uploaded it (the logged-in account)
    credential_id: Mapped[str] = mapped_column(
        String(CUID_LEN),
        ForeignKey("credentials.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # id used in the S3 key (users/{credential_id}/documents/{document_id}.pdf)
    s3_key: Mapped[str] = mapped_column(
        String(512), nullable=False, unique=True, index=True
    )
    original_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    content_type: Mapped[str] = mapped_column(
        String(100), nullable=False, default="application/pdf"
    )
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)

    # optional password to open the PDF (needed to read it later, so not hashed)
    password: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # None = PDF not encrypted / not checked, True = password works, False = missing or wrong
    password_valid: Mapped[bool | None] = mapped_column(Boolean, nullable=True)

    # pending -> verified -> processing -> processed | failed
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending", index=True
    )
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)

    # statement period read from the PDF
    statement_from: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    statement_to: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    uploaded_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.now, onupdate=datetime.now
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    credential: Mapped["Credentials"] = relationship(back_populates="documents")
    # investor profiles (one per PAN) found in the PDF; empty until processed
    users: Mapped[list["User"]] = relationship(back_populates="document")


class MutualFundHolding(Base):
    __tablename__ = "mutual_fund_holdings"
    __table_args__ = (
        UniqueConstraint("user_id", "folio_no", "isin", name="uq_holding_user_folio_isin"),
    )

    id: Mapped[str] = mapped_column(
        String(CUID_LEN), primary_key=True, default=generate_cuid
    )
    user_id: Mapped[str] = mapped_column(
        String(CUID_LEN), ForeignKey("user.id"), nullable=False, index=True
    )

    amc_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    folio_no: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)

    scheme_name: Mapped[str | None] = mapped_column(String(500), nullable=True)
    scheme_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    scheme_category: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sub_scheme_category: Mapped[str | None] = mapped_column(String(255), nullable=True)
    scheme_code: Mapped[str | None] = mapped_column(String(50), nullable=True, index=True)
    benchmark: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # 1 / 3 / 5 year closing figures for the fund and its benchmark
    fund_1y_close: Mapped[float | None] = mapped_column(Float, nullable=True)
    fund_3y_close: Mapped[float | None] = mapped_column(Float, nullable=True)
    fund_5y_close: Mapped[float | None] = mapped_column(Float, nullable=True)
    benchmark_current_close: Mapped[float | None] = mapped_column(Float, nullable=True)
    benchmark_1y_close: Mapped[float | None] = mapped_column(Float, nullable=True)
    benchmark_3y_close: Mapped[float | None] = mapped_column(Float, nullable=True)
    benchmark_5y_close: Mapped[float | None] = mapped_column(Float, nullable=True)

    # benchmark returns (%) as of nav_date, from AMFI performance report
    benchmark_return_1y: Mapped[float | None] = mapped_column(Float, nullable=True)
    benchmark_return_3y: Mapped[float | None] = mapped_column(Float, nullable=True)
    benchmark_return_5y: Mapped[float | None] = mapped_column(Float, nullable=True)

    nav_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_updated_nav:Mapped[datetime] = mapped_column(
        DateTime, nullable=True
    )
    nav_inr: Mapped[float | None] = mapped_column(Float, nullable=True)

    isin: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)

    closing_units: Mapped[float | None] = mapped_column(Float, nullable=True)
    closing_unit_cost: Mapped[float | None] = mapped_column(Float, nullable=True)
    opening_units: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_cost: Mapped[float | None] = mapped_column(Float, nullable=True)
    market_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    rta: Mapped[str | None] = mapped_column(String(50), nullable=True)
    rta_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    advisor: Mapped[str | None] = mapped_column(String(100), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.now, onupdate=datetime.now
    )

    user: Mapped["User"] = relationship(back_populates="holdings")

    transactions: Mapped[list["MutualFundTransaction"]] = relationship(
        back_populates="holding"
    )

class MutualFundTransaction(Base):
    __tablename__ = "mutual_fund_transactions"

    transaction_id: Mapped[str] = mapped_column(
        String(CUID_LEN), primary_key=True, default=generate_cuid
    )
    scheme_id: Mapped[str] = mapped_column(
        String(CUID_LEN),
        ForeignKey("mutual_fund_holdings.id"),
        nullable=False,
        index=True,
    )

    date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    amount_inr: Mapped[float | None] = mapped_column(Float, nullable=True)
    units: Mapped[float | None] = mapped_column(Float, nullable=True)
    nav: Mapped[float | None] = mapped_column(Float, nullable=True)
    balance: Mapped[float | None] = mapped_column(Float, nullable=True)
    type: Mapped[str | None] = mapped_column(String(500), nullable=True)
    divident_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    gift_folio: Mapped[str | None] = mapped_column(String(100), nullable=True)


    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)

    holding: Mapped["MutualFundHolding"] = relationship(back_populates="transactions")


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    id: Mapped[str] = mapped_column(
        String(CUID_LEN),
        primary_key=True,
        default=generate_cuid,
    )

    credential_id: Mapped[str] = mapped_column(
        String(CUID_LEN),
        ForeignKey("credentials.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    token_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        unique=True,
        index=True,
    )

    token_family_id: Mapped[str] = mapped_column(
        String(CUID_LEN),
        nullable=False,
        index=True,
    )

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    replaced_by_token_id: Mapped[str | None] = mapped_column(
        String(CUID_LEN),
        ForeignKey("refresh_tokens.id"),
        nullable=True,
        )
        
    credential: Mapped["Credentials"] = relationship(
        back_populates="refresh_tokens",
    )


class Label(Base):
    """A tag a logged-in account creates and attaches to investors (Main board).
    Labels are private to the account that created them."""

    __tablename__ = "labels"
    __table_args__ = (UniqueConstraint("credential_id", "name"),)

    id: Mapped[str] = mapped_column(
        String(CUID_LEN), primary_key=True, default=generate_cuid
    )
    credential_id: Mapped[str] = mapped_column(
        String(CUID_LEN),
        ForeignKey("credentials.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(40), nullable=False)
    color: Mapped[str] = mapped_column(String(9), nullable=False, default="#6366f1")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)


class UserLabel(Base):
    """Association: which labels are attached to which investor."""

    __tablename__ = "user_labels"

    user_id: Mapped[str] = mapped_column(
        String(CUID_LEN), ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
    )
    label_id: Mapped[str] = mapped_column(
        String(CUID_LEN), ForeignKey("labels.id", ondelete="CASCADE"), primary_key=True, index=True
    )


class InvestorShare(Base):
    """Owner invites another account to work on an investor (full access once accepted)."""

    __tablename__ = "investor_shares"
    __table_args__ = (UniqueConstraint("user_id", "shared_with_id"),)

    id: Mapped[str] = mapped_column(
        String(CUID_LEN), primary_key=True, default=generate_cuid
    )
    user_id: Mapped[str] = mapped_column(
        String(CUID_LEN), ForeignKey("user.id", ondelete="CASCADE"), nullable=False, index=True
    )
    invited_by_id: Mapped[str] = mapped_column(
        String(CUID_LEN), ForeignKey("credentials.id", ondelete="CASCADE"), nullable=False
    )
    shared_with_id: Mapped[str] = mapped_column(
        String(CUID_LEN), ForeignKey("credentials.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # pending -> accepted (declined / revoked rows are deleted)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)


class Prompt(Base):
    """One row per prompt type (unique); the prompt text is filled in from the UI."""

    __tablename__ = "prompts"

    id: Mapped[str] = mapped_column(
        String(CUID_LEN), primary_key=True, default=generate_cuid
    )
    type: Mapped[str] = mapped_column(String(100), nullable=False, unique=True, index=True)
    prompt: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.now, onupdate=datetime.now
    )


class BenchmarkHistory(Base):
    """AMFI benchmark returns for one date, stored as JSON so the server never
    has to call AMFI (which blocks datacenter IPs) at request time."""

    __tablename__ = "benchmark_history"

    # date of the benchmark records
    date: Mapped[date_type] = mapped_column(Date, primary_key=True, nullable=False)
    # serialized JSON: {normalised benchmark name: {"1y", "3y", "5y"}}
    benchmark_data: Mapped[str | None] = mapped_column(Text, nullable=True)
    # market holiday / no AMFI report for this date
    is_holiday: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)                
    is_error: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)                


    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.now, onupdate=datetime.now
    )


class AppSetting(Base):
    """Global key/value switches an admin can flip (e.g. require_approval)."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(String(255), nullable=False, default="")
