"""Streamlit interface for StegoChunk."""

import io
import json
import statistics
import tempfile
import zipfile
from pathlib import Path

import streamlit as st

from stegochunk import pipeline


st.set_page_config(page_title="StegoChunk", page_icon="🔐")
st.title("StegoChunk")
st.caption("Kirim dan terima file melalui gambar dengan enkripsi.")

send_tab, receive_tab = st.tabs(["Kirim file", "Terima file"])

with send_tab:
    st.subheader("Kirim file")
    with st.form("send_form"):
        source_file = st.file_uploader("File yang akan dikirim")
        cover_files = st.file_uploader(
            "Gambar cover (PNG atau BMP)",
            type=["png", "bmp"],
            accept_multiple_files=True,
        )
        send_password = st.text_input("Password utama", type="password", key="send_password")
        confirm_password = st.text_input(
            "Ulangi password utama", type="password", key="confirm_password"
        )
        shuffle_password = st.text_input(
            "Password pengacak terpisah (opsional)", type="password"
        )
        compress = st.checkbox("Kompres file sebelum dikirim")
        chunk_size = st.number_input(
            "Ukuran chunk manual dalam byte (0 = otomatis)",
            min_value=0,
            value=0,
            step=1,
        )
        send_submitted = st.form_submit_button("Buat gambar stego")

    if send_submitted:
        st.session_state.pop("send_archive", None)
        st.session_state.pop("send_report", None)
        if source_file is None:
            st.error("Pilih file yang akan dikirim.")
        elif not cover_files:
            st.error("Pilih setidaknya satu gambar cover.")
        elif not send_password:
            st.error("Password utama wajib diisi.")
        elif send_password != confirm_password:
            st.error("Konfirmasi password tidak cocok.")
        else:
            try:
                with tempfile.TemporaryDirectory() as temp_dir:
                    root = Path(temp_dir)
                    source_path = root / Path(source_file.name).name
                    source_path.write_bytes(source_file.getvalue())

                    covers_dir = root / "covers"
                    covers_dir.mkdir()
                    cover_paths = []
                    for index, uploaded in enumerate(cover_files):
                        uploaded_name = Path(uploaded.name).name
                        if Path(uploaded_name).suffix.lower() not in pipeline.IMG_EXT:
                            raise ValueError(f"Format cover tidak didukung: {uploaded.name}")
                        cover_path = covers_dir / f"{index:04d}_{uploaded_name}"
                        cover_path.write_bytes(uploaded.getvalue())
                        cover_paths.append(cover_path)

                    output_dir = root / "stego"
                    report = pipeline.send(
                        source_path,
                        cover_paths,
                        output_dir,
                        send_password,
                        shuffle_password=shuffle_password or None,
                        compress=compress,
                        chunk_size=chunk_size or None,
                    )

                    archive_buffer = io.BytesIO()
                    with zipfile.ZipFile(archive_buffer, "w", zipfile.ZIP_DEFLATED) as archive:
                        for image_path in sorted(output_dir.glob("*.png")):
                            archive.write(image_path, image_path.name)
                    st.session_state["send_archive"] = archive_buffer.getvalue()
                    st.session_state["send_report"] = report
            except (OSError, ValueError) as exc:
                st.error(f"Gagal membuat gambar stego: {exc}")

    report = st.session_state.get("send_report")
    if report:
        st.success(
            f"Berhasil membuat {report['chunks']} gambar stego "
            f"(ukuran chunk {report['chunk_size']} byte)."
        )
        st.subheader("Pengujian Steganografi (Kualitas Visual)")
        st.caption(
            "Metrik dihitung per pasangan gambar cover dan stego. "
            "Nilai SSIM semakin mendekati 1 berarti struktur visual semakin mirip."
        )
        metric_columns = st.columns(3)
        metric_columns[0].metric(
            "Rata-rata MSE",
            f"{statistics.mean(image['mse'] for image in report['images']):.6f}",
            help="Rata-rata kuadrat perbedaan nilai piksel; makin rendah makin baik.",
        )
        metric_columns[1].metric(
            "Rata-rata PSNR",
            f"{statistics.mean(image['psnr_db'] for image in report['images']):.2f} dB",
            help="Rata-rata rasio sinyal terhadap noise; makin tinggi umumnya makin baik.",
        )
        available_ssim = [image["ssim"] for image in report["images"] if image["ssim"] is not None]
        metric_columns[2].metric(
            "Rata-rata SSIM",
            f"{statistics.mean(available_ssim):.6f}" if available_ssim else "N/A",
            help="Rata-rata kemiripan struktur; nilai mendekati 1 berarti makin mirip.",
        )
        st.dataframe(
            [
                {
                    "Cover": image["cover"],
                    "Gambar stego": image["stego"],
                    "MSE": image["mse"],
                    "PSNR (dB)": image["psnr_db"],
                    "SSIM": image["ssim"],
                }
                for image in report["images"]
            ],
            hide_index=True,
        )
        st.subheader("Pengujian Kriptografi (Analisis Statistik)")
        cipher_stats = report["ciphertext_statistics"]
        crypto_columns = st.columns(2)
        entropy = cipher_stats["entropy_bits_per_byte"]
        crypto_columns[0].metric(
            "Entropi ciphertext",
            f"{entropy:.6f} bit/byte" if entropy is not None else "N/A",
            help="Nilai mendekati 8 menunjukkan byte sampel tersebar merata.",
        )
        chi_square = cipher_stats["chi_square"]
        crypto_columns[1].metric(
            "Chi-square",
            f"{chi_square:.2f}" if chi_square is not None else "N/A",
            help="Statistik kesesuaian frekuensi byte terhadap distribusi seragam.",
        )
        p_value = cipher_stats["chi_square_p_value"]
        if p_value is None:
            st.caption(
                f"Sampel ciphertext: {cipher_stats['sample_bytes']} byte. "
                "P-value chi-square tidak ditampilkan karena frekuensi harapan per nilai "
                "byte kurang dari 5."
            )
        else:
            st.caption(
                f"Sampel ciphertext: {cipher_stats['sample_bytes']} byte · "
                f"p-value chi-square: {p_value:.4g}. Statistik ini bersifat diagnostik, "
                "bukan bukti keamanan enkripsi."
            )
        st.download_button(
            "Unduh gambar stego (.zip)",
            data=st.session_state["send_archive"],
            file_name="stegochunk_stego.zip",
            mime="application/zip",
            key="download_send_archive",
        )
        st.download_button(
            "Unduh laporan pengirim (.json)",
            data=json.dumps(report, indent=2),
            file_name="report.json",
            mime="application/json",
            key="download_send_report",
        )
        st.caption("Simpan laporan hanya untuk referensi pengirim; kirimkan gambar stego saja.")

