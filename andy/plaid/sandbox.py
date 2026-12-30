"""Import one simulated bank into PostgreSQL with python -m andy.plaid.sandbox."""

import argparse
from getpass import getpass
from uuid import UUID

from plaid import Plaid
from plaid.core import ApiError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from andy.config import load_plaid_settings
from andy.plaid import SyncError
from andy.plaid.client import error_code, sandbox_client
from andy.plaid.security import TokenCipher
from andy.plaid.sync import sync_item
from andy.postgres.models import PlaidItem, PlaidSyncState, User
from andy.postgres.session import create_session_factory

SANDBOX_EMAIL = "plaid-sandbox@andy.invalid"
STUDIO_EMAIL = "plaid-studio@andy.invalid"
INSTITUTION_ID = "ins_109508"  # First Platypus Bank


def sandbox_item(
    factory: sessionmaker[Session], client: Plaid, cipher: TokenCipher, *, studio: bool = False
) -> UUID:
    email = STUDIO_EMAIL if studio else SANDBOX_EMAIL
    with factory() as session:
        user = session.scalar(select(User).where(User.email == email))
        if user:
            items = session.scalars(select(PlaidItem).where(PlaidItem.user_id == user.id)).all()
            if user.status != "active" or len(items) != 1:
                raise SyncError("Expected one Item for the active Sandbox user.")
            print(f"Reusing {items[0].institution_name or 'saved Sandbox Item'}.")
            return items[0].id

    if studio:
        token = getpass("Sandbox Studio access token (hidden): ").strip()
        if not token.startswith("access-sandbox-"):
            raise SyncError("Use the access-sandbox-… token from Studio, not the Item ID.")
        remote = client.item.get(access_token=token).item
        plaid_id = remote.item_id
        institution_id = remote.institution_id
        institution_name = remote.institution_name
    else:
        public = client.sandbox.create_public_token(
            institution_id=INSTITUTION_ID,
            initial_products=["transactions"],
            options={"override_username": "user_transactions_dynamic", "override_password": "pass_good"},
        )
        exchange = client.item.exchange_public_token(public_token=public.public_token)
        token, plaid_id = exchange.access_token, exchange.item_id
        institution_id, institution_name = INSTITUTION_ID, "First Platypus Bank"

    # Persist the connection first so a failed initial sync can resume on rerun.
    with factory.begin() as session:
        if studio and session.scalar(select(PlaidItem.id).where(PlaidItem.plaid_item_id == plaid_id)):
            raise SyncError("This Item is already connected to another local user.")
        item = PlaidItem(
            user=User(email=email, full_name="Andy Sandbox"),
            plaid_item_id=plaid_id,
            access_token_encrypted=cipher.encrypt(token),
            institution_id=institution_id,
            institution_name=institution_name,
            sync_state=PlaidSyncState(),
        )
        session.add(item)
        session.flush()
        return item.id


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--studio", action="store_true",
        help="Sync an existing Sandbox Studio Item. Prompt for its access token on first use.",
    )
    args = parser.parse_args()
    try:
        settings = load_plaid_settings()
        factory = create_session_factory()
    except ValueError as exc:
        raise SystemExit(str(exc)) from None

    try:
        cipher = TokenCipher(settings.encryption_key)
        client = sandbox_client(settings)
        print("Connecting to Plaid Sandbox...", flush=True)
        item_id = sandbox_item(factory, client, cipher, studio=args.studio)
        print("Syncing accounts and transactions...", flush=True)
        result = sync_item(factory, client, cipher, item_id)
    except SyncError as exc:
        raise SystemExit(str(exc)) from None
    except ApiError as exc:
        raise SystemExit(f"Plaid Sandbox request failed: {error_code(exc)}") from None
    except SQLAlchemyError as exc:
        raise SystemExit(
            f"PostgreSQL error ({error_code(exc)}). Check DATABASE_URL and the Neon schema."
        ) from None
    except Exception as exc:
        # SDK and driver error details may contain credentials or financial data.
        raise SystemExit(f"Sandbox import failed: {error_code(exc)}") from None

    print(f"Accounts: {result.accounts}")
    print(f"Transactions: {result.added} added, {result.modified} modified, {result.removed} removed")
    if not result.ready:
        print("Plaid is still preparing transactions. Run the same command again shortly.")


if __name__ == "__main__":
    main()
