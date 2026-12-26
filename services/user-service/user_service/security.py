from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

_hasher = PasswordHasher()

# A real hash for "not-the-password". Verifying it for unknown accounts keeps
# failed-login timing closer to the wrong-password path.
_dummy_hash = _hasher.hash("karvan-dummy-password-for-timing")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def spend_dummy_verification() -> None:
    verify_password("wrong", _dummy_hash)
