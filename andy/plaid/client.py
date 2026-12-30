"""Plaid SDK configuration and safe error handling."""

import re

from plaid import Plaid, PlaidEnvironment
from plaid.core import ApiError

from andy.config import PlaidSettings


def sandbox_client(settings: PlaidSettings) -> Plaid:
    return _client(settings, PlaidEnvironment.SANDBOX)


def production_client(settings: PlaidSettings) -> Plaid:
    return _client(settings, PlaidEnvironment.PRODUCTION)


def _client(settings: PlaidSettings, environment: PlaidEnvironment) -> Plaid:
    return Plaid(
        environment=environment,
        client_id=settings.client_id,
        secret=settings.secret,
        timeout=30,
        follow_redirects=False,
    )


def error_code(exc: BaseException) -> str:
    # The SDK's exception text contains the entire HTTP response.
    if isinstance(exc, ApiError):
        body = exc.body
        code = body.get("error_code") if isinstance(body, dict) else getattr(body, "error_code", None)
        if isinstance(code, str) and re.fullmatch(r"[A-Z0-9_]{1,100}", code):
            return code
    return type(exc).__name__
