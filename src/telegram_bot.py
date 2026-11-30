"""
Langkah 4 Minggu 16 (tugas 16.3, 16.3a-16.3d) -- Antarmuka Bot Telegram berbasis
`python-telegram-bot` (mode polling) dengan:
  - Allowlist User ID *fail-closed* dari `.env` (`TELEGRAM_ALLOWED_USERS`, risiko R19);
  - Progres langkah agent & unggah mengedit **1 pesan yang sama** dengan throttle >= 1,2 s (16.3a);
  - Alur unggah PDF: terima dokumen -> `identify()` -> tampilkan kartu tebakan & tombol konfirmasi ->
    `add_document()` dengan cache SHA-256 + deteksi otomatis Local Bot API Server Docker untuk
    file > 20 MB (16.3b, risiko R18);
  - Perintah `/pustaka` menampilkan isi pustaka terindeks (emiten x tahun x sektor x validasi, 16.3c);
  - Keluaran 3 lapis (16.3d): ringkasan HTML (<= 4.096 char) + grafik rasio PNG (`src/charts.py`) +
    file lampiran Markdown lengkap (`.md`).

ATURAN DISIPLIN LINTAS EMITEN (R10):
  File ini 100% agnostik emiten -- seluruh daftar kode saham dibaca dinamis dari pustaka ChromaDB.

Jalankan:
  python -m src.telegram_bot
"""

import asyncio
import html
import json
import logging
import re
import shutil
import sys
import tempfile
import time
import urllib.request
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any

from src import config
from src.agents.graph import run_analysis
from src.agents.reporting import resolve_report_identity
from src.charts import render_ratio_chart
from src.ingest.pipeline import Identity, add_document, identify

logger = logging.getLogger("ojk_telegram_bot")

UPLOAD_DIR = config.DATA / "uploads"
LOCAL_API_CACHE_DIR = config.DATA / "telegram_api_cache"
LOCAL_API_CONTAINER_PREFIX = "/var/lib/telegram-bot-api/"

_YEAR_RANGE_RE = re.compile(r"\b(20\d{2})\s*[-–]\s*(20\d{2})\b")
_YEAR_SINGLE_RE = re.compile(r"\b(20\d{2})\b")

_STAGE_LABELS: dict[str, str] = {
    "extraction": "1/4 Mengekstrak angka laporan keuangan",
    "market": "2/4 Mencari berita & regulasi OJK/BI (paralel)",
    "analyst": "3/4 Menghitung rasio prudensial via Python",
    "reporting": "4/4 Menyusun laporan analisis & grafik",
    "identifikasi": "1/4 Mengidentifikasi emiten, tahun, & sektor PDF",
    "parse": "2/4 Menyaring halaman & parsing tabel (Docling GPU)",
    "potong": "3/4 Memperbaiki tabel & membuat chunk",
    "indeks": "4/4 Membuat embedding BGE-M3 & menyimpan ke pustaka",
    "selesai": "Selesai diproses",
}


# ----------------------------------------------------------------- Helper murni (dapat diuji offline)


def parse_allowed_users(raw: str | None) -> set[int]:
    """Parse `TELEGRAM_ALLOWED_USERS` (daftar integer user ID dipisah koma/spasi). Kosong = tolak semua."""
    if not raw:
        return set()
    allowed: set[int] = set()
    for tok in re.split(r"[,\s;]+", raw.strip()):
        if not tok:
            continue
        if tok.lstrip("-").isdigit():
            allowed.add(int(tok))
    return allowed


def is_user_authorized(user_id: int | None, allowed_users: set[int]) -> bool:
    """Pagar allowlist *fail-closed* (R19): jika daftar kosong atau ID tidak cocok -> tolak."""
    if user_id is None or not allowed_users:
        return False
    return int(user_id) in allowed_users


def detect_local_bot_api(url: str | None = None, timeout: float = 1.2) -> bool:
    """Cek apakah Local Bot API Server (Docker, R18) sedang hidup di URL lokal."""
    target = (url if url is not None else config.TELEGRAM_LOCAL_API_URL) or ""
    target = target.strip().rstrip("/")
    if not target:
        return False
    try:
        req = urllib.request.Request(target, method="GET")
        with urllib.request.urlopen(req, timeout=timeout):
            return True
    except urllib.error.HTTPError:
        # Respons 404/401 dari server HTTP berarti server lokal hidup dan merespons
        return True
    except Exception:
        return False


