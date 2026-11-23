"""Alur lengkap: send (chunk -> enkripsi -> embed) dan receive (extract -> dekripsi -> rakit)."""

from __future__ import annotations

import math
import os
import random
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.stats import chi2

from . import chunker, crypto, lsb

IMG_EXT = {".png", ".bmp"}   # hanya format lossless
BLOB_HEAD = 8 + 2 + 2        # file_id | index | total
CHUNK_OVERHEAD = BLOB_HEAD + crypto.NONCE_LEN + crypto.TAG_LEN + crypto.HASH_LEN  # 72 byte


class CapacityError(ValueError):
    pass


def _load_rgb(path) -> np.ndarray:
    return np.asarray(Image.open(path).convert("RGB"), dtype=np.uint8)


def _ciphertext_statistics(byte_counts: np.ndarray, sample_bytes: int) -> dict:
    if sample_bytes == 0:
        return {
            "sample_bytes": 0,
            "entropy_bits_per_byte": None,
            "chi_square": None,
            "chi_square_p_value": None,
        }

    probabilities = byte_counts[byte_counts > 0] / sample_bytes
    entropy = float(-np.sum(probabilities * np.log2(probabilities)))
    expected = sample_bytes / 256
    chi_square = float(np.sum((byte_counts - expected) ** 2 / expected))
    p_value = float(chi2.sf(chi_square, df=255)) if expected >= 5 else None
    return {
        "sample_bytes": sample_bytes,
        "entropy_bits_per_byte": round(entropy, 6),
        "chi_square": round(chi_square, 6),
        "chi_square_p_value": p_value,
    }


# ----------------------------------------------------------------------------- SEND
def send(file_path, cover_paths, out_dir, password, shuffle_password=None,
         compress=False, chunk_size=None, log=print) -> dict:
    file_path = Path(file_path)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    container = chunker.build_container(file_path.name, file_path.read_bytes(), compress)
    master = crypto.derive_master_key(password)
    pos_key = crypto.position_key(master)
    shuffle_material = crypto.derive_master_key(shuffle_password) if shuffle_password else master

    covers = []
    for p in cover_paths:
        arr = _load_rgb(p)
        covers.append((Path(p), arr, lsb.capacity_bytes(arr.shape)))
    if not covers:
        raise CapacityError("tidak ada gambar cover")

    # --- 1. tentukan ukuran chunk & kumpulan cover yang dipakai
    if chunk_size is None:
        ranked = sorted(covers, key=lambda c: c[2], reverse=True)
        pool = None
        for k in range(1, len(ranked) + 1):
            size = ranked[k - 1][2] - CHUNK_OVERHEAD
            if size <= 0:
                break
            if math.ceil(len(container) / size) <= k:
                chunk_size, pool = size, ranked[:k]
                break
        if pool is None:
            total_cap = sum(max(c[2] - CHUNK_OVERHEAD, 0) for c in covers)
            raise CapacityError(
                f"kapasitas tidak cukup: butuh {len(container)} byte, "
                f"total kapasitas efektif semua cover {total_cap} byte. Tambah cover / pakai --compress."
            )
    else:
        pool = [c for c in covers if c[2] - CHUNK_OVERHEAD >= chunk_size]

    chunks = chunker.split(container, chunk_size)
    n = len(chunks)
    if n > 65535:
        raise CapacityError("jumlah chunk melebihi 65535")
    if n > len(pool):
        raise CapacityError(f"butuh {n} cover untuk chunk {chunk_size} byte, hanya tersedia {len(pool)}")

    # --- 2. kunci pengacak: chunk mana masuk cover mana
    file_id = os.urandom(8)
    random.Random(crypto.shuffle_seed(shuffle_material, file_id)).shuffle(pool)
    pool = pool[:n]

    # nama file output diacak agar urutan tidak bisa ditebak dari nama
    names = [f"stego_{i + 1:03d}.png" for i in range(n)]
    random.SystemRandom().shuffle(names)

    # --- 3. enkripsi + embed
    images = []
    ciphertext_byte_counts = np.zeros(256, dtype=np.uint64)
    ciphertext_sample_bytes = 0
    for i, (chunk, (cpath, arr, cap)) in enumerate(zip(chunks, pool)):
        enc = crypto.encrypt_chunk(master, file_id, i, n, chunk)
        ciphertext = enc[crypto.NONCE_LEN:-crypto.TAG_LEN]
        ciphertext_byte_counts += np.bincount(
            np.frombuffer(ciphertext, dtype=np.uint8), minlength=256
        ).astype(np.uint64, copy=False)
        ciphertext_sample_bytes += len(ciphertext)
        blob = file_id + i.to_bytes(2, "big") + n.to_bytes(2, "big") + enc
        stego = lsb.embed(arr, blob, pos_key)
        Image.fromarray(stego, "RGB").save(out_dir / names[i], format="PNG")
        structural_similarity = lsb.ssim(arr, stego)
        info = {
            "stego": names[i], "cover": cpath.name, "chunk_index": i,
            "payload_bytes": len(blob), "capacity_bytes": cap,
            "usage_pct": round(100 * len(blob) / cap, 2),
            "mse": round(lsb.mse(arr, stego), 6),
            "psnr_db": round(lsb.psnr(arr, stego), 2),
            "ssim": round(structural_similarity, 6) if structural_similarity is not None else None,
        }
        images.append(info)
        log(f"  chunk {i + 1}/{n} -> {names[i]}  (cover: {cpath.name}, PSNR {info['psnr_db']} dB)")

    images.sort(key=lambda d: d["stego"])
    return {
        "file": file_path.name, "file_id": file_id.hex(),
        "original_bytes": file_path.stat().st_size, "container_bytes": len(container),
        "compressed": compress, "chunk_size": chunk_size, "chunks": n, "images": images,
        "ciphertext_statistics": _ciphertext_statistics(
            ciphertext_byte_counts, ciphertext_sample_bytes
        ),
    }


