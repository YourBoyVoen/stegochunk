# StegoChunk System Flow

This document describes the current StegoChunk implementation as a reference for creating use-case, activity, flowchart, and sequence diagrams. It complements the project setup and usage guide in [`README.md`](README.md).

## 1. System overview

StegoChunk has two user-facing entry points:

- **Streamlit UI** in `app.py`
- **Command-line interface** in `main.py`

Both entry points call the same backend operations in `stegochunk/pipeline.py`. The sender packages and splits a source file, encrypts each chunk, and embeds each encrypted payload into a separate cover image. The receiver extracts and authenticates the chunks, restores their original order, verifies the reconstructed file, and writes it to the output directory.

```mermaid
flowchart LR
    Sender[Sender] --> UI[Streamlit UI]
    Sender --> CLI[CLI]
    UI --> Pipeline[Shared pipeline]
    CLI --> Pipeline
    Pipeline --> Send[Send flow]
    Pipeline --> Receive[Receive flow]
    Send --> Stego[Stego PNG images]
    Stego --> Receiver[Receiver]
    Receiver --> UI
    Receiver --> CLI
    UI --> Recovered[Recovered file download]
    CLI --> RecoveredDir[Recovered output directory]
```

## 2. Actors and use cases

### Actors

- **Sender**: selects a source file, cover images, and a main password.
- **Receiver**: supplies the stego images and the same main password.
- **StegoChunk application**: packages, encrypts, embeds, extracts, validates, and reconstructs data.

### Use-case diagram

```mermaid
flowchart LR
    Sender((Sender))
    Receiver((Receiver))
    App[StegoChunk]

    Sender -->|Select file and covers| Send[Create stego images]
    Sender -->|Choose password and options| Send
    Sender -->|Download images and private report| Send
    Receiver -->|Upload stego images and password| Restore[Reconstruct original file]
    Receiver -->|Download recovered file| Restore

    Send --- App
    Restore --- App
```

## 3. Sender activity flow

The UI validates required inputs before calling `pipeline.send()`. The CLI accepts paths and prompts for the main password when `--password` is omitted.

```mermaid
flowchart TD
    Start([Start send]) --> Input[Select source file, cover images, and main password]
    Input --> Validate{Inputs valid?}
    Validate -->|No| InputError[Show validation error]
    InputError --> Input
    Validate -->|Yes| Container[Build file container with filename and SHA-256]
    Container --> Compress{Compression enabled?}
    Compress -->|Yes| ZipData[Compress file data]
    Compress -->|No| RawData[Keep file data unchanged]
    ZipData --> Split
    RawData --> Split[Choose chunk size and split container]
    Split --> Capacity{Enough eligible covers?}
    Capacity -->|No| CapacityError[Report capacity error]
    Capacity -->|Yes| Derive[Derive master, position, and shuffle keys]
    Derive --> Encrypt[Encrypt each chunk with AES-GCM]
    Encrypt --> Embed[Embed payload into a separate cover image]
    Embed --> Save[Save stego images as PNG]
    Save --> Metrics[Calculate visual and ciphertext statistics]
    Metrics --> Download[Offer ZIP of images and separate JSON report]
    Download --> End([End])
```

### Sender processing details

1. The source bytes are wrapped in a container:
   `compression flag | SHA-256(original file) | filename length | filename | file data`.
2. The container is split into chunks. The chunk size is automatic by default or can be supplied manually. A cover must have enough LSB capacity for a chunk plus payload overhead.
3. A transfer ID is generated. A main key is derived from the password using scrypt; HKDF derives chunk encryption keys and the LSB position key. An optional shuffle password affects which cover is paired with each chunk; it is not required by the receiver.
4. Every chunk is encrypted independently with AES-256-GCM and a random 12-byte nonce. The authenticated associated data contains the transfer ID, chunk index, and total chunk count.
5. The embedded payload contains:
   `32-bit payload length | transfer ID (8 bytes) | chunk index (2 bytes) | total chunks (2 bytes) | nonce | ciphertext | GCM tag`.
6. Each payload is embedded into a different cover using keyed LSB positions. The output is saved as PNG to preserve pixel values.
7. The sender report contains per-image metadata and visual metrics (MSE, PSNR, SSIM), plus aggregate ciphertext entropy and chi-square statistics. The report is separate from the image ZIP and should not be sent as part of the transfer.

## 4. Receiver activity flow

