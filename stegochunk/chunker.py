"""Container file + pemecahan (chunking) byte stream."""

import hashlib
import zlib
from pathlib import Path


def build_container(name: str, data: bytes, compress: bool = False) -> bytes:
    """flag(1) | sha256(data)(32) | len(name)(2) | name | payload."""
    payload = zlib.compress(data, 9) if compress else data
    name_b = Path(name).name.encode("utf-8")
    return (
        bytes([1 if compress else 0])
        + hashlib.sha256(data).digest()
        + len(name_b).to_bytes(2, "big")
        + name_b
        + payload
    )


def parse_container(container: bytes) -> tuple[str, bytes]:
    """Kembalikan (nama_file, data_asli) dan verifikasi SHA-256 seluruh file."""
    flag = container[0]
    digest = container[1:33]
    name_len = int.from_bytes(container[33:35], "big")
    name = container[35:35 + name_len].decode("utf-8", errors="replace")
    payload = container[35 + name_len:]
    data = zlib.decompress(payload) if flag & 1 else payload
    if hashlib.sha256(data).digest() != digest:
        raise ValueError("SHA-256 file hasil rekonstruksi tidak cocok")
    return (Path(name).name or "output.bin"), data


def split(data: bytes, size: int) -> list[bytes]:
    if size <= 0:
        raise ValueError("ukuran chunk harus > 0")
    return [data[i:i + size] for i in range(0, len(data), size)]
