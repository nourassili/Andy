"""Incremental Item sync. No database transaction stays open during Plaid calls."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from time import sleep
from uuid import UUID

from plaid import Plaid, TransactionsSyncResponse
from plaid.core import ApiError
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from andy.plaid import SyncError
from andy.plaid.accounts import get_accounts, save_accounts
from andy.plaid.client import error_code
from andy.plaid.security import TokenCipher
from andy.plaid.transactions import apply_changes
from andy.postgres.models import PlaidItem, PlaidSyncRun, PlaidSyncState


@dataclass(frozen=True)
class SyncResult:
    accounts: int
    added: int
    modified: int
    removed: int
    ready: bool


def fetch_pages(client: Plaid, token: str, cursor: str | None) -> list[TransactionsSyncResponse]:
    delays = iter((1, 2, 4, 8))
    while True:
        delay = next(delays, None)
        pages = []
        position = cursor
        try:
            while True:
                params = {"cursor": position} if position else {}
                page = client.transactions.sync(access_token=token, count=500, **params)
                pages.append(page)
                if not page.has_more:
                    break
                if not page.next_cursor or page.next_cursor == position:
                    raise SyncError("Plaid pagination did not advance.")
                position = page.next_cursor

            # New Items may initially return no history and an empty cursor.
            if page.next_cursor or delay is None:
                return pages
        except ApiError as exc:
            if delay is None or error_code(exc) not in {
                "TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION",
                "PRODUCT_NOT_READY",
            }:
                raise
        # Discard partial pages and restart from the last committed cursor.
        sleep(delay)


def _start_run(session: Session, item_id: UUID) -> PlaidSyncRun:
    # Serialize claims on this Item. Recover abandoned CLI runs after five minutes.
    state = session.get(PlaidSyncState, item_id, with_for_update=True)
    if state is None:
        raise SyncError("This Item has no sync state.")
    previous = session.scalar(
        select(PlaidSyncRun).where(
            PlaidSyncRun.item_id == item_id, PlaidSyncRun.status == "running"
        )
    )
    if previous:
        if previous.started_at > datetime.now(UTC) - timedelta(minutes=5):
            raise SyncError("This Item is already syncing. Retry in a few minutes.")
        previous.status = "failed"
        previous.error_code = "INTERRUPTED"
        previous.completed_at = func.now()

    state.last_attempt_at = func.now()
    run = PlaidSyncRun(
        item_id=item_id,
        trigger_type="manual" if state.initial_sync_complete else "initial",
        starting_cursor=state.cursor,
    )
    session.add(run)
    session.flush()
    return run


def sync_item(
    factory: sessionmaker[Session], client: Plaid, cipher: TokenCipher, item_id: UUID
) -> SyncResult:
    with factory.begin() as session:
        item = session.get(PlaidItem, item_id)
        if item is None or item.status != "active":
            raise SyncError("The Plaid Item is missing or inactive.")
        token = cipher.decrypt(item.access_token_encrypted)
        plaid_id = item.plaid_item_id
        run = _start_run(session, item_id)
        run_id, cursor = run.id, run.starting_cursor

    try:
        pages = fetch_pages(client, token, cursor)
        accounts = get_accounts(client, token, plaid_id)
        last = pages[-1]
        with factory.begin() as session:
            state = session.get(PlaidSyncState, item_id, with_for_update=True)
            run = session.get(PlaidSyncRun, run_id)
            item = session.get(PlaidItem, item_id)
            if run.status != "running" or state.cursor != cursor or item.status != "active":
                raise SyncError("The Item or sync changed during import. Retry the command.")

            ids = save_accounts(session, item, accounts)
            apply_changes(session, item.user_id, ids, pages)
            status = last.transactions_update_status
            state.cursor = last.next_cursor or cursor
            state.transactions_update_status = status
            if status in {"INITIAL_UPDATE_COMPLETE", "HISTORICAL_UPDATE_COMPLETE"}:
                state.initial_sync_complete = True
            if status == "HISTORICAL_UPDATE_COMPLETE":
                state.historical_sync_complete = True
            state.last_success_at = func.now()
            state.last_error_code = state.last_error_message = None

            run.ending_cursor = state.cursor
            run.pages_fetched = len(pages)
            run.plaid_request_ids = [page.request_id for page in pages]
            run.transactions_added = sum(len(page.added) for page in pages)
            run.transactions_modified = sum(len(page.modified) for page in pages)
            run.transactions_removed = sum(len(page.removed) for page in pages)
            run.status = "completed"
            run.completed_at = func.now()
            return SyncResult(
                accounts=len(accounts),
                added=run.transactions_added,
                modified=run.transactions_modified,
                removed=run.transactions_removed,
                ready=state.initial_sync_complete,
            )
    except (Exception, KeyboardInterrupt) as exc:
        # The data transaction rolled back. Record only a safe code, never raw payloads.
        with factory.begin() as session:
            state = session.get(PlaidSyncState, item_id, with_for_update=True)
            run = session.get(PlaidSyncRun, run_id)
            if run.status == "running":
                run.status = "failed"
                run.completed_at = func.now()
                run.error_code = state.last_error_code = error_code(exc)
        raise
