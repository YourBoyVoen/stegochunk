"""Buat gambar cover sintetis (gradasi + noise halus) untuk uji coba.

Untuk pengujian di laporan, sebaiknya pakai foto asli (PNG) agar hasil PSNR/steganalisis realistis.
Pemakaian: python tools/make_test_covers.py covers/ --count 8 --size 400
"""

import argparse
from pathlib import Path

import numpy as np
from PIL import Image


def make_cover(size: int, seed: int) -> Image.Image:
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:size, 0:size]
    base = np.stack([
        128 + 100 * np.sin(x / (30 + seed % 7) + seed),
        128 + 100 * np.cos(y / (25 + seed % 5)),
        128 + 100 * np.sin((x + y) / (40 + seed % 3)),
    ], axis=-1)
    img = np.clip(base + rng.normal(0, 6, base.shape), 0, 255).astype(np.uint8)
    return Image.fromarray(img, "RGB")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--count", type=int, default=8)
    ap.add_argument("--size", type=int, default=400)
    a = ap.parse_args()
    Path(a.out).mkdir(parents=True, exist_ok=True)
    for i in range(a.count):
        make_cover(a.size, i).save(Path(a.out) / f"cover_{i + 1:02d}.png")
    print(f"{a.count} cover dibuat di {a.out}")