with receive_tab:
    st.subheader("Terima file")
    with st.form("receive_form"):
        stego_files = st.file_uploader(
            "Gambar stego (PNG atau BMP)",
            type=["png", "bmp"],
            accept_multiple_files=True,
            key="stego_files",
        )
        receive_password = st.text_input(
            "Password utama", type="password", key="receive_password"
        )
        receive_submitted = st.form_submit_button("Rekonstruksi file")

    if receive_submitted:
        st.session_state.pop("received_file", None)
        if not stego_files:
            st.error("Pilih gambar stego yang akan diproses.")
        elif not receive_password:
            st.error("Password utama wajib diisi.")
        else:
            try:
                with tempfile.TemporaryDirectory() as temp_dir:
                    root = Path(temp_dir)
                    stego_dir = root / "stego"
                    stego_dir.mkdir()
                    for index, uploaded in enumerate(stego_files):
                        uploaded_name = Path(uploaded.name).name
                        if Path(uploaded_name).suffix.lower() not in pipeline.IMG_EXT:
                            raise ValueError(f"Format stego tidak didukung: {uploaded.name}")
                        stego_path = stego_dir / f"{index:04d}_{uploaded_name}"
                        stego_path.write_bytes(uploaded.getvalue())

                    result = pipeline.receive(stego_dir, root / "output", receive_password)
                    if not result.ok:
                        st.error(result.message)
                        if result.failed_images:
                            with st.expander("Detail gambar yang gagal"):
                                for name, reason in result.failed_images:
                                    st.write(f"{name}: {reason}")
                    elif result.output_path is None:
                        st.error("File hasil rekonstruksi tidak tersedia.")
                    else:
                        output_path = Path(result.output_path)
                        st.session_state["received_file"] = (
                            output_path.name,
                            output_path.read_bytes(),
                            result.message,
                        )
            except (OSError, ValueError) as exc:
                st.error(f"Gagal merekonstruksi file: {exc}")

    received_file = st.session_state.get("received_file")
    if received_file:
        output_name, output_data, message = received_file
        st.success(message)
        st.download_button(
            "Unduh file hasil rekonstruksi",
            data=output_data,
            file_name=output_name,
            key="download_received_file",
        )