```mermaid
flowchart TD
    Start([Start receive]) --> Upload[Upload stego images and enter main password]
    Upload --> Extract[Derive position key and extract each payload]
    Extract --> Check{Payload and GCM authentication valid?}
    Check -->|No| Failed[Record failed image]
    Check -->|Yes| Group[Group authenticated chunk by transfer ID and index]
    Failed --> AnyFailed{Any failed image?}
    Group --> More{More images?}
    More -->|Yes| Extract
    More -->|No| AnyFailed
    AnyFailed -->|Yes| RejectAll[Reject entire upload]
    AnyFailed -->|No| Multiple{More than one transfer ID?}
    Multiple -->|Yes| RejectMixed[Reject mixed transfers]
    Multiple -->|No| Duplicate{Conflicting duplicate chunk?}
    Duplicate -->|Yes| RejectDuplicate[Reject conflicting duplicate]
    Duplicate -->|No| Complete{All chunk indexes present and totals consistent?}
    Complete -->|No| ReportMissing[Report missing chunk indexes]
    Complete -->|Yes| Assemble[Assemble chunks by index]
    Assemble --> Parse[Parse container and decompress if flagged]
    Parse --> Hash{Original file SHA-256 matches?}
    Hash -->|No| RejectHash[Reject reconstruction]
    Hash -->|Yes| Write[Write recovered file]
    Write --> Download[Offer recovered file for download]
    RejectAll --> End([End without output])
    RejectMixed --> End
    RejectDuplicate --> End
    ReportMissing --> End
    RejectHash --> End
    Download --> End
```

### Receiver validation rules

- Images are processed independently; filenames and upload order do not determine chunk order.
- A wrong password or unreadable/modified image causes authentication or extraction failure. The current policy rejects the whole upload if any image fails.
- Valid chunks from more than one transfer ID are rejected.
- An identical duplicate chunk is tolerated. A duplicate with the same transfer ID and index but different authenticated content is rejected.
- Missing indexes or inconsistent chunk totals prevent reconstruction.
- The final file is written only after the container is parsed and its SHA-256 digest matches.

## 5. Sequence diagram

```mermaid
sequenceDiagram
    actor User
    participant UI as Streamlit or CLI
    participant Pipeline as stegochunk.pipeline
    participant Crypto as stegochunk.crypto
    participant LSB as stegochunk.lsb
    participant Storage as Files / temporary workspace

    User->>UI: Choose file, covers, password, options
    UI->>Pipeline: send(file, covers, password, options)
    Pipeline->>Storage: Read source file and cover images
    Pipeline->>Crypto: Derive keys and encrypt each chunk
    Crypto-->>Pipeline: nonce | ciphertext | GCM tag
    Pipeline->>LSB: Embed payload in cover pixels
    LSB-->>Pipeline: Stego image pixels
    Pipeline->>Storage: Save PNG images and build report
    Pipeline-->>UI: Report and generated image paths
    UI-->>User: Download image ZIP and separate report

    User->>UI: Upload stego images and enter password
    UI->>Pipeline: receive(stego_dir, output_dir, password)
    Pipeline->>Crypto: Derive master and position keys
    loop Each uploaded image
        Pipeline->>Storage: Read image
        Pipeline->>LSB: Extract payload using keyed positions
        LSB-->>Pipeline: Payload bytes or extraction error
        Pipeline->>Crypto: Authenticate and decrypt chunk
        Crypto-->>Pipeline: Verified chunk or authentication error
    end
    Pipeline->>Pipeline: Reject invalid/mixed set or assemble by index
    Pipeline->>Storage: Write only verified reconstructed file
    Pipeline-->>UI: Receive result
    UI-->>User: Show result and offer recovered file download
```

## 6. Component responsibilities

| Component                 | Responsibility                                                                                        |
| ------------------------- | ----------------------------------------------------------------------------------------------------- |
| `app.py`                  | Streamlit forms, input validation, temporary upload handling, result metrics, and downloads           |
| `main.py`                 | CLI argument parsing, password prompts, and filesystem-based send/receive                             |
| `stegochunk/pipeline.py`  | Coordinates container, chunk, encryption, embedding, extraction, validation, and reconstruction       |
| `stegochunk/chunker.py`   | Builds/parses the file container and splits byte data                                                 |
| `stegochunk/crypto.py`    | scrypt key derivation, HKDF subkeys, AES-GCM encryption/authentication, and chunk digest checks       |
| `stegochunk/lsb.py`       | LSB capacity, keyed pixel positions, embedding/extraction, and visual metric calculations             |
| `tests/test_roundtrip.py` | Backend tests for round trips, integrity failures, ordering, duplicates, mixed transfers, and metrics |

## 7. Design notes and boundaries

- The payload has a length prefix, not a magic string.
- The sender's report is diagnostic metadata; it is not needed to receive the file.
- MSE, PSNR, SSIM, entropy, and chi-square are measurements, not security proofs.
- PNG is used for generated stego images. Recompression, resizing, cropping, or pixel edits can destroy embedded data.
- The application uses a fixed scrypt salt. This is a known design limitation and should be considered in any security review.
- This document describes implemented behavior, not a guarantee of security.