def check_upload_size(file_size_bytes: int | None, local_api_active: bool) -> tuple[bool, str]:
    """Periksa batas ukuran PDF 20 MB (risiko R18) bila Local Bot API Server belum aktif."""
    if file_size_bytes is None or file_size_bytes <= 0 or local_api_active:
        return True, ""
    limit_bytes = config.TELEGRAM_DOWNLOAD_LIMIT_MB * 1024 * 1024
    if file_size_bytes > limit_bytes:
        mb = file_size_bytes / (1024 * 1024)
        return (
            False,
            f"Ukuran file <b>{mb:.1f} MB</b> melebihi batas unduh bot Telegram standar "
            f"(<b>{config.TELEGRAM_DOWNLOAD_LIMIT_MB} MB</b>, R18).\n\n"
            f"<b>Solusi:</b>\n"
            f"1. Nyalakan Local Bot API Server lewat Docker: "
            f"<code>docker compose -f docker-compose.telegram.yml up -d</code> lalu restart bot; atau\n"
            f"2. Indeks file besar langsung di terminal: "
            f"<code>python -m src.ingest.pipeline &lt;file.pdf&gt;</code>.",
        )
    return True, ""


def list_library_entries() -> list[dict[str, Any]]:
    """Baca daftar laporan terindeks dari ChromaDB + metadata.json untuk `/pustaka` (16.3c)."""
    from src.retrieval import index

    indexed_map = index.indexed()
    grouped: dict[str, dict[str, Any]] = {}
    for (ticker, year), n_chunks in indexed_map.items():
        code = str(ticker).lower()
        yr = int(year)
        entry = grouped.setdefault(
            code,
            {
                "ticker": code,
                "company": code.upper(),
                "sector": "general",
                "validated": False,
                "years": [],
                "chunks_by_year": {},
                "total_chunks": 0,
            },
        )
        entry["years"].append(yr)
        entry["chunks_by_year"][yr] = int(n_chunks)
        entry["total_chunks"] += int(n_chunks)

        meta_path = config.report_metadata(yr, code)
        if meta_path.exists():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                if meta.get("company"):
                    entry["company"] = str(meta["company"])
                if meta.get("sector"):
                    entry["sector"] = str(meta["sector"])
                entry["validated"] = bool(meta.get("validated", entry["validated"]))
            except (OSError, ValueError):
                pass

    results = []
    for code in sorted(grouped):
        item = grouped[code]
        item["years"] = sorted(item["years"])
        results.append(item)
    return results


def format_library_html(entries: Sequence[dict[str, Any]]) -> str:
    """Format daftar isi pustaka ke pesan HTML Telegram yang ringkas & aman (<= 4.096 char, 16.3c)."""
    esc = lambda s: html.escape(str(s), quote=True)
    if not entries:
        return (
            "<b>Pustaka Laporan Keuangan Kosong</b>\n\n"
            "Belum ada laporan tahunan yang terindeks. Kirim file <b>PDF laporan tahunan</b> "
            "langsung ke chat ini untuk menambahkannya ke pustaka."
        )

    lines = ["<b>Pustaka Laporan Keuangan Terindeks</b>\n"]
    total_docs = 0
    total_chunks = 0
    for it in entries:
        years = it["years"]
        total_docs += len(years)
        total_chunks += int(it["total_chunks"])
        val_badge = "Tervalidasi OJK" if it.get("validated") else "Profil Umum (Belum Divalidasi)"
        yr_list = ", ".join(str(y) for y in years)
        lines.append(
            f"• <b>{esc(it['ticker'].upper())}</b> — {esc(it['company'])}\n"
            f"  Tahun: <code>{esc(yr_list)}</code> | Sektor: <i>{esc(it['sector'])}</i> ({esc(val_badge)})\n"
            f"  Indeks: {int(it['total_chunks']):,} chunk"
        )

    lines.append(
        f"\n<i>Total: {len(entries)} emiten · {total_docs} laporan · {total_chunks:,} chunk siap dianalisis.</i>\n"
        f"Contoh analisis: <code>/analisis {esc(entries[0]['ticker'])} {entries[0]['years'][-1]}</code> "
        f"atau ketik langsung pertanyaan Anda."
    )
    text = "\n".join(lines)
    if len(text) > config.TELEGRAM_MAX_MESSAGE_CHARS - 50:
        text = text[: config.TELEGRAM_MAX_MESSAGE_CHARS - 80] + "\n..."
    return text


