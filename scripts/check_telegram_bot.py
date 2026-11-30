"""
Langkah 4 Minggu 16 -- pemeriksaan otomatis offline Bot Telegram & Grafik Rasio (16.3-16.3d).
docs/PANDUAN_MINGGU16.md, Langkah 4.

Jalankan:
  python scripts/check_telegram_bot.py --offline
"""

import argparse
import asyncio
import re
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src import config
from src.agents.analyst import analyze_ratios
from src.charts import render_ratio_chart
from src.ingest.pipeline import Identity
from src import telegram_bot as tb


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def check_a_allowlist_fail_closed() -> None:
    # Kosong -> fail-closed (tolak semua, R19)
    empty = tb.parse_allowed_users("")
    _assert(empty == set(), "Allowlist kosong harus menghasilkan set kosong")
    _assert(tb.is_user_authorized(123456, empty) is False, "Allowlist kosong HARUS menolak semua user (fail-closed)")
    _assert(tb.is_user_authorized(None, {123456}) is False, "User None harus ditolak")

    parsed = tb.parse_allowed_users("111222, 333444; invalid 555666")
    _assert(parsed == {111222, 333444, 555666}, f"Parsing allowlist salah: {parsed}")
    _assert(tb.is_user_authorized(111222, parsed) is True, "User terdaftar harus diizinkan")
    _assert(tb.is_user_authorized(999999, parsed) is False, "User asing harus ditolak")


def check_b_pustaka_and_no_leakage() -> None:
    entries = tb.list_library_entries()
    _assert(len(entries) >= 1, "Pustaka ChromaDB tidak boleh kosong pada workspace terindeks")
    html_text = tb.format_library_html(entries)
    _assert(len(html_text) <= config.TELEGRAM_MAX_MESSAGE_CHARS, f"/pustaka melebihi 4096 char: {len(html_text)}")
    _assert("<b>Pustaka Laporan Keuangan Terindeks</b>" in html_text, "Header HTML /pustaka hilang")
    _assert("|---" not in html_text, "Output Telegram tidak boleh berisi tabel Markdown")

    # Audit bebas hardcode emiten di src/telegram_bot.py & src/charts.py (R10)
    leak_pat = re.compile(
        r"\b(bbca|bmri|bbri|tlkm|bank central asia|bank mandiri|bca\.co\.id|bankmandiri\.co\.id)\b",
        re.IGNORECASE,
    )
    for rel in ("src/telegram_bot.py", "src/charts.py"):
        leaks = leak_pat.findall((ROOT / rel).read_text(encoding="utf-8"))
        _assert(not leaks, f"Kebocoran nama emiten di {rel}: {leaks}")


def check_c_query_parser_and_identity_card() -> None:
    avail = ["demo", "test"]
    p1 = tb.parse_analysis_request("Analisis rasio CAR dan NPL DEMO 2025", avail)
    _assert(p1["ticker"] == "demo" and p1["year"] == 2025, f"Parser 1 tahun meleset: {p1}")

    p2 = tb.parse_analysis_request("/analisis test 2023-2025 bagaimana tren ROE?", avail)
    _assert(p2["ticker"] == "test" and p2["year"] == [2023, 2024, 2025], f"Parser rentang tahun meleset: {p2}")

    p3 = tb.parse_analysis_request("Bagaimana kinerja keuangan perbankan?", avail)
    _assert(p3["ticker"] is None and p3["year"] is None, f"Parser tanpa ticker harus None: {p3}")

    # Uji pencocokan alias nama perusahaan generik (inisial & kata pembeda)
    mock_lib = [
        {"ticker": "bxyy", "company": "PT Bank Xeno Yotta Tbk"},
        {"ticker": "bmst", "company": "PT Bank Mentari (Persero) Tbk"},
    ]
    p4 = tb.parse_analysis_request("analisis keuangan bxy 2025", ["bxyy", "bmst"], library_entries=mock_lib)
    _assert(p4["ticker"] == "bxyy" and p4["year"] == 2025, f"Parser alias inisial gagal: {p4}")
    p5 = tb.parse_analysis_request("bagaimana tren mentari 2024?", ["bxyy", "bmst"], library_entries=mock_lib)
    _assert(p5["ticker"] == "bmst" and p5["year"] == 2024, f"Parser alias kata nama gagal: {p5}")

    ident = Identity(
        ticker="demo",
        year=2025,
        sector="bank",
        company="PT Bank Contoh & Rekan <Tbk>",
        validated=True,
        sha256="abc123",
        source="deteksi",
        warnings=["uji catatan"],
        seconds=1.2,
    )
    card = tb.format_identity_card_html(ident, "demo_2025.pdf")
    _assert("&amp;" in card and "&lt;" in card, "Escape HTML kartu identitas gagal")
    _assert("DEMO" in card and "2025" in card, "Info ticker/tahun hilang di kartu identitas")

    # Uji usulan otomatis kode & tahun untuk PDF tanpa kode saham IDX (non-Tbk / LK mandiri)
    tk1, yr1 = tb.suggest_fallback_ticker_year(filename="Laporan Keuangan Bank Contoh 31 Desember 2025.pdf")
    _assert(tk1 == "contoh" and yr1 == 2025, f"Usulan fallback LK mandiri meleset: {(tk1, yr1)}")
    tk2, yr2 = tb.suggest_fallback_ticker_year(filename="final_annual-report-alpha-finance-tahun-buku-2025.pdf")
    _assert(tk2 == "alphafinan" and yr2 == 2025, f"Usulan fallback non-Tbk meleset: {(tk2, yr2)}")


