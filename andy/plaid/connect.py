"""Connect one real US bank through Hosted Link, then sync it on subsequent runs."""

import argparse
import webbrowser
from time import monotonic, sleep
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from plaid import Plaid
from plaid.core import ApiError
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from andy.config import load_plaid_settings
from andy.plaid import SyncError
from andy.plaid.client import error_code, production_client
from andy.plaid.security import TokenCipher
from andy.plaid.sync import sync_item
from andy.postgres.models import PlaidItem, PlaidSyncState, User
from andy.postgres.session import create_session_factory

PRODUCTION_EMAIL = "plaid-production@andy.invalid"
LINK_LIFETIME = 900


def hosted_link(client: Plaid, user_id: UUID, days: int):
    """Only the browser and this process handle the temporary Link session."""
    link = client.link.create_token(
        client_name="Andy",
        language="en",
        country_codes=["US"],
        products=["transactions"],
        user={"client_user_id": str(user_id)},
        transactions={"days_requested": days},
        hosted_link={"url_lifetime_seconds": LINK_LIFETIME},
    )
    hosted_url = link.hosted_link_url or ""
    url = urlsplit(hosted_url)
    if url.scheme != "https" or url.hostname != "secure.plaid.com":
        raise SyncError("Plaid did not return a valid Hosted Link URL.")

    print("Complete Plaid Link in your browser. Keep this terminal open.", flush=True)
    deadline = monotonic() + LINK_LIFETIME
    if not webbrowser.open(hosted_url):
        raise SyncError("Could not open your browser. Check your default browser and retry.")

    while monotonic() < deadline:
        sleep(3)
        response = client.link.get_token(link_token=link.link_token)
        sessions = response.link_sessions or []
        for session in sessions:
            results = session.results.item_add_results if session.results else []
            if results:
                if len(results) != 1:
                    raise SyncError("Expected a single bank connection.")
                return results[0].public_token, results[0].institution
            if session.on_success:  # Legacy Link response format.
                metadata = session.on_success.metadata
                return session.on_success.public_token, metadata.institution if metadata else None
        if sessions and all(s.exit or s.on_exit for s in sessions):
            raise SyncError("Plaid Link closed without connecting a bank.")
    raise SyncError("Plaid Link timed out. Run the command again to start a new session.")


def saved_item(factory: sessionmaker[Session]) -> UUID | None:
    with factory() as session:
        user = session.scalar(select(User).where(User.email == PRODUCTION_EMAIL))
        if user is None:
            return None
        items = session.scalars(select(PlaidItem).where(PlaidItem.user_id == user.id)).all()
        if user.status != "active" or len(items) != 1:
            raise SyncError("Expected one bank connection for the active Production CLI user.")
        if items[0].status == "disconnected":
            raise SyncError("The Production Item has already been disconnected.")
        return items[0].id


def connect(factory: sessionmaker[Session], client: Plaid, cipher: TokenCipher, days: int) -> UUID:
    user_id = uuid4()
    public_token, institution = hosted_link(client, user_id, days)
    # A second CLI may have completed Link while the browser was open.
    if saved_item(factory) is not None:
        raise SyncError("A Production connection was already saved. Rerun to sync it.")
    exchange = client.item.exchange_public_token(public_token=public_token)
    # Save before fetching accounts so a failed first sync never requires a second link.
    try:
        with factory.begin() as session:
            item = PlaidItem(
                user=User(id=user_id, email=PRODUCTION_EMAIL, full_name="Andy Production"),
                plaid_item_id=exchange.item_id,
                access_token_encrypted=cipher.encrypt(exchange.access_token),
                institution_id=institution.institution_id if institution else None,
                institution_name=institution.name if institution else None,
                consented_at=func.now(),
                sync_state=PlaidSyncState(),
            )
            session.add(item)
            session.flush()
            return item.id
    except SQLAlchemyError:
        raise SyncError(
            "Plaid exchanged the token, but the database save could not be confirmed. "
            "Check Neon and the Plaid Dashboard before linking again."
        ) from None


def disconnect(
    factory: sessionmaker[Session], client: Plaid, cipher: TokenCipher, item_id: UUID
) -> None:
    with factory() as session:
        item = session.get(PlaidItem, item_id)
        token = cipher.decrypt(item.access_token_encrypted)
    client.item.remove(access_token=token)
    try:
        with factory.begin() as session:
            item = session.get(PlaidItem, item_id, with_for_update=True)
            item.status = "disconnected"
            item.disconnected_at = func.now()
    except SQLAlchemyError:
        raise SyncError("Plaid revoked access, but the Neon status update could not be confirmed.") from None
    print("Production connection revoked. Imported data remains in PostgreSQL.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument(
        "--disconnect", action="store_true",
        help="Revoke the Production Item at Plaid. Keep the imported rows in PostgreSQL.",
    )
    options.add_argument(
        "--days", type=int,
        help="History to request at first link (30–730 days, default 30).",
    )
    args = parser.parse_args()
    if args.days is not None and not 30 <= args.days <= 730:
        parser.error("--days must be between 30 and 730")
    try:
        settings = load_plaid_settings(production=True)
        factory = create_session_factory()
    except ValueError as exc:
        raise SystemExit(str(exc)) from None

    try:
        cipher = TokenCipher(settings.encryption_key)
        client = production_client(settings)
        item_id = saved_item(factory)
        if args.disconnect:
            if item_id is None:
                raise SyncError("No Production connection to disconnect.")
            disconnect(factory, client, cipher, item_id)
            return

        if item_id is None:
            days = args.days or 30
            print(f"Plaid Production: requesting {days} days of real bank data for PostgreSQL.")
            item_id = connect(factory, client, cipher, days)
        elif args.days is not None:
            print("Already connected. The initial history window cannot be changed.")
        print("Syncing the saved Production connection...", flush=True)
        result = sync_item(factory, client, cipher, item_id)
        print(f"Accounts: {result.accounts}")
        print(f"Transactions: {result.added} added, {result.modified} modified, {result.removed} removed")
        if not result.ready:
            print("Plaid is preparing transactions. Run this command again shortly.")
    except SyncError as exc:
        raise SystemExit(str(exc)) from None
    except ApiError as exc:
        raise SystemExit(f"Plaid Production request failed: {error_code(exc)}") from None
    except SQLAlchemyError as exc:
        raise SystemExit(f"PostgreSQL error ({error_code(exc)}). Check DATABASE_URL and the schema.") from None
    except KeyboardInterrupt:
        raise SystemExit("Production command interrupted.") from None
    except Exception as exc:
        # Never dump raw provider responses, access tokens or database parameters.
        raise SystemExit(f"Production command failed: {error_code(exc)}") from None


if __name__ == "__main__":
    main()
