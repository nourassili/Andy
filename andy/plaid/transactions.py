"""Map Plaid updates to the ledger without changing user-managed fields."""

from uuid import UUID

from plaid import Transaction as PlaidTransaction
from plaid import TransactionsSyncResponse
from sqlalchemy import func, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from andy.money import cents_from_amount
from andy.plaid import SyncError
from andy.postgres.models import Transaction


def map_transaction(tx: PlaidTransaction) -> dict:
    category = tx.personal_finance_category
    return {
        "plaid_transaction_id": tx.transaction_id,
        "pending_transaction_id": tx.pending_transaction_id,
        "amount_cents": cents_from_amount(str(tx.amount)),
        "iso_currency_code": tx.iso_currency_code,
        "unofficial_currency_code": tx.unofficial_currency_code,
        "transaction_date": tx.date,
        "authorized_date": tx.authorized_date,
        "name": tx.name,
        "merchant_name": tx.merchant_name,
        "payment_channel": tx.payment_channel,
        "category_primary": category.primary if category else None,
        "category_detailed": category.detailed if category else None,
        "category_confidence": category.confidence_level if category else None,
        "pending": tx.pending,
        "removed_at": None,
    }


def apply_changes(
    session: Session,
    user_id: UUID,
    accounts: dict[str, UUID],
    pages: list[TransactionsSyncResponse],
) -> None:
    # A pending removal and its posted replacement can arrive on different pages.
    removed = set()
    table = Transaction.__table__
    for page in pages:
        rows = {}
        for tx in [*page.added, *page.modified]:
            if tx.account_id not in accounts:
                raise SyncError("Unknown account in Plaid updates. Retry to refresh accounts.")
            rows[tx.transaction_id] = {
                "user_id": user_id,
                "account_id": accounts[tx.account_id],
                "source": "plaid",
                **map_transaction(tx),
            }
            if not tx.pending and tx.pending_transaction_id:
                removed.add(tx.pending_transaction_id)
        removed.update(tx.transaction_id for tx in page.removed)
        if not rows:
            continue

        # One bounded insert per Plaid page. Never reassign ownership on conflict.
        stmt = insert(table).values(list(rows.values()))
        keys = next(iter(rows.values())).keys() - {
            "user_id", "account_id", "source", "plaid_transaction_id"
        }
        upsert = stmt.on_conflict_do_update(
            index_elements=[table.c.plaid_transaction_id],
            index_where=table.c.plaid_transaction_id.is_not(None),
            set_={key: stmt.excluded[key] for key in keys},
            where=(
                (table.c.user_id == stmt.excluded.user_id)
                & (table.c.account_id == stmt.excluded.account_id)
                & (table.c.source == "plaid")
            ),
        )
        saved = session.scalars(upsert.returning(table.c.id)).all()
        if len(saved) != len(rows):
            raise SyncError("A Plaid transaction ID already belongs to another account.")

    if removed:
        session.execute(
            update(table)
            .where(
                table.c.user_id == user_id,
                table.c.account_id.in_(accounts.values()),
                table.c.source == "plaid",
                table.c.plaid_transaction_id.in_(removed),
                table.c.removed_at.is_(None),
            )
            .values(removed_at=func.now())
        )