def parse_analysis_request(
    text: str,
    available_tickers: Sequence[str],
) -> dict[str, Any]:
    """Ekstrak `(ticker, years, query)` dari perintah `/analisis ...` atau pesan teks natural."""
    raw = (text or "").strip()
    cleaned = re.sub(r"^/analisis(?:@\w+)?\s*", "", raw, flags=re.IGNORECASE).strip()

    avail_set = {t.strip().lower() for t in available_tickers if t and t.strip()}
    tokens = re.findall(r"[A-Za-z0-9]+", cleaned)
    found_ticker: str | None = None
    for tok in tokens:
        low = tok.lower()
        if low in avail_set:
            found_ticker = low
            break

    years: list[int] = []
    for m in _YEAR_RANGE_RE.finditer(cleaned):
        y1, y2 = int(m.group(1)), int(m.group(2))
        lo, hi = (y1, y2) if y1 <= y2 else (y2, y1)
        if hi - lo <= 10:
            years.extend(range(lo, hi + 1))
    for m in _YEAR_SINGLE_RE.finditer(cleaned):
        years.append(int(m.group(1)))
    unique_years = sorted(set(years))

    year_arg: int | list[int] | None
    if not unique_years:
        year_arg = None
    elif len(unique_years) == 1:
        year_arg = unique_years[0]
    else:
        year_arg = unique_years

    return {
        "ticker": found_ticker,
        "year": year_arg,
        "query": cleaned or raw,
    }


def format_identity_card_html(identity: Identity, filename: str) -> str:
    """Kartu konfirmasi HTML setelah `identify()` untuk tombol unggah PDF (16.3b)."""
    esc = lambda s: html.escape(str(s), quote=True)
    src_txt = "Sudah ada di pustaka (cache — selesai dalam hitungan detik)" if identity.source == "pustaka" else "Dokumen baru (hasil deteksi otomatis)"
    val_txt = "Tervalidasi (OJK/SEOJK)" if identity.validated else "Profil Umum — Belum Divalidasi"
    lines = [
        "<b>Konfirmasi Dokumen Laporan Tahunan</b>\n",
        f"• <b>File:</b> <code>{esc(filename)}</code>",
        f"• <b>Emiten:</b> {esc(identity.company or identity.ticker.upper())}",
        f"• <b>Kode Saham:</b> <code>{esc(identity.ticker.upper())}</code>",
        f"• <b>Tahun Buku:</b> <code>{identity.year}</code>",
        f"• <b>Sektor:</b> {esc(identity.sector or 'general')} (<i>{esc(val_txt)}</i>)",
        f"• <b>Status:</b> {esc(src_txt)}",
    ]
    if identity.warnings:
        warn_joined = "; ".join(str(w) for w in identity.warnings[:3])
        lines.append(f"\n⚠️ <i>Catatan: {esc(warn_joined)}</i>")
    lines.append(
        "\nTekan <b>Konfirmasi &amp; Indeks</b> di bawah untuk melanjutkan, atau kirim "
        "<code>/koreksi KODE TAHUN</code> jika kode saham/tahun perlu diubah."
    )
    return "\n".join(lines)


