"""Fetch account metadata outside the database transaction and save it by Item."""

from uuid import UUID

from plaid import AccountBase, Plaid
from sqlalchemy import select
from sqlalchemy.orm import Session

from andy.plaid import SyncError
from andy.postgres.models import Account, PlaidItem


def get_accounts(client: Plaid, token: str, plaid_item_id: str) -> list[AccountBase]:
    response = client.accounts.get(access_token=token)
    if response.item.item_id != plaid_item_id:
        raise SyncError("The token belongs to a different Plaid Item.")
    return response.accounts


def save_accounts(
    session: Session, item: PlaidItem, accounts: list[AccountBase]
) -> dict[str, UUID]:
    existing = session.scalars(
        select(Account).where(Account.item_id == item.id, Account.user_id == item.user_id)
    )
    by_id = {account.plaid_account_id: account for account in existing}
    active_ids = {source.account_id for source in accounts}
    for external_id, account in by_id.items():
        account.is_active = external_id in active_ids
    for source in accounts:
        account = by_id.get(source.account_id)
        if account is None:
            account = Account(
                user_id=item.user_id, item_id=item.id, plaid_account_id=source.account_id
            )
            session.add(account)
            by_id[source.account_id] = account
        account.name = source.name
        account.official_name = source.official_name
        account.mask = source.mask
        account.account_type = source.type
        account.account_subtype = source.subtype
        account.iso_currency_code = source.balances.iso_currency_code
        account.unofficial_currency_code = source.balances.unofficial_currency_code

    # Keep IDs for historical accounts so later removals can still be applied.
    session.flush()
    return {external_id: account.id for external_id, account in by_id.items()}
