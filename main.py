"""CLI StegoChunk.

Kirim :  python main.py send --file rahasia.pdf --covers covers/ --out stego_out/ [--compress]
Terima:  python main.py receive --stego stego_out/ --out hasil/
"""

import argparse
import getpass
import json
import sys
from pathlib import Path

from stegochunk import pipeline


def _password(value, prompt, confirm=False):
    if value:
        return value
    pw = getpass.getpass(prompt)
    if confirm and getpass.getpass("Ulangi password: ") != pw:
        sys.exit("Password tidak sama.")
    return pw


def cmd_send(a):
    covers = sorted(p for p in Path(a.covers).iterdir() if p.suffix.lower() in pipeline.IMG_EXT)
    pw = _password(a.password, "Password utama: ", confirm=True)
    sp = a.shuffle_password
    print(f"Mengirim {a.file} memakai {len(covers)} kandidat cover ...")
    try:
        rep = pipeline.send(a.file, covers, a.out, pw, shuffle_password=sp,
                            compress=a.compress, chunk_size=a.chunk_size)
    except pipeline.CapacityError as exc:
        sys.exit(f"ERROR: {exc}")
    print(f"Selesai: {rep['chunks']} stego-image di '{a.out}' (chunk {rep['chunk_size']} byte).")
    if a.report:
        Path(a.report).write_text(json.dumps(rep, indent=2), encoding="utf-8")
        print(f"Laporan sisi pengirim: {a.report}  (jangan ikut dikirim!)")


def cmd_receive(a):
    pw = _password(a.password, "Password utama: ")
    print(f"Membaca stego-image dari {a.stego} ...")
    res = pipeline.receive(a.stego, a.out, pw)
    print(("\n[BERHASIL] " if res.ok else "\n[GAGAL] ") + res.message)
    sys.exit(0 if res.ok else 1)


def main():
    ap = argparse.ArgumentParser(description="Secure File Transfer via Steganography")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("send", help="pecah, enkripsi, sisipkan ke banyak gambar")
    s.add_argument("--file", required=True)
    s.add_argument("--covers", required=True, help="folder gambar cover (PNG/BMP)")
    s.add_argument("--out", required=True)
    s.add_argument("--password")
    s.add_argument("--shuffle-password", help="kunci pengacak terpisah (opsional)")
    s.add_argument("--compress", action="store_true")
    s.add_argument("--chunk-size", type=int, help="ukuran chunk manual (byte)")
    s.add_argument("--report", help="simpan laporan JSON (PSNR, kapasitas, dll)")
    s.set_defaults(func=cmd_send)

    r = sub.add_parser("receive", help="ekstrak, verifikasi, rekonstruksi file")
    r.add_argument("--stego", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--password")
    r.set_defaults(func=cmd_receive)

    a = ap.parse_args()
    a.func(a)


if __name__ == "__main__":
    main()