# -------------------------------------------------------------------------- RECEIVE
@dataclass
class ReceiveResult:
    ok: bool
    message: str
    output_path: str | None = None
    file_id: str | None = None
    total: int = 0
    found: list = field(default_factory=list)
    missing: list = field(default_factory=list)
    failed_images: list = field(default_factory=list)   # [(nama, alasan)]


def receive(stego_dir, out_dir, password, log=print) -> ReceiveResult:
    master = crypto.derive_master_key(password)
    pos_key = crypto.position_key(master)
    files = sorted(p for p in Path(stego_dir).iterdir() if p.suffix.lower() in IMG_EXT)

    groups: dict[bytes, dict[int, tuple[int, bytes]]] = {}
    failed = []
    duplicate_conflicts = []
    for p in files:
        try:
            blob = lsb.extract(_load_rgb(p), pos_key)
            if len(blob) < CHUNK_OVERHEAD:
                raise crypto.IntegrityError("blob terlalu pendek")
            fid = blob[:8]
            idx = int.from_bytes(blob[8:10], "big")
            total = int.from_bytes(blob[10:12], "big")
            if total == 0 or idx >= total:
                raise crypto.IntegrityError("metadata tidak valid")
            chunk = crypto.decrypt_chunk(master, fid, idx, total, blob[12:])
        except (ValueError, OSError) as exc:
            failed.append((p.name, str(exc)))
            log(f"  [GAGAL] {p.name}: {exc}")
            continue
        group = groups.setdefault(fid, {})
        chunk_data = (total, chunk)
        previous = group.get(idx)
        if previous is not None and previous != chunk_data:
            duplicate_conflicts.append((p.name, fid.hex(), idx))
            log(f"  [GAGAL] {p.name}: konflik duplikat chunk {idx + 1}")
            continue
        group[idx] = chunk_data
        log(f"  [OK]    {p.name}: chunk {idx + 1}/{total} terverifikasi")

    if failed:
        return ReceiveResult(
            False,
            f"{len(failed)} gambar gagal diekstrak atau diverifikasi. Seluruh unggahan ditolak.",
            failed_images=failed,
        )
    if duplicate_conflicts:
        names = [name for name, _, _ in duplicate_conflicts]
        chunks = sorted({index + 1 for _, _, index in duplicate_conflicts})
        return ReceiveResult(
            False,
            f"Konflik duplikat pada chunk {chunks}; seluruh unggahan ditolak "
            f"(gambar: {', '.join(names)}).",
            failed_images=[],
        )
    if not groups:
        return ReceiveResult(False, "Tidak ada chunk valid (kunci salah atau bukan stego-image).",
                             failed_images=failed)

    if len(groups) > 1:
        return ReceiveResult(
            False,
            f"Unggahan berisi {len(groups)} transfer berbeda; gunakan gambar dari satu transfer saja.",
        )

    fid = next(iter(groups))
    got = groups[fid]
    totals = {t for t, _ in got.values()}
    if len(totals) != 1:
        return ReceiveResult(False, "Metadata total chunk tidak konsisten.", fid.hex(),
                             failed_images=failed)
    total = totals.pop()
    missing = [i for i in range(total) if i not in got]
    base = dict(file_id=fid.hex(), total=total, found=sorted(got), missing=missing,
                failed_images=failed)
    if missing:
        return ReceiveResult(
            False,
            f"Rekonstruksi dibatalkan: {len(missing)} dari {total} chunk hilang/rusak "
            f"(indeks chunk: {[m + 1 for m in missing]}).", **base)

    container = b"".join(got[i][1] for i in range(total))
    try:
        name, data = chunker.parse_container(container)
    except Exception as exc:  # zlib / hash error
        return ReceiveResult(False, f"Gagal merakit file: {exc}", **base)

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / name
    out_path.write_bytes(data)
    return ReceiveResult(True, f"Berhasil: {name} ({len(data)} byte), SHA-256 cocok.",
                         output_path=str(out_path), **base)
