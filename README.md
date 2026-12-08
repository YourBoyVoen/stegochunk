# StegoChunk

StegoChunk transfers a file by splitting it into chunks, encrypting each chunk, and embedding the encrypted data into separate cover images. It provides a Streamlit web UI and a command-line interface (CLI).

For system-flow and diagram-design reference, see [`README_FLOW.md`](README_FLOW.md).

## Requirements

- Python 3
- `make` (optional, for the provided shortcuts)
- Cover images in PNG or BMP format

## Install and run the web UI

Run these commands from the project directory:

```bash
make install
make run
```

Open the local URL printed by Streamlit.

### Send a file

1. Open **Kirim file** (Send).
2. Select the file to transfer and one or more PNG/BMP cover images.
3. Enter a main password and confirm it. An optional, separate shuffle password can change how chunks are assigned to covers; the receiver does not need it.
4. Optionally enable compression or set a manual chunk size.
5. Select **Buat gambar stego** (Create stego images).
6. Download the stego images with **Unduh gambar stego (.zip)**. The sender report is a separate download and should be kept private.

The page displays per-image MSE, PSNR, and SSIM, along with average values. It also displays ciphertext entropy and a chi-square statistic. The chi-square p-value is shown only when the sample is large enough for the expected byte frequency to be at least five. These statistical values are diagnostics, not proof that encryption is secure.

### Receive a file

1. Open **Terima file** (Receive).
2. Upload all stego images from the same transfer.
3. Enter the same main password used by the sender.
4. Select **Rekonstruksi file** (Reconstruct file), then download the recovered original file.

The receiver rejects the entire upload if any image fails extraction or authentication, or if valid chunks from multiple transfers are present. Identical duplicate chunks are tolerated; conflicting duplicates are rejected. Missing chunks are reported, and no output file is written when reconstruction fails.

## CLI

The CLI remains available. Passwords are prompted interactively if `--password` is omitted.

Generate synthetic covers for a local test:

```bash
make covers
```

Send a file:

```bash
python3 main.py send \
  --file secret.pdf \
  --covers covers/ \
  --out stego_out/ \
  --compress \
  --report report.json
```

Receive it:

```bash
python3 main.py receive --stego stego_out/ --out recovered/
```

The receiver needs all stego images and the main password. Transfer the password separately from the images. Do not send `report.json` with the stego images.

## Make targets

| Command | Description |
| --- | --- |
| `make help` | Show available targets |
| `make install` | Install dependencies from `requirements.txt` |
| `make run` | Start the Streamlit app |
| `make test` | Run backend tests |
| `make covers` | Generate eight 400x400 synthetic PNG covers in `covers/` |

Override the Python executable when running a target, for example: `make PYTHON=python3 test`.

## Processing logic

### Sending

1. The source file is placed in a container containing its filename, compression flag, and SHA-256 digest. Compression is optional.
2. The container is split into chunks sized for the selected cover images.
3. A master key is derived from the password with scrypt. HKDF derives per-chunk encryption keys and the key used to select LSB positions.
4. Each chunk is encrypted with AES-256-GCM using a random 12-byte nonce. The GCM associated data includes the transfer ID, chunk index, and total chunk count.
5. A length-prefixed payload containing the transfer ID, chunk index, chunk count, nonce, ciphertext, and authentication tag is embedded into a different cover image for each chunk.
6. Stego images are written as PNG so the embedded pixel values are preserved.

### Receiving

1. The password derives the keyed LSB positions, which are used to extract each payload.
2. The receiver validates the payload metadata and AES-GCM authentication, then checks the decrypted chunk SHA-256 digest.
3. Chunks are grouped by transfer ID and reassembled by chunk index, not by filename or upload order.
4. The container is parsed, decompressed if needed, and the original file SHA-256 digest is checked before writing the output.

The embedded payload has no magic string. Its image-level prefix is a 32-bit payload length; the payload then contains the transfer ID, index, total, nonce, ciphertext, and tag.

## Testing

Run the backend suite with:

```bash
make test
```

Tests cover round trips, compression, manual chunk sizes, wrong passwords, missing or tampered images, randomized image order, duplicate handling, mixed transfers, authenticated-field mutations, and visual distortion metrics.

## Limitations and security notes

- Use lossless PNG or BMP images. JPEG recompression, resizing, cropping, or pixel edits can damage the embedded payload.
- MSE, PSNR, SSIM, entropy, and chi-square are measurements; they do not prove steganographic invisibility or cryptographic security.
- The current implementation uses a fixed application-level scrypt salt. Review this design limitation before relying on the application for high-assurance or sensitive transfers.
- Do not treat steganography as a replacement for encryption. Keep the password secret and deliver it through a separate channel.
