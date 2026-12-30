"""Plaid account and transaction imports."""


class SyncError(Exception):
    """An actionable error safe to display without exposing provider data."""