class ThrottledStatusUpdater:
    """Mengedit 1 pesan progres yang sama dengan throttle >= 1,2 s agar aman dari rate-limit Telegram (16.3a)."""

    def __init__(
        self,
        edit_coro: Callable[[str], Awaitable[Any]],
        *,
        header: str,
        min_interval_s: float = 1.2,
    ):
        self.edit_coro = edit_coro
        self.header = header
        self.min_interval_s = min_interval_s
        self._last_edit_ts = 0.0
        self._last_text = ""
        self._stages: dict[str, str] = {}

    def render(self, stage: str, detail: str) -> str:
        label = _STAGE_LABELS.get(stage, stage)
        self._stages[stage] = f"• <b>{html.escape(label)}:</b> {html.escape(detail)}"
        body = "\n".join(self._stages.values())
        return f"<b>{html.escape(self.header)}</b>\n\n{body}"

    async def update(self, stage: str, detail: str, *, force: bool = False) -> bool:
        text = self.render(stage, detail)
        if text == self._last_text:
            return False
        now = time.monotonic()
        if not force and (now - self._last_edit_ts) < self.min_interval_s:
            return False
        self._last_edit_ts = now
        self._last_text = text
        try:
            await self.edit_coro(text)
            return True
        except Exception as exc:
            # Abaikan error jinak "Message is not modified" / rate-limit minor
            if "not modified" not in str(exc).lower():
                logger.warning("Gagal mengedit pesan progres: %s", exc)
            return False


# ----------------------------------------------------------------- Handler Bot Telegram (python-telegram-bot v22)


def _resolve_local_downloaded_file(remote_file_path: str | None) -> Path | None:
    """Petakan path container Docker `/var/lib/telegram-bot-api/...` ke volume host lokal (R18)."""
    if not remote_file_path:
        return None
    norm = str(remote_file_path).replace("\\", "/")
    if norm.startswith(LOCAL_API_CONTAINER_PREFIX):
        rel = norm[len(LOCAL_API_CONTAINER_PREFIX):].lstrip("/")
        cand = LOCAL_API_CACHE_DIR / rel
        if cand.exists():
            return cand
    direct = Path(remote_file_path)
    return direct if direct.exists() else None


