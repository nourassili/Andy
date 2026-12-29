"""SQLAlchemy mappings for the existing Neon public schema."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any
from uuid import UUID

from sqlalchemy import (
    CHAR,
    BigInteger,
    CheckConstraint,
    DateTime,
    FetchedValue,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    MetaData,
    Text,
    UniqueConstraint,
    and_,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, BYTEA, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, foreign, mapped_column, relationship


class Base(DeclarativeBase):
    metadata = MetaData(
        schema="public",
        naming_convention={
            "pk": "%(table_name)s_pkey",
            "uq": "%(table_name)s_%(column_0_N_name)s_key",
            "fk": "%(table_name)s_%(column_0_N_name)s_fkey",
        },
    )
    type_annotation_map = {str: Text, datetime: DateTime(timezone=True)}


GeneratedId = Annotated[
    UUID, mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
]
DefaultNow = Annotated[
    datetime, mapped_column(DateTime(timezone=True), server_default=text("now()"))
]
# PostgreSQL's set_updated_at trigger supplies the new value on update.
UpdatedAt = Annotated[
    datetime,
    mapped_column(DateTime(timezone=True), server_default=text("now()"), server_onupdate=FetchedValue()),
]
Counter = Annotated[int, mapped_column(server_default=text("0"))]


# Keep both columns in each ownership join. Only the direct User relationship
# writes user_id, so assigning a different user's item or account cannot change it.
def _item_accounts():
    return and_(PlaidItem.id == foreign(Account.item_id), PlaidItem.user_id == Account.user_id)


def _account_transactions():
    return and_(
        Account.id == foreign(Transaction.account_id),
        Account.user_id == Transaction.user_id,
    )


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'active', 'disabled')", name="valid_user_status"),
    )

    id: Mapped[GeneratedId]
    email: Mapped[str | None] = mapped_column(unique=True)
    full_name: Mapped[str | None]
    timezone: Mapped[str] = mapped_column(server_default="America/New_York")
    default_currency: Mapped[str] = mapped_column(CHAR(3), server_default="USD")
    status: Mapped[str] = mapped_column(server_default="active")
    created_at: Mapped[DefaultNow]
    updated_at: Mapped[UpdatedAt]

    phone_numbers: Mapped[list[UserPhoneNumber]] = relationship(back_populates="user")
    plaid_items: Mapped[list[PlaidItem]] = relationship(back_populates="user")
    accounts: Mapped[list[Account]] = relationship(back_populates="user")
    transactions: Mapped[list[Transaction]] = relationship(back_populates="user")


class UserPhoneNumber(Base):
    __tablename__ = "user_phone_numbers"
    __table_args__ = (
        Index("idx_phone_numbers_user", "user_id"),
        Index("idx_primary_phone_per_user", "user_id", unique=True,
              postgresql_where=text("is_primary = true")),
    )

    id: Mapped[GeneratedId]
    user_id: Mapped[UUID] = mapped_column(ForeignKey("public.users.id"))
    phone_number: Mapped[str] = mapped_column(unique=True)
    verified_at: Mapped[datetime | None]
    is_primary: Mapped[bool] = mapped_column(server_default=text("true"))
    created_at: Mapped[DefaultNow]

    user: Mapped[User] = relationship(back_populates="phone_numbers")


class PlaidItem(Base):
    __tablename__ = "plaid_items"
    __table_args__ = (
        UniqueConstraint("id", "user_id"),
        CheckConstraint(
            "status IN ('active', 'login_required', 'disconnected', 'error')",
            name="valid_item_status",
        ),
        Index("idx_plaid_items_user", "user_id"),
    )

    id: Mapped[GeneratedId]
    user_id: Mapped[UUID] = mapped_column(ForeignKey("public.users.id"))
    plaid_item_id: Mapped[str] = mapped_column(unique=True)
    access_token_encrypted: Mapped[bytes] = mapped_column(BYTEA, deferred=True)
    institution_id: Mapped[str | None]
    institution_name: Mapped[str | None]
    status: Mapped[str] = mapped_column(server_default="active")
    consented_at: Mapped[datetime | None]
    disconnected_at: Mapped[datetime | None]
    created_at: Mapped[DefaultNow]
    updated_at: Mapped[UpdatedAt]

    user: Mapped[User] = relationship(back_populates="plaid_items")
    accounts: Mapped[list[Account]] = relationship(
        primaryjoin=_item_accounts, back_populates="item"
    )
    sync_state: Mapped[PlaidSyncState | None] = relationship(back_populates="item")
    sync_runs: Mapped[list[PlaidSyncRun]] = relationship(back_populates="item")
    sync_jobs: Mapped[list[SyncJob]] = relationship(back_populates="item")
    webhook_events: Mapped[list[WebhookEvent]] = relationship(back_populates="item")


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (
        UniqueConstraint("id", "user_id"),
        ForeignKeyConstraint(
            ["item_id", "user_id"], ["public.plaid_items.id", "public.plaid_items.user_id"]
        ),
        Index("idx_accounts_item", "item_id"),
        Index("idx_accounts_user", "user_id"),
    )

    id: Mapped[GeneratedId]
    user_id: Mapped[UUID] = mapped_column(ForeignKey("public.users.id"))
    item_id: Mapped[UUID]
    plaid_account_id: Mapped[str] = mapped_column(unique=True)
    name: Mapped[str]
    official_name: Mapped[str | None]
    mask: Mapped[str | None]
    account_type: Mapped[str | None]
    account_subtype: Mapped[str | None]
    iso_currency_code: Mapped[str | None] = mapped_column(CHAR(3))
    unofficial_currency_code: Mapped[str | None]
    is_active: Mapped[bool] = mapped_column(server_default=text("true"))
    created_at: Mapped[DefaultNow]
    updated_at: Mapped[UpdatedAt]

    user: Mapped[User] = relationship(back_populates="accounts")
    item: Mapped[PlaidItem] = relationship(primaryjoin=_item_accounts, back_populates="accounts")
    transactions: Mapped[list[Transaction]] = relationship(
        primaryjoin=_account_transactions, back_populates="account"
    )


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["account_id", "user_id"], ["public.accounts.id", "public.accounts.user_id"]
        ),
        CheckConstraint(
            "source <> 'manual' OR plaid_transaction_id IS NULL",
            name="manual_transaction_no_plaid_id",
        ),
        CheckConstraint(
            "source <> 'plaid' OR (plaid_transaction_id IS NOT NULL AND account_id IS NOT NULL)",
            name="plaid_transaction_required",
        ),
        CheckConstraint("source IN ('plaid', 'manual')", name="valid_transaction_source"),
        CheckConstraint(
            "transaction_type IN ('expense', 'income', 'refund', 'transfer', "
            "'credit_card_payment', 'fee', 'unknown')",
            name="valid_transaction_type",
        ),
        Index(
            "idx_transactions_active_spending", "user_id", "transaction_date",
            postgresql_where=text("removed_at IS NULL AND pending = false AND is_excluded = false"),
        ),
        Index("idx_transactions_pending_id", "pending_transaction_id",
              postgresql_where=text("pending_transaction_id IS NOT NULL")),
        Index("idx_transactions_plaid_id", "plaid_transaction_id", unique=True,
              postgresql_where=text("plaid_transaction_id IS NOT NULL")),
        Index("idx_transactions_user_merchant", "user_id", "merchant_name"),
    )

    id: Mapped[GeneratedId]
    user_id: Mapped[UUID] = mapped_column(ForeignKey("public.users.id"))
    account_id: Mapped[UUID | None]
    source: Mapped[str] = mapped_column(server_default="plaid")
    plaid_transaction_id: Mapped[str | None]
    pending_transaction_id: Mapped[str | None]
    amount_cents: Mapped[int] = mapped_column(BigInteger)
    iso_currency_code: Mapped[str | None] = mapped_column(CHAR(3))
    unofficial_currency_code: Mapped[str | None]
    transaction_date: Mapped[date]
    authorized_date: Mapped[date | None]
    name: Mapped[str]
    merchant_name: Mapped[str | None]
    payment_channel: Mapped[str | None]
    category_primary: Mapped[str | None]
    category_detailed: Mapped[str | None]
    category_confidence: Mapped[str | None]
    transaction_type: Mapped[str] = mapped_column(server_default="unknown")
    pending: Mapped[bool] = mapped_column(server_default=text("false"))
    is_excluded: Mapped[bool] = mapped_column(server_default=text("false"))
    removed_at: Mapped[datetime | None]
    created_at: Mapped[DefaultNow]
    updated_at: Mapped[UpdatedAt]

    user: Mapped[User] = relationship(back_populates="transactions")
    account: Mapped[Account | None] = relationship(
        primaryjoin=_account_transactions, back_populates="transactions"
    )


Index("idx_transactions_account_date", Transaction.account_id, Transaction.transaction_date.desc())
Index(
    "idx_transactions_user_category_date",
    Transaction.user_id,
    Transaction.category_primary,
    Transaction.transaction_date.desc(),
)
Index("idx_transactions_user_date", Transaction.user_id, Transaction.transaction_date.desc())


class PlaidSyncState(Base):
    __tablename__ = "plaid_sync_state"

    item_id: Mapped[UUID] = mapped_column(ForeignKey("public.plaid_items.id"), primary_key=True)
    cursor: Mapped[str | None]
    transactions_update_status: Mapped[str | None]
    initial_sync_complete: Mapped[bool] = mapped_column(server_default=text("false"))
    historical_sync_complete: Mapped[bool] = mapped_column(server_default=text("false"))
    last_attempt_at: Mapped[datetime | None]
    last_success_at: Mapped[datetime | None]
    last_error_code: Mapped[str | None]
    last_error_message: Mapped[str | None]
    created_at: Mapped[DefaultNow]
    updated_at: Mapped[UpdatedAt]

    item: Mapped[PlaidItem] = relationship(back_populates="sync_state")


class PlaidSyncRun(Base):
    __tablename__ = "plaid_sync_runs"
    __table_args__ = (
        CheckConstraint("status IN ('running', 'completed', 'failed')", name="valid_sync_status"),
        CheckConstraint(
            "trigger_type IN ('initial', 'webhook', 'scheduled', 'manual')",
            name="valid_sync_trigger",
        ),
    )

    id: Mapped[GeneratedId]
    item_id: Mapped[UUID] = mapped_column(ForeignKey("public.plaid_items.id"))
    status: Mapped[str] = mapped_column(server_default="running")
    trigger_type: Mapped[str]
    starting_cursor: Mapped[str | None]
    ending_cursor: Mapped[str | None]
    plaid_request_ids: Mapped[list[str] | None] = mapped_column(ARRAY(Text))
    pages_fetched: Mapped[Counter]
    transactions_added: Mapped[Counter]
    transactions_modified: Mapped[Counter]
    transactions_removed: Mapped[Counter]
    error_code: Mapped[str | None]
    error_message: Mapped[str | None]
    started_at: Mapped[DefaultNow]
    completed_at: Mapped[datetime | None]

    item: Mapped[PlaidItem] = relationship(back_populates="sync_runs")


Index("idx_sync_runs_item_date", PlaidSyncRun.item_id, PlaidSyncRun.started_at.desc())


class SyncJob(Base):
    __tablename__ = "sync_jobs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed')", name="valid_job_status"
        ),
        Index("idx_sync_jobs_available", "available_at", postgresql_where=text("status = 'queued'")),
        Index("idx_sync_jobs_running_item", "item_id", unique=True,
              postgresql_where=text("status = 'running'")),
    )

    id: Mapped[GeneratedId]
    item_id: Mapped[UUID] = mapped_column(ForeignKey("public.plaid_items.id"))
    status: Mapped[str] = mapped_column(server_default="queued")
    attempts: Mapped[Counter]
    max_attempts: Mapped[int] = mapped_column(server_default=text("5"))
    available_at: Mapped[DefaultNow]
    locked_at: Mapped[datetime | None]
    completed_at: Mapped[datetime | None]
    last_error: Mapped[str | None]
    created_at: Mapped[DefaultNow]

    item: Mapped[PlaidItem] = relationship(back_populates="sync_jobs")


class WebhookEvent(Base):
    __tablename__ = "webhook_events"
    __table_args__ = (
        CheckConstraint(
            "status IN ('received', 'processing', 'processed', 'failed')",
            name="valid_webhook_status",
        ),
        Index("idx_webhook_events_status", "status", "received_at"),
    )

    id: Mapped[GeneratedId]
    item_id: Mapped[UUID | None] = mapped_column(ForeignKey("public.plaid_items.id"))
    provider: Mapped[str] = mapped_column(server_default="plaid")
    webhook_type: Mapped[str]
    webhook_code: Mapped[str]
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(server_default="received")
    attempts: Mapped[Counter]
    received_at: Mapped[DefaultNow]
    processed_at: Mapped[datetime | None]
    last_error: Mapped[str | None]

    item: Mapped[PlaidItem | None] = relationship(back_populates="webhook_events")


Index("idx_webhook_events_item", WebhookEvent.item_id, WebhookEvent.received_at.desc())
