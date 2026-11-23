"""Kriptografi: derivasi kunci (scrypt + HKDF) dan AES-256-GCM per chunk."""

import hashlib
import os

from Crypto.Cipher import AES
from Crypto.Hash import SHA256
from Crypto.Protocol.KDF import HKDF, scrypt

KEY_LEN = 32      # AES-256
NONCE_LEN = 12    # standar GCM
TAG_LEN = 16
HASH_LEN = 32     # SHA-256

# Salt tetap: dibutuhkan karena posisi piksel (yang bergantung pada kunci)
# harus diketahui penerima SEBELUM ia bisa membaca metadata apa pun.
# Keterbatasan ini dibahas di laporan.
_MASTER_SALT = b"stegochunk-v1-master-salt"


class IntegrityError(ValueError):
    """Chunk gagal diverifikasi (kunci salah, data rusak, atau dimanipulasi)."""


def derive_master_key(password: str) -> bytes:
    """Password -> master key 32 byte (scrypt, memory-hard)."""
    return scrypt(password.encode("utf-8"), _MASTER_SALT, KEY_LEN, N=2 ** 15, r=8, p=1)


def _hkdf(master: bytes, context: bytes, salt: bytes | None = None) -> bytes:
    return HKDF(master, KEY_LEN, salt or None, SHA256, context=context)


def chunk_key(master: bytes, file_id: bytes, index: int) -> bytes:
    """Kunci AES unik per chunk, diturunkan dari master via HKDF."""
    return _hkdf(master, b"chunk|" + index.to_bytes(2, "big"), salt=file_id)


def position_key(master: bytes) -> bytes:
    """Kunci yang menentukan urutan piksel tempat bit disisipkan."""
    return _hkdf(master, b"stego-positions")


def shuffle_seed(shuffle_material: bytes, file_id: bytes) -> int:
    """Seed pengacak penempatan chunk -> gambar cover (sisi pengirim)."""
    return int.from_bytes(_hkdf(shuffle_material, b"cover-shuffle", salt=file_id), "big")


def _aad(file_id: bytes, index: int, total: int) -> bytes:
    return file_id + index.to_bytes(2, "big") + total.to_bytes(2, "big")


def encrypt_chunk(master: bytes, file_id: bytes, index: int, total: int, chunk: bytes) -> bytes:
    """Return nonce | ciphertext | tag.  Plaintext = SHA-256(chunk) || chunk."""
    cipher = AES.new(chunk_key(master, file_id, index), AES.MODE_GCM, nonce=os.urandom(NONCE_LEN))
    cipher.update(_aad(file_id, index, total))
    ct, tag = cipher.encrypt_and_digest(hashlib.sha256(chunk).digest() + chunk)
    return cipher.nonce + ct + tag


def decrypt_chunk(master: bytes, file_id: bytes, index: int, total: int, data: bytes) -> bytes:
    if len(data) < NONCE_LEN + TAG_LEN + HASH_LEN:
        raise IntegrityError("data terlalu pendek")
    nonce, ct, tag = data[:NONCE_LEN], data[NONCE_LEN:-TAG_LEN], data[-TAG_LEN:]
    cipher = AES.new(chunk_key(master, file_id, index), AES.MODE_GCM, nonce=nonce)
    cipher.update(_aad(file_id, index, total))
    try:
        plain = cipher.decrypt_and_verify(ct, tag)
    except ValueError as exc:
        raise IntegrityError("autentikasi GCM gagal (kunci salah / data rusak)") from exc
    digest, chunk = plain[:HASH_LEN], plain[HASH_LEN:]
    if hashlib.sha256(chunk).digest() != digest:
        raise IntegrityError("checksum SHA-256 chunk tidak cocok")
    return chunk
