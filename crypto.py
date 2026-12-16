"""Ed25519 signing and verification for TQ2 QR payloads (cryptography library).

Key management in this prototype (see docs/SECURITY_LIMITATIONS.md)
  * Keys are DEMONSTRATION TEST KEYS generated on the local machine on first use.
  * Private keys are written as unencrypted PKCS#8 PEM files into the key directory (default
    "local_keys/"). That directory is excluded from the release package and must never be committed.
  * Only public keys (raw 32-byte values, base64url) are written to the merchant registry.
  * Nothing in the Flask API or the Streamlit UI returns a private key.
"""
import base64
import os

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey


def _b64url(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(text):
    if not isinstance(text, str):
        raise ValueError("not text")
    return base64.urlsafe_b64decode((text + "=" * (-len(text) % 4)).encode("ascii"))


def generate_private_key():
    return Ed25519PrivateKey.generate()


def public_key_b64(private_key):
    raw = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)
    return _b64url(raw)


def load_public_key(public_b64):
    """Raw Ed25519 public key from registry text. Raises ValueError for anything else."""
    raw = _b64url_decode(public_b64)
    if len(raw) != 32:
        raise ValueError("an Ed25519 public key is 32 bytes")
    return Ed25519PublicKey.from_public_bytes(raw)


def sign(private_key, message):
    """Signature as 86 base64url characters (64 raw bytes)."""
    return _b64url(private_key.sign(message))


def verify(public_b64, message, signature_b64):
    """True only for a valid Ed25519 signature by the given key. Never raises on bad input."""
    try:
        public = load_public_key(public_b64)
        signature = _b64url_decode(signature_b64)
        if len(signature) != 64:
            return False
        public.verify(signature, message)
        return True
    except (InvalidSignature, ValueError, TypeError):
        return False


def save_private_key(path, private_key):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption())
    with open(path, "wb") as f:
        f.write(pem)


def load_private_key(path):
    with open(path, "rb") as f:
        key = serialization.load_pem_private_key(f.read(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("not an Ed25519 private key")
    return key