def check_d_upload_size_and_throttled_editor() -> None:
    # R18: 55 MB ditolak jika Local Bot API tidak aktif, diterima jika aktif
    ok_std, msg_std = tb.check_upload_size(55 * 1024 * 1024, local_api_active=False)
    _assert(not ok_std and "docker-compose.telegram.yml" in msg_std, "Batas 20 MB R18 tidak menolak 55 MB")
    ok_small, _ = tb.check_upload_size(10 * 1024 * 1024, local_api_active=False)
    _assert(ok_small, "File 10 MB seharusnya lolos mode standar")
    ok_local, _ = tb.check_upload_size(55 * 1024 * 1024, local_api_active=True)
    _assert(ok_local, "File 55 MB seharusnya lolos saat Local Bot API aktif")
    _assert(tb._looks_like_telegram_api_json(b'{"ok":false,"error_code":401,"description":"Unauthorized"}'), "JSON Telegram API valid tidak dikenali")
    _assert(not tb._looks_like_telegram_api_json(b"<html>404 Not Found</html>"), "HTML non-Telegram tidak boleh dikenali sebagai Local Bot API")

    # Uji pemetaan path Docker WSL2 (colon ':' -> '\uf03a')
    with tempfile.TemporaryDirectory() as tmpdir:
        orig_cache = tb.LOCAL_API_CACHE_DIR
        try:
            tb.LOCAL_API_CACHE_DIR = Path(tmpdir)
            wsl_dir = Path(tmpdir) / "12345\uf03aTOKEN_DEMO" / "documents"
            wsl_dir.mkdir(parents=True)
            sample_pdf = wsl_dir / "file_0.pdf"
            sample_pdf.write_bytes(b"%PDF-1.4 demo")
            resolved = tb._resolve_local_downloaded_file("/var/lib/telegram-bot-api/12345:TOKEN_DEMO/documents/file_0.pdf")
            _assert(resolved == sample_pdf, f"Pemetaan path WSL2 gagal: {resolved}")
            # Uji juga bentuk URL yang ditempel oleh Bot.get_file() di python-telegram-bot pada Windows
            prefixed = "http://localhost:8081/file/bot12345:TOKEN_DEMO//var/lib/telegram-bot-api/12345:TOKEN_DEMO/documents/file_0.pdf"
            resolved2 = tb._resolve_local_downloaded_file(prefixed)
            _assert(resolved2 == sample_pdf, f"Pemetaan path WSL2 ber-prefix URL gagal: {resolved2}")
        finally:
            tb.LOCAL_API_CACHE_DIR = orig_cache

    # Throttle editor (16.3a)
    edits: list[str] = []

    async def _fake_edit(txt: str) -> None:
        edits.append(txt)

    async def _run_throttle() -> None:
        up = tb.ThrottledStatusUpdater(_fake_edit, header="Tes Progres", min_interval_s=5.0)
        e1 = await up.update("extraction", "mulai")
        e2 = await up.update("market", "ter-throttle")
        e3 = await up.update("reporting", "paksa akhir", force=True)
        _assert(e1 is True and e2 is False and e3 is True, f"Perilaku throttle salah: {(e1, e2, e3)}")

    asyncio.run(_run_throttle())
    _assert(len(edits) == 2, f"Harusnya 2 edit (1 awal + 1 force), dapat {len(edits)}")


