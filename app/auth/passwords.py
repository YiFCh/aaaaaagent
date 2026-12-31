"""Password hash and opaque bearer session token using standard primitives."""

import hashlib
import hmac
import secrets


def hash_password(password):
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode(), bytes.fromhex(salt), 600000
    )
    return f"{salt}:{digest.hex()}"


def verify_password(password, encoded):
    salt, expected = encoded.split(":")
    actual = hashlib.pbkdf2_hmac(
        "sha256", password.encode(), bytes.fromhex(salt), 600000
    )
    return hmac.compare_digest(actual.hex(), expected)


def hash_token(token):
    return hashlib.sha256(token.encode()).hexdigest()