def build_telegram_application(
    *,
    token: str | None = None,
    allowed_users: set[int] | None = None,
    use_local_api: bool | None = None,
):
    """Bangun objek `Application` python-telegram-bot siap polling (mendukung allowlist R19 & Local API R18)."""
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
    from telegram.constants import ParseMode
    from telegram.ext import (
        Application,
        CallbackQueryHandler,
        CommandHandler,
        ContextTypes,
        MessageHandler,
        filters,
    )

    bot_token = token or config.get_secret("TELEGRAM_BOT_TOKEN")
    allowed = (
        allowed_users
        if allowed_users is not None
        else parse_allowed_users(config.get_secret("TELEGRAM_ALLOWED_USERS", required=False))
    )
    local_api_url = (config.TELEGRAM_LOCAL_API_URL or "").strip().rstrip("/")
    local_active = detect_local_bot_api(local_api_url) if use_local_api is None else bool(use_local_api)

    builder = Application.builder().token(bot_token)
    if local_active and local_api_url:
        builder = (
            builder.base_url(f"{local_api_url}/bot")
            .base_file_url(f"{local_api_url}/file/bot")
            .local_mode(True)
        )
    app = builder.build()
    app.bot_data["allowed_users"] = allowed
    app.bot_data["local_api_active"] = local_active
    app.bot_data["pending_uploads"] = {}  # {user_id: {"pdf_path", "filename", "ticker", "year", "identity"}}

    async def _guard(update: Update) -> bool:
        user = update.effective_user
        uid = user.id if user else None
        if is_user_authorized(uid, allowed):
            return True
        msg = (
            "⛔ <b>Akses ditolak.</b>\n"
            f"User ID Anda (<code>{uid}</code>) belum terdaftar pada allowlist bot ini (R19)."
        )
        if update.effective_message:
            await update.effective_message.reply_text(msg, parse_mode=ParseMode.HTML)
        elif update.callback_query:
            await update.callback_query.answer("Akses ditolak (allowlist).", show_alert=True)
        return False

    async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not await _guard(update):
            return
        mode_txt = "Local Bot API Server (bebas batas 20 MB)" if local_active else f"Server Telegram standar (maks. {config.TELEGRAM_DOWNLOAD_LIMIT_MB} MB)"
        text = (
            "<b>OJKFinanceAgent — Analisis Laporan Keuangan Multi-Agent + Hybrid RAG</b>\n\n"
            "<b>Perintah tersedia:</b>\n"
            "• <code>/pustaka</code> — lihat daftar laporan tahunan yang sudah terindeks\n"
            "• <code>/analisis KODE [TAHUN] [pertanyaan]</code> — jalankan analisis multi-agent\n"
            "• <b>Kirim file PDF</b> — unggah laporan tahunan baru ke pustaka\n"
            "• <b>Ketik pertanyaan langsung</b> — mis. <i>\"Analisis rasio OJK KODE 2025\"</i>\n\n"
            f"<i>Mode API: {html.escape(mode_txt)}</i>"
        )
        await update.effective_message.reply_text(text, parse_mode=ParseMode.HTML)

    async def cmd_pustaka(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not await _guard(update):
            return
        entries = await asyncio.to_thread(list_library_entries)
        await update.effective_message.reply_text(format_library_html(entries), parse_mode=ParseMode.HTML)

    async def _execute_analysis_flow(
        update: Update,
        *,
        ticker: str,
        year: int | list[int] | None,
        query: str,
    ) -> None:
        chat = update.effective_chat
        assert chat is not None
        year_lbl = (
            f"{min(year)}–{max(year)}"
            if isinstance(year, list) and len(year) > 1
            else (str(year[0]) if isinstance(year, list) else (str(year) if year else "semua tahun"))
        )
        status_msg = await chat.send_message(
            f"⏳ <b>Memulai analisis {html.escape(ticker.upper())} ({html.escape(year_lbl)})...</b>",
            parse_mode=ParseMode.HTML,
        )
        updater = ThrottledStatusUpdater(
            lambda txt: status_msg.edit_text(txt, parse_mode=ParseMode.HTML),
            header=f"⏳ Analisis Multi-Agent — {ticker.upper()} ({year_lbl})",
            min_interval_s=1.2,
        )
        loop = asyncio.get_running_loop()

        def _on_stage(node: str, event: str, detail: str) -> None:
            icon = "⏳" if event == "start" else ("✅" if event == "done" else "⚠️")
            loop.call_soon_threadsafe(
                asyncio.create_task,
                updater.update(node, f"{icon} {detail}", force=(node == "reporting" and event == "done")),
            )

        try:
            res = await asyncio.to_thread(
                run_analysis,
                query,
                ticker,
                year,
                on_stage=_on_stage,
            )
        except Exception as exc:
            await status_msg.edit_text(
                f"❌ <b>Analisis gagal:</b> <code>{html.escape(str(exc))}</code>",
                parse_mode=ParseMode.HTML,
            )
            return

        ts = res["timing_summary"]
        await updater.update(
            "selesai",
            f"✅ Selesai dalam {ts['wall_seconds']:.1f} s ({ts['total_tokens']:,} token).",
            force=True,
        )

        # 1. Kirim ringkasan HTML (<= 4.096 char, 16.3d)
        tg_html = res.get("telegram_summary") or "<i>Ringkasan tidak tersedia.</i>"
        await chat.send_message(tg_html, parse_mode=ParseMode.HTML, disable_web_page_preview=True)

        # 2. Kirim grafik rasio PNG (matplotlib Agg, 16.3d)
        ident_info = resolve_report_identity(ticker, [year] if isinstance(year, int) else year)
        with tempfile.TemporaryDirectory() as tmpdir:
            chart_path = Path(tmpdir) / f"rasio_{ticker}_{year_lbl}.png"
            rendered = await asyncio.to_thread(
                render_ratio_chart,
                res.get("ratios"),
                company=ident_info["company"],
                ticker=ticker,
                out_path=chart_path,
            )
            if rendered and rendered.exists():
                with rendered.open("rb") as img_f:
                    await chat.send_photo(
                        photo=img_f,
                        caption=f"Grafik Rasio Keuangan {ticker.upper()} ({year_lbl})",
                    )

            # 3. Kirim laporan lengkap sebagai file Markdown (.md, 16.3d)
            md_name = f"laporan_{ticker}_{year_lbl.replace('–', '-')}.md"
            md_path = Path(tmpdir) / md_name
            md_path.write_text(res.get("report") or "", encoding="utf-8")
            with md_path.open("rb") as doc_f:
                await chat.send_document(
                    document=doc_f,
                    filename=md_name,
                    caption=f"Laporan lengkap Markdown — {ticker.upper()} ({year_lbl})",
                )

    async def cmd_analisis(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not await _guard(update):
            return
        raw_text = update.effective_message.text if update.effective_message else ""
        entries = await asyncio.to_thread(list_library_entries)
        avail = [e["ticker"] for e in entries]
        if not avail:
            await update.effective_message.reply_text(
                "Pustaka masih kosong. Unggah PDF laporan tahunan terlebih dahulu.",
                parse_mode=ParseMode.HTML,
            )
            return

        parsed = parse_analysis_request(raw_text, avail)
        if not parsed["ticker"]:
            buttons = [
                [InlineKeyboardButton(f"{e['ticker'].upper()} — {e['company']} ({', '.join(map(str, e['years']))})", callback_data=f"pick:{e['ticker']}")]
                for e in entries[:8]
            ]
            context.user_data["pending_query"] = parsed["query"]
            context.user_data["pending_year"] = parsed["year"]
            await update.effective_message.reply_text(
                "Pilih emiten di pustaka yang ingin dianalisis:",
                reply_markup=InlineKeyboardMarkup(buttons),
            )
            return

        await _execute_analysis_flow(
            update,
            ticker=parsed["ticker"],
            year=parsed["year"],
            query=parsed["query"],
        )

    async def cmd_koreksi(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not await _guard(update):
            return
        uid = update.effective_user.id
        pending = app.bot_data["pending_uploads"].get(uid)
        if not pending:
            await update.effective_message.reply_text("Tidak ada unggahan PDF yang sedang menunggu konfirmasi.")
            return
        args = context.args or []
        if len(args) < 2 or not args[1].isdigit():
            await update.effective_message.reply_text("Format: <code>/koreksi KODE TAHUN</code>", parse_mode=ParseMode.HTML)
            return
        pending["ticker"] = args[0].strip().lower()
        pending["year"] = int(args[1])
        await update.effective_message.reply_text(
            f"✏️ Nilai diperbarui menjadi <b>{html.escape(pending['ticker'].upper())} {pending['year']}</b>. "
            f"Tekan tombol <b>Konfirmasi &amp; Indeks</b> pada kartu di atas untuk memproses.",
            parse_mode=ParseMode.HTML,
        )

    async def handle_pdf_upload(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not await _guard(update):
            return
        msg = update.effective_message
        doc = msg.document if msg else None
        if not doc:
            return
        ok_size, err_html = check_upload_size(doc.file_size, local_active)
        if not ok_size:
            await msg.reply_text(err_html, parse_mode=ParseMode.HTML)
            return

        wait_msg = await msg.reply_text("⏳ Mengunduh dan mengidentifikasi PDF...", parse_mode=ParseMode.HTML)
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", doc.file_name or f"upload_{int(time.time())}.pdf")
        dest_path = UPLOAD_DIR / f"{int(time.time())}_{safe_name}"

        try:
            tg_file = await doc.get_file()
            local_src = _resolve_local_downloaded_file(tg_file.file_path) if local_active else None
            if local_src is not None:
                await asyncio.to_thread(shutil.copy2, local_src, dest_path)
            else:
                await tg_file.download_to_drive(custom_path=str(dest_path))

            ident = await asyncio.to_thread(identify, dest_path)
        except Exception as exc:
            await wait_msg.edit_text(
                f"❌ <b>Gagal mengidentifikasi PDF:</b> <code>{html.escape(str(exc))}</code>",
                parse_mode=ParseMode.HTML,
            )
            return

        uid = update.effective_user.id
        app.bot_data["pending_uploads"][uid] = {
            "pdf_path": dest_path,
            "filename": doc.file_name or safe_name,
            "ticker": ident.ticker,
            "year": ident.year,
            "identity": ident,
        }
        kb = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton("✅ Konfirmasi & Indeks", callback_data="upload:confirm"),
                    InlineKeyboardButton("❌ Batal", callback_data="upload:cancel"),
                ]
            ]
        )
        await wait_msg.edit_text(
            format_identity_card_html(ident, doc.file_name or safe_name),
            parse_mode=ParseMode.HTML,
            reply_markup=kb,
        )

    async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not await _guard(update):
            return
        cq = update.callback_query
        await cq.answer()
        data = cq.data or ""
        uid = update.effective_user.id

        if data.startswith("pick:"):
            ticker = data.split(":", 1)[1].strip().lower()
            query = context.user_data.pop("pending_query", f"Analisis rasio keuangan {ticker.upper()}")
            year = context.user_data.pop("pending_year", None)
            await cq.edit_message_text(f"✅ Emiten dipilih: <b>{html.escape(ticker.upper())}</b>", parse_mode=ParseMode.HTML)
            await _execute_analysis_flow(update, ticker=ticker, year=year, query=query)
            return

        if data == "upload:cancel":
            pending = app.bot_data["pending_uploads"].pop(uid, None)
            if pending and Path(pending["pdf_path"]).exists():
                Path(pending["pdf_path"]).unlink(missing_ok=True)
            await cq.edit_message_text("❌ Unggahan dibatalkan.")
            return

        if data == "upload:confirm":
            pending = app.bot_data["pending_uploads"].pop(uid, None)
            if not pending:
                await cq.edit_message_text("Tidak ada unggahan yang menunggu konfirmasi.")
                return

            updater = ThrottledStatusUpdater(
                lambda txt: cq.edit_message_text(txt, parse_mode=ParseMode.HTML),
                header=f"⏳ Memproses {pending['ticker'].upper()} {pending['year']}",
                min_interval_s=1.2,
            )
            loop = asyncio.get_running_loop()

            def _progress(stage: str, detail: str) -> None:
                loop.call_soon_threadsafe(
                    asyncio.create_task,
                    updater.update(stage, detail, force=(stage == "selesai")),
                )

            try:
                res = await asyncio.to_thread(
                    add_document,
                    pending["pdf_path"],
                    pending["ticker"],
                    pending["year"],
                    _progress,
                )
            except Exception as exc:
                await cq.edit_message_text(
                    f"❌ <b>Gagal memproses dokumen:</b> <code>{html.escape(str(exc))}</code>",
                    parse_mode=ParseMode.HTML,
                )
                return

            val_note = "" if res["validated"] else "\n⚠️ <i>Sektor non-bank: analisis akan diberi label belum divalidasi.</i>"
            await cq.edit_message_text(
                f"✅ <b>Dokumen siap dianalisis!</b>\n"
                f"• Emiten: <b>{html.escape(str(res['company']))}</b> (<code>{html.escape(res['ticker'].upper())}</code>)\n"
                f"• Tahun: <code>{res['year']}</code> | Sektor: <i>{html.escape(str(res['sector']))}</i>\n"
                f"• Total chunk: <code>{res['chunks']:,}</code> | Waktu: <code>{res['seconds']} s</code>"
                f"{val_note}\n\n"
                f"Kirim <code>/analisis {html.escape(res['ticker'])} {res['year']}</code> untuk memulai analisis.",
                parse_mode=ParseMode.HTML,
            )

    app.add_handler(CommandHandler(["start", "help"], cmd_start))
    app.add_handler(CommandHandler("pustaka", cmd_pustaka))
    app.add_handler(CommandHandler("analisis", cmd_analisis))
    app.add_handler(CommandHandler("koreksi", cmd_koreksi))
    app.add_handler(MessageHandler(filters.Document.PDF, handle_pdf_upload))
    app.add_handler(CallbackQueryHandler(handle_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, cmd_analisis))
    return app


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    app = build_telegram_application()
    allowed = app.bot_data["allowed_users"]
    if not allowed:
        logger.warning(
            "TELEGRAM_ALLOWED_USERS kosong! Bot berjalan dalam mode fail-closed (menolak semua chat). "
            "Isi User ID Anda di .env."
        )
    logger.info(
        "Bot Telegram aktif (polling) | allowlist=%d user | local_api=%s",
        len(allowed),
        app.bot_data["local_api_active"],
    )
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
