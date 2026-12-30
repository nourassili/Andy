"""Authenticated encryption of Plaid access tokens stored as PostgreSQL BYTEA."""

from cryptography.fernet import Fernet, InvalidToken

from andy.plaid import SyncError


class TokenCipher:
    def __init__(self, key: str):
        try:
            self._cipher = Fernet(key)
        except ValueError:
            raise SyncError("TOKEN_ENCRYPTION_KEY must be a valid Fernet key.") from None

    def encrypt(self, token: str) -> bytes:
        return self._cipher.encrypt(token.encode())

    def decrypt(self, encrypted: bytes) -> str:
        try:
            return self._cipher.decrypt(encrypted).decode()
        except InvalidToken:
            raise SyncError("Cannot decrypt this Item. Check the original TOKEN_ENCRYPTION_KEY.") from None
