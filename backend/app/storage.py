"""Encrypted file store for deposit receipts and visit photos (NFR-SEC-05: AES-256)."""
import os
import secrets

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from . import config

_KEY_FILE = config.DATA_DIR / "secret.key"
ALLOWED = {"image/jpeg": ".jpg", "image/png": ".png", "application/pdf": ".pdf", "image/webp": ".webp"}
MAGIC = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG": "image/png", b"%PDF": "application/pdf", b"RIFF": "image/webp"}


def _key() -> bytes:
    if not _KEY_FILE.exists():
        _KEY_FILE.write_bytes(AESGCM.generate_key(bit_length=256))
    return _KEY_FILE.read_bytes()


def sniff(data: bytes) -> str | None:
    for magic, mime in MAGIC.items():
        if data.startswith(magic):
            return mime
    return None


def save_encrypted(data: bytes, folder: str) -> str:
    nonce = os.urandom(12)
    blob = nonce + AESGCM(_key()).encrypt(nonce, data, None)
    sub = config.FILES_DIR / folder
    sub.mkdir(parents=True, exist_ok=True)
    name = f"{folder}/{secrets.token_hex(12)}.bin"
    (config.FILES_DIR / name).write_bytes(blob)
    return name


def load_decrypted(rel_path: str) -> bytes:
    path = (config.FILES_DIR / rel_path).resolve()
    if config.FILES_DIR.resolve() not in path.parents:
        raise ValueError("bad path")
    blob = path.read_bytes()
    return AESGCM(_key()).decrypt(blob[:12], blob[12:], None)


def delete(rel_path: str | None):
    if not rel_path:
        return
    path = (config.FILES_DIR / rel_path).resolve()
    if config.FILES_DIR.resolve() in path.parents and path.exists():
        path.unlink()


def encrypt_bytes(data: bytes) -> bytes:
    nonce = os.urandom(12)
    return nonce + AESGCM(_key()).encrypt(nonce, data, None)


def decrypt_bytes(blob: bytes) -> bytes:
    return AESGCM(_key()).decrypt(blob[:12], blob[12:], None)
