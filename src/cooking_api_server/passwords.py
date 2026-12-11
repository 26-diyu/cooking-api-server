import hashlib
import hmac
import os
import re

# OWASP-recommended scrypt parameters (about 16 MB of memory per hash)
N, R, P = 2**14, 8, 5
HASH_PATTERN = re.compile(r"scrypt\$(\d+)\$(\d+)\$(\d+)\$([0-9a-f]{32})\$([0-9a-f]{128})")


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=64)


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    return f"scrypt${N}${R}${P}${salt.hex()}${_scrypt(password, salt, N, R, P).hex()}"


def is_hashed(stored: str) -> bool:
    return HASH_PATTERN.fullmatch(stored) is not None


def verify_password(password: str | None, stored: str | None) -> bool:
    if password is None or stored is None:
        return False
    match = HASH_PATTERN.fullmatch(stored)
    if match is None:
        return False
    n, r, p, salt, expected = match.groups()
    actual = _scrypt(password, bytes.fromhex(salt), int(n), int(r), int(p))
    return hmac.compare_digest(actual, bytes.fromhex(expected))