def check_e_ratio_charts() -> None:
    ext = {
        2024: {
            "total_assets": {"status": "ok", "value_million_idr": 1_000_000_000.0, "source_pages": [14]},
            "total_assets_bank": {"status": "ok", "value_million_idr": 960_000_000.0, "source_pages": [410]},
            "tier1_capital_bank": {"status": "ok", "value_million_idr": 210_000_000.0, "source_pages": [510]},
            "total_capital_bank": {"status": "ok", "value_million_idr": 220_000_000.0, "source_pages": [510]},
            "rwa_bank": {"status": "ok", "value_million_idr": 850_000_000.0, "source_pages": [510]},
            "gross_loans_bank": {"status": "ok", "value_million_idr": 680_000_000.0, "source_pages": [410]},
            "deposits_bank": {"status": "ok", "value_million_idr": 820_000_000.0, "source_pages": [411]},
            "npl_amount_bank": {"status": "ok", "value_million_idr": 11_000_000.0, "source_pages": [508]},
            "earning_assets": {"status": "ok", "value_million_idr": 850_000_000.0, "source_pages": [14]},
            "net_interest_income_bank": {"status": "ok", "value_million_idr": 50_000_000.0, "source_pages": [412]},
            "profit_before_tax_bank": {"status": "ok", "value_million_idr": 44_000_000.0, "source_pages": [412]},
            "net_income_bank": {"status": "ok", "value_million_idr": 36_000_000.0, "source_pages": [412]},
        },
        2025: {
            "total_assets": {"status": "ok", "value_million_idr": 1_100_000_000.0, "source_pages": [16]},
            "total_assets_bank": {"status": "ok", "value_million_idr": 1_050_000_000.0, "source_pages": [420]},
            "tier1_capital_bank": {"status": "ok", "value_million_idr": 230_000_000.0, "source_pages": [520]},
            "total_capital_bank": {"status": "ok", "value_million_idr": 240_000_000.0, "source_pages": [520]},
            "rwa_bank": {"status": "ok", "value_million_idr": 900_000_000.0, "source_pages": [520]},
            "gross_loans_bank": {"status": "ok", "value_million_idr": 730_000_000.0, "source_pages": [420]},
            "deposits_bank": {"status": "ok", "value_million_idr": 880_000_000.0, "source_pages": [421]},
            "npl_amount_bank": {"status": "ok", "value_million_idr": 12_000_000.0, "source_pages": [518]},
            "earning_assets": {"status": "ok", "value_million_idr": 920_000_000.0, "source_pages": [16]},
            "net_interest_income_bank": {"status": "ok", "value_million_idr": 55_000_000.0, "source_pages": [422]},
            "profit_before_tax_bank": {"status": "ok", "value_million_idr": 50_000_000.0, "source_pages": [422]},
            "net_income_bank": {"status": "ok", "value_million_idr": 40_000_000.0, "source_pages": [422]},
        },
    }
    ratios_1y = analyze_ratios(ext, sector="bank", years=[2025], ticker="demo")
    ratios_2y = analyze_ratios(ext, sector="bank", years=[2024, 2025], ticker="demo", allow_ending_fallback=True)
    ext_nb = {
        2025: {
            "net_income": {"status": "ok", "value_million_idr": 12_000_000.0, "source_pages": [50]},
            "total_assets": {"status": "ok", "value_million_idr": 150_000_000.0, "source_pages": [49]},
            "total_equity": {"status": "ok", "value_million_idr": 80_000_000.0, "source_pages": [49]},
        }
    }
    ratios_nb = analyze_ratios(ext_nb, sector="non_financial", years=[2025], ticker="nonbk", allow_ending_fallback=True)

    with tempfile.TemporaryDirectory() as tmpdir:
        p1 = render_ratio_chart(ratios_1y, company="PT Bank Contoh Tbk", ticker="demo", out_path=Path(tmpdir) / "c1.png")
        p2 = render_ratio_chart(ratios_2y, company="PT Bank Contoh Tbk", ticker="demo", out_path=Path(tmpdir) / "c2.png")
        p3 = render_ratio_chart(ratios_nb, company="PT Non-Bank Tbk", ticker="nonbk", out_path=Path(tmpdir) / "c3.png")
        p4 = render_ratio_chart({}, company="Kosong", ticker="none", out_path=Path(tmpdir) / "c4.png")

        for p, lbl in ((p1, "1-tahun bank"), (p2, "2-tahun bank"), (p3, "non-bank")):
            _assert(p is not None and p.exists() and p.stat().st_size > 5_000, f"Grafik {lbl} tidak valid")
            _assert(p.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n", f"File grafik {lbl} bukan PNG valid")
        _assert(p4 is None, "Rasio kosong seharusnya mengembalikan None tanpa crash")


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser(description="Pemeriksaan otomatis offline Bot Telegram & Grafik (Minggu 16).")
    ap.add_argument("--offline", action="store_true", help="Jalankan pemeriksaan offline (bawaan).")
    ap.parse_args()

    t0 = time.perf_counter()
    print("== Pemeriksaan offline Bot Telegram & Grafik Rasio ==")
    check_a_allowlist_fail_closed()
    print("  OK    A. Allowlist user ID fail-closed (R19)")
    check_b_pustaka_and_no_leakage()
    print("  OK    B. Perintah /pustaka (ChromaDB nyata, <= 4096 char) & 0 kebocoran emiten (16.3c, R10)")
    check_c_query_parser_and_identity_card()
    print("  OK    C. Parser query natural & kartu konfirmasi PDF aman HTML (16.3b)")
    check_d_upload_size_and_throttled_editor()
    print("  OK    D. Pagar ukuran 20 MB (R18) & ThrottledStatusUpdater >= 1,2 s (16.3a)")
    check_e_ratio_charts()
    print("  OK    E. Grafik rasio matplotlib PNG headless (1-thn, multi-thn, non-bank R17, kosong) (16.3d)")

    print(f"\nSelesai dalam {time.perf_counter() - t0:.2f} s")
    print("HASIL: LULUS")


if __name__ == "__main__":
    main()
