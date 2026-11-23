import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from stegochunk import crypto, lsb, pipeline  # noqa: E402
from tools.make_test_covers import make_cover  # noqa: E402

QUIET = lambda *_a, **_k: None  # noqa: E731


class StegoChunkTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.cov = self.root / "covers"
        self.cov.mkdir()
        self.covers = []
        for i in range(8):
            p = self.cov / f"c{i}.png"
            make_cover(100, i).save(p)
            self.covers.append(p)
        self.secret = self.root / "secret.bin"
        self.secret.write_bytes(os.urandom(9000))
        self.out = self.root / "stego"

    def tearDown(self):
        self.tmp.cleanup()

    def _send(self, **kw):
        return pipeline.send(self.secret, self.covers, self.out, "pw-utama", log=QUIET, **kw)

    def _copy_images(self, files, destination):
        destination.mkdir()
        copied = []
        for index, source in enumerate(files):
            target = destination / f"image_{index:04d}.png"
            shutil.copyfile(source, target)
            copied.append(target)
        return copied

    def _extract_blob(self, path, password="pw-utama"):
        pixels = np.asarray(Image.open(path).convert("RGB"), dtype=np.uint8)
        master = crypto.derive_master_key(password)
        return lsb.extract(pixels, crypto.position_key(master))

    def _make_conflicting_duplicate(self, source, destination):
        pixels = np.asarray(Image.open(source).convert("RGB"), dtype=np.uint8)
        blob = self._extract_blob(source)
        file_id = blob[:8]
        index = int.from_bytes(blob[8:10], "big")
        total = int.from_bytes(blob[10:12], "big")
        master = crypto.derive_master_key("pw-utama")
        original_chunk = crypto.decrypt_chunk(master, file_id, index, total, blob[12:])
        changed_chunk = bytes([original_chunk[0] ^ 1]) + original_chunk[1:]
        encrypted = crypto.encrypt_chunk(master, file_id, index, total, changed_chunk)
        conflicting_blob = file_id + index.to_bytes(2, "big") + total.to_bytes(2, "big") + encrypted
        conflicting_image = lsb.embed(
            pixels, conflicting_blob, crypto.position_key(master)
        )
        Image.fromarray(conflicting_image, "RGB").save(destination)

    def test_roundtrip(self):
        rep = self._send()
        self.assertGreater(rep["chunks"], 1)
        res = pipeline.receive(self.out, self.root / "res", "pw-utama", log=QUIET)
        self.assertTrue(res.ok, res.message)
        self.assertEqual(Path(res.output_path).read_bytes(), self.secret.read_bytes())

    def test_roundtrip_compress_and_separate_shuffle_key(self):
        self.secret.write_bytes(b"halo " * 3000)
        rep = self._send(compress=True, shuffle_password="kunci-acak")
        self.assertLessEqual(rep["chunks"], 2)
        res = pipeline.receive(self.out, self.root / "res", "pw-utama", log=QUIET)
        self.assertTrue(res.ok, res.message)
        self.assertEqual(Path(res.output_path).read_bytes(), self.secret.read_bytes())

    def test_manual_chunk_size(self):
        rep = self._send(chunk_size=1500)
        self.assertEqual(rep["chunks"], 7)  # ceil((9000+overhead)/1500)
        res = pipeline.receive(self.out, self.root / "res", "pw-utama", log=QUIET)
        self.assertTrue(res.ok, res.message)

    def test_wrong_password(self):
        self._send()
        res = pipeline.receive(self.out, self.root / "res", "salah", log=QUIET)
        self.assertFalse(res.ok)
        self.assertFalse((self.root / "res").exists())

    def test_missing_image_is_reported(self):
        self._send()
        sorted(self.out.glob("*.png"))[0].unlink()
        res = pipeline.receive(self.out, self.root / "res", "pw-utama", log=QUIET)
        self.assertFalse(res.ok)
        self.assertEqual(len(res.missing), 1)
        self.assertFalse((self.root / "res").exists())

    def test_receive_accepts_images_in_random_order(self):
        self._send()
        shuffled_dir = self.root / "shuffled"
        self._copy_images(reversed(sorted(self.out.glob("*.png"))), shuffled_dir)

        res = pipeline.receive(shuffled_dir, self.root / "res", "pw-utama", log=QUIET)

        self.assertTrue(res.ok, res.message)
        self.assertEqual(Path(res.output_path).read_bytes(), self.secret.read_bytes())

    def test_receive_accepts_identical_duplicate_image(self):
        self._send()
        files = sorted(self.out.glob("*.png"))
        duplicated_dir = self.root / "duplicated"
        copied = self._copy_images(files, duplicated_dir)
        shutil.copyfile(copied[0], duplicated_dir / "duplicate.png")

        res = pipeline.receive(duplicated_dir, self.root / "res", "pw-utama", log=QUIET)

        self.assertTrue(res.ok, res.message)
        self.assertEqual(Path(res.output_path).read_bytes(), self.secret.read_bytes())

    def test_receive_rejects_conflicting_duplicate_chunk(self):
        self._send()
        files = sorted(self.out.glob("*.png"))
        duplicated_dir = self.root / "duplicated"
        self._copy_images(files, duplicated_dir)
        self._make_conflicting_duplicate(files[0], duplicated_dir / "conflict.png")

        res = pipeline.receive(duplicated_dir, self.root / "res", "pw-utama", log=QUIET)

        self.assertFalse(res.ok)
        self.assertIn("duplikat", res.message.lower())
        self.assertFalse((self.root / "res").exists())

    def test_receive_rejects_chunks_from_multiple_transfers(self):
        self._send()
        other_file = self.root / "other.bin"
        other_file.write_bytes(b"file dari transfer lain")
        other_stego = self.root / "other_stego"
        pipeline.send(other_file, self.covers, other_stego, "pw-utama", log=QUIET)

        mixed_dir = self.root / "mixed"
        self._copy_images(sorted(self.out.glob("*.png")), mixed_dir)
        shutil.copyfile(
            sorted(other_stego.glob("*.png"))[0], mixed_dir / "other_transfer.png"
        )

        res = pipeline.receive(mixed_dir, self.root / "res", "pw-utama", log=QUIET)

        self.assertFalse(res.ok)
        self.assertIn("transfer", res.message.lower())
        self.assertFalse((self.root / "res").exists())

    def test_receive_rejects_invalid_extra_image_even_with_complete_transfer(self):
        self._send()
        other_file = self.root / "other.bin"
        other_file.write_bytes(b"transfer dengan password berbeda")
        other_stego = self.root / "other_stego"
        pipeline.send(other_file, self.covers, other_stego, "password-lain", log=QUIET)

        mixed_dir = self.root / "mixed"
        self._copy_images(sorted(self.out.glob("*.png")), mixed_dir)
        shutil.copyfile(
            sorted(other_stego.glob("*.png"))[0], mixed_dir / "invalid_extra.png"
        )

        res = pipeline.receive(mixed_dir, self.root / "res", "pw-utama", log=QUIET)

        self.assertFalse(res.ok)
        self.assertTrue(res.failed_images)
        self.assertFalse((self.root / "res").exists())

    def test_crypto_rejects_single_bit_flips_and_changed_metadata(self):
        master = crypto.derive_master_key("unit-test-password")
        file_id = b"12345678"
        index = 0
        total = 2
        encrypted = crypto.encrypt_chunk(master, file_id, index, total, b"secret chunk")

        for label, offset in (
            ("nonce", 0),
            ("ciphertext", crypto.NONCE_LEN),
            ("tag", len(encrypted) - 1),
        ):
            with self.subTest(field=label):
                tampered = bytearray(encrypted)
                tampered[offset] ^= 1
                with self.assertRaises(crypto.IntegrityError):
                    crypto.decrypt_chunk(master, file_id, index, total, bytes(tampered))

        changed_file_id = bytes([file_id[0] ^ 1]) + file_id[1:]
        for label, altered_file_id, altered_index, altered_total in (
            ("file_id", changed_file_id, index, total),
            ("index", file_id, index + 1, total),
            ("total", file_id, index, total + 1),
        ):
            with self.subTest(field=label):
                with self.assertRaises(crypto.IntegrityError):
                    crypto.decrypt_chunk(
                        master, altered_file_id, altered_index, altered_total, encrypted
                    )

    def test_tampered_image_is_detected(self):
        self._send()
        victim = sorted(self.out.glob("*.png"))[0]
        arr = np.array(Image.open(victim))
        arr[:40] ^= 0xFF
        Image.fromarray(arr).save(victim)
        res = pipeline.receive(self.out, self.root / "res", "pw-utama", log=QUIET)
        self.assertFalse(res.ok)
        self.assertEqual(len(res.failed_images), 1)
        self.assertFalse((self.root / "res").exists())

    def test_receive_rejects_modified_headers_and_images(self):
        self.secret.write_bytes(b"single chunk for image tampering")
        self._send()
        source = sorted(self.out.glob("*.png"))[0]
        master = crypto.derive_master_key("pw-utama")

        for operation in ("length_header", "embedded_bit", "crop", "resize", "lossy_reencode"):
            with self.subTest(operation=operation):
                case_dir = self.root / operation
                copied = self._copy_images([source], case_dir)[0]
                with Image.open(copied) as image:
                    pixels = np.asarray(image.convert("RGB"), dtype=np.uint8)
                if operation == "embedded_bit":
                    flat = pixels.reshape(-1).copy()
                    positions = lsb._positions(crypto.position_key(master), flat.size)
                    flat[positions[lsb.HEADER_BITS]] ^= 1
                    Image.fromarray(flat.reshape(pixels.shape), "RGB").save(copied)
                elif operation == "length_header":
                    flat = pixels.reshape(-1).copy()
                    positions = lsb._positions(crypto.position_key(master), flat.size)
                    flat[positions[0]] ^= 1
                    Image.fromarray(flat.reshape(pixels.shape), "RGB").save(copied)
                elif operation == "crop":
                    with Image.open(copied) as image:
                        image.crop((1, 1, image.width, image.height)).save(copied)
                elif operation == "resize":
                    with Image.open(copied) as image:
                        image.resize(
                            (image.width + 1, image.height + 1),
                            Image.Resampling.NEAREST,
                        ).save(copied)
                else:
                    lossy_path = copied.with_suffix(".jpg")
                    with Image.open(copied) as image:
                        image.convert("RGB").save(lossy_path, quality=20)
                    with Image.open(lossy_path) as image:
                        image.convert("RGB").save(copied, format="PNG")

                output_dir = self.root / f"{operation}_output"
                res = pipeline.receive(case_dir, output_dir, "pw-utama", log=QUIET)
                self.assertFalse(res.ok)
                self.assertFalse(output_dir.exists())


    def test_capacity_error(self):
        self.secret.write_bytes(os.urandom(200_000))
        with self.assertRaises(pipeline.CapacityError):
            self._send()

    def test_lsb_distortion_is_small(self):
        rep = self._send()
        for img in rep["images"]:
            self.assertGreater(img["psnr_db"], 40)
            self.assertLessEqual(img["mse"], 1)
            self.assertGreater(img["ssim"], 0.99)

    def test_ciphertext_statistics(self):
        byte_counts = np.full(256, 5, dtype=np.uint64)
        stats = pipeline._ciphertext_statistics(byte_counts, 1280)
        self.assertAlmostEqual(stats["entropy_bits_per_byte"], 8)
        self.assertAlmostEqual(stats["chi_square"], 0)
        self.assertAlmostEqual(stats["chi_square_p_value"], 1)

        small_sample = pipeline._ciphertext_statistics(
            np.full(256, 4, dtype=np.uint64), 1024
        )
        self.assertIsNone(small_sample["chi_square_p_value"])

        report = self._send()
        report_stats = report["ciphertext_statistics"]
        self.assertGreater(report_stats["sample_bytes"], 0)
        self.assertGreaterEqual(report_stats["entropy_bits_per_byte"], 0)
        self.assertLessEqual(report_stats["entropy_bits_per_byte"], 8)
        self.assertIsNotNone(report_stats["chi_square"])


if __name__ == "__main__":
    unittest.main()
