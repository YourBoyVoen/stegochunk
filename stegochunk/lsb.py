"""LSB steganografi dengan posisi piksel diacak oleh kunci (keyed LSB)."""

import numpy as np
from skimage.metrics import structural_similarity

HEADER_BITS = 32  # panjang blob (uint32) disisipkan lebih dulu

_perm_cache: dict = {}


def capacity_bytes(shape) -> int:
    """Kapasitas payload (byte) untuk gambar RGB berukuran shape=(H, W, 3)."""
    h, w, c = shape
    return (h * w * c - HEADER_BITS) // 8


def _positions(pos_key: bytes, n: int) -> np.ndarray:
    key = (pos_key, n)
    perm = _perm_cache.get(key)
    if perm is None:
        rng = np.random.RandomState(np.frombuffer(pos_key, dtype=np.uint32))
        perm = rng.permutation(n)
        if len(_perm_cache) >= 4:
            _perm_cache.clear()
        _perm_cache[key] = perm
    return perm


def embed(pixels: np.ndarray, blob: bytes, pos_key: bytes) -> np.ndarray:
    if len(blob) > capacity_bytes(pixels.shape):
        raise ValueError("blob melebihi kapasitas gambar")
    flat = pixels.reshape(-1).copy()
    perm = _positions(pos_key, flat.size)
    bits = np.unpackbits(np.frombuffer(len(blob).to_bytes(4, "big") + blob, dtype=np.uint8))
    idx = perm[:bits.size]
    flat[idx] = (flat[idx] & 0xFE) | bits
    return flat.reshape(pixels.shape)


def extract(pixels: np.ndarray, pos_key: bytes) -> bytes:
    flat = pixels.reshape(-1)
    perm = _positions(pos_key, flat.size)
    length = int.from_bytes(np.packbits(flat[perm[:HEADER_BITS]] & 1).tobytes(), "big")
    if length <= 0 or length > capacity_bytes(pixels.shape):
        raise ValueError("bukan stego-image (atau kunci salah)")
    bits = flat[perm[HEADER_BITS:HEADER_BITS + length * 8]] & 1
    return np.packbits(bits).tobytes()


def psnr(a: np.ndarray, b: np.ndarray) -> float:
    error = mse(a, b)
    return float("inf") if error == 0 else float(10 * np.log10(255.0 ** 2 / error))


def mse(a: np.ndarray, b: np.ndarray) -> float:
    if a.shape != b.shape:
        raise ValueError("ukuran gambar harus sama untuk menghitung MSE")
    difference = a.astype(np.float64) - b.astype(np.float64)
    return float(np.mean(difference ** 2))


def ssim(a: np.ndarray, b: np.ndarray) -> float | None:
    if a.shape != b.shape:
        raise ValueError("ukuran gambar harus sama untuk menghitung SSIM")
    min_dimension = min(a.shape[:2])
    window_size = min(7, min_dimension if min_dimension % 2 else min_dimension - 1)
    if window_size < 3:
        return None
    return float(
        structural_similarity(a, b, channel_axis=-1, data_range=255, win_size=window_size)
    )
