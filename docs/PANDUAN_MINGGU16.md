# Panduan Rinci Minggu 16 — Baseline Single-Agent + Bot Telegram (GATE 5)

Minggu 16 merupakan **minggu implementasi terakhir sebelum GATE 5 (Feature Freeze)**. Ada dua
komponen utama yang dibangun dan diuji tuntas:

1. **Baseline Single-Agent (`src/baseline/single_agent.py`, `16.1`–`16.2`):** sistem pembanding
   terkontrol untuk **Skenario 3 (Minggu 20)** yang memakai LLM, knowledge base, ketiga `@tool`,
   dan instrumentasi `results/timing.csv` **yang sama persis** dengan Multi-Agent — hanya
   arsitekturnya yang tunggal (1 agent ReAct + 1 prompt gabungan);
2. **Bot Telegram (`src/telegram_bot.py` + `src/charts.py` + `docker-compose.telegram.yml`,
   `16.3`–`16.4`):** antarmuka pengguna resmi (menggantikan Chainlit di proposal) dengan keamanan
   allowlist user ID (R19), progres 1 pesan yang di-edit berkala (`16.3a`), unggah & konfirmasi PDF
   lewat `identify()` + `add_document()` termasuk dukungan **Local Bot API Server** Docker untuk
   file `> 20 MB` (R18, `16.3b`), perintah `/pustaka` (`16.3c`), keluaran ringkasan HTML + grafik
   rasio `matplotlib` + lampiran file Markdown `.md` (`16.3d`), serta 3–4 screenshot percakapan
   untuk Bab 4 (`16.4`).

> **Target kelulusan Minggu 16 — GATE 5 (Feature Freeze):**
> 1. **Baseline Single-Agent** berjalan **end-to-end** dengan LLM (`openai/gpt-oss-120b`), 3 tool
>    (`ALL_AGENT_TOOLS`), pemulihan `400 tool_use_failed`, dan skema `results/timing.csv`
>    (`architecture="single_agent"`) yang setara 100% dengan Multi-Agent (`16.1`, `16.2`);
> 2. **Bot Telegram** aman di balik allowlist (`fail-closed`, R19), mendukung `/pustaka`, analisis
>    chat + progres edit 1 pesan (`16.3a`), unggah + konfirmasi PDF (`16.3b`), keluaran HTML +
>    grafik rasio PNG + lampiran `.md` (`16.3d`), serta siap Local Bot API Server Docker (`R18`);
> 3. `scripts/check_baseline.py --offline` & `--live` (BBCA 2025) serta
>    `scripts/check_telegram_bot.py --offline` **LULUS** (termasuk uji negatif allowlist, query
>    parser, grafik rasio, & batas 20 MB);
> 4. Uji interaksi live di Telegram menghasilkan **3–4 screenshot Bab 4** (`16.4`);
> 5. **Mulai setelah GATE 5: FREEZE FITUR** — tidak ada penambahan fitur baru lagi, fokus penuh ke
>    Pengujian Skenario 1–3 (Minggu 17–20) dan Penulisan Bab 4–5 (Minggu 21–24).

Perkiraan kerja: **4–6 hari** (termasuk setup `@BotFather` & opsional Docker Local Bot API Server).
Semua kode dijalankan dari `.venv` pada branch **`dev`** (jangan langsung ke `main`).

---

## Status gerbang

- **Minggu 15 SELESAI 100% (30-11-2026):** Orkestrasi LangGraph paralel
  ([graph.py](file:///c:/TugasAkhir/src/agents/graph.py)) lulus `check_graph.py` (`--offline`
  `0,24 s` & `--live` BBCA 2025 `29,70 s` vs `39,05 s` serial = **hemat paralel `9,36 s` / `24,0%`**,
  `6/6` rasio, `44` sitasi `hal.`, `5` URL, diagram PNG `18.426 B`).
- **Paket & runtime sudah terpasang dan terverifikasi (30-11-2026):**
  - `python-telegram-bot==22.8` (API async `Application.builder()`);
  - `matplotlib==3.11.2` (grafik rasio PNG headless `Agg`);
  - `Docker 29.6.2` sudah terpasang di laptop (siap Local Bot API Server untuk PDF `> 20 MB`, R18).
- **Komponen hulu sudah siap panggil tanpa refactor:**
  - `src/agents/tools.py`: `ALL_AGENT_TOOLS`, `invoke_with_tool_recovery()`, `set_chunk_recorder()`;
  - `src/agents/graph.py`: `run_analysis(..., on_stage=...)` & `append_timing_csv(..., architecture=...)`;
  - `src/agents/reporting.py`: `format_telegram_summary()` (HTML `≤ 3.800` char, aman `html.escape`);
  - `src/ingest/pipeline.py`: `identify(pdf_path)` & `add_document(pdf_path, ticker, year, progress=...)`.
- 🔑 **Prasyarat eksternal Telegram (Langkah 0 — sebelum uji live bot):**
  - `TELEGRAM_BOT_TOKEN` dari `@BotFather`;
  - `TELEGRAM_ALLOWED_USERS` (User ID Telegram Anda dari `@userinfobot`);
  - *(Opsional untuk unggah PDF `> 20 MB` lewat chat, R18)* `TELEGRAM_API_ID` & `TELEGRAM_API_HASH`
    dari https://my.telegram.org → *API development tools*.

> **Catatan kerja efisien:** Langkah 1–4 (Baseline Single-Agent + modul grafik + kode Bot Telegram +
> seluruh pengujian `--offline` & `--live` Baseline) dapat dibangun & diuji lebih dulu **tanpa
> menunggu token Telegram**. Begitu token ditaruh di `.env`, bot langsung siap dijalankan!

---

## Keputusan rancangan Minggu 16

### Keputusan 16.A — Baseline Single-Agent Terkontrol & Adil untuk Skenario 3 (`16.1`, `16.2`)

Agar perbandingan **Multi-Agent vs Single-Agent** di Minggu 20 (Skenario 3) sah secara metodologis
dan menjawab pertanyaan sidang *"Kenapa yakin multi-agent lebih baik, bukan cuma karena promptnya
lebih panjang?"*:

1. **Kesetaraan mutlak sumber daya:**
   - **LLM sama persis:** `config.get_llm(effort=config.REASONING_EFFORT, max_tokens=max(config.MAX_TOKENS, 6144))`
     (`openai/gpt-oss-120b`, `temperature=0.0`, `reasoning_effort="medium"`);
   - **Knowledge base sama persis:** `chroma_db` + `BM25` lewat `search_annual_report`;
   - **Tools sama persis:** `ALL_AGENT_TOOLS = [search_annual_report, python_calculator, search_market_news]`;
   - **Pemulihan error sama:** `invoke_with_tool_recovery()` untuk `400 tool_use_failed` (`15.2b`).
2. **Perbedaan murni pada arsitektur:**
   - **Satu** loop ReAct/tool-calling tunggal (`run_single_agent()`) dengan **1 system prompt
     gabungan (`SINGLE_AGENT_SYSTEM_PROMPT`)** yang memuat seluruh instruksi tugas (mencari angka
     laporan keuangan dengan format Indonesia, menghitung rasio SEOJK lewat `python_calculator`,
     mencari berita pasar lewat `search_market_news`, lalu menulis laporan Markdown 5 bagian lengkap
     dengan sitasi halaman & URL);
   - Tanpa pemisahan 4 agen spesialis, tanpa verifikasi grounding Python per metrik, tanpa perakit
     tabel deterministik, dan tanpa paralelisasi;
   - Dibatasi pagar `max_steps = 12` (mencegah infinite loop tool call) dan tetap merekam chunk
     retrieval lewat `set_chunk_recorder()` agar `retrieved_chunks` juga tersedia bila dibandingkan.
3. **Instrumentasi identik (`16.2`):**
   - Menulis ke **`results/timing.csv`** lewat `append_timing_csv(..., architecture="single_agent")`
     dengan kolom yang **100% identik** (`run_id`, `architecture`, `ticker`, `years`, `node="single_agent"`
     + `node="TOTAL_WALL"`, `duration_s`, `llm_calls`, `total_tokens`), sehingga di Minggu 20 tinggal
     membandingkan `architecture == "multi_agent"` vs `"single_agent"` dari satu CSV!
   - Tetap agnostik emiten (0 hardcode nama emiten/Catatan, `ticker` wajib untuk pagar isolasi R9).

### Keputusan 16.B — Keamanan Allowlist (*Fail-Closed*, R19) & Local Bot API Server Docker (R18)

1. **Allowlist User ID (`R19`):**
   - `parse_allowed_users()` mem-parsing `TELEGRAM_ALLOWED_USERS` (integer dipisah koma, mis.
     `123456789,987654321`).
   - Bersifat ***fail-closed***: jika `TELEGRAM_ALLOWED_USERS` kosong atau user ID tidak termasuk
     daftar, bot **menolak** permintaan dengan pesan sopan (*"Akses ditolak — ID Anda tidak terdaftar
     di allowlist bot ini"*) dan **tidak pernah** memanggil LLM / Tavily / pipeline ingest.
2. **Batas Unduhan 20 MB & Local Bot API Server (`R18`, `16.3b`):**
   - Bot Telegram standar hanya bisa mengunduh file `≤ 20 MB`, sedangkan laporan tahunan bank
     umumnya `21–56 MB` (`bbca_2023.pdf` `55,6 MB`, `bmri_2023.pdf` `23,8 MB`).
   - Sediakan **`docker-compose.telegram.yml`** memakai image `aiogram/telegram-bot-api:latest` pada
     `http://localhost:8081` (membaca `TELEGRAM_API_ID` & `TELEGRAM_API_HASH` dari `.env`).
   - Saat bot startup, helper `detect_local_api(url)` mengecek apakah `http://localhost:8081` aktif:
     - **Aktif:** konfigurasi `Application.builder().base_url(f"{url}/bot").base_file_url(f"{url}/file/bot").local_mode(True)` → unduhan PDF **tanpa batas 20 MB**;
     - **Tidak aktif:** jatuh mulus ke server resmi Telegram (`≤ 20 MB`); jika pengguna mengirim PDF
       `> 20 MB`, bot menolak dengan pesan jelas yang menjelaskan cara menyalakan Docker Local Bot
       API Server atau alternatif CLI `python -m src.ingest.pipeline <file.pdf>` (sesuai mitigasi R18).

### Keputusan 16.C — Alur Interaksi Bot Telegram (`16.3a`–`16.3d`)

1. **Perintah & percakapan natural:**
   - `/start` & `/help`: sambutan singkat, daftar perintah, dan contoh pertanyaan;
   - `/pustaka` (`16.3c`): membaca `index.indexed()` + `.metadata.json` lalu menampilkan tabel
     ringkas berbasis bullet HTML (emiten, nama perusahaan, daftar tahun, sektor, label *tervalidasi*
     vs *belum divalidasi*, dan jumlah chunk);
   - `/analisis <ticker> [tahun] [pertanyaan]` **atau** pesan teks biasa (mis. *"Analisis kinerja
     BBCA 2025"* / *"Bandingkan rasio BMRI 2023-2025"*):
     - Helper `parse_analysis_request(text, available_tickers)` mengenali kode saham, daftar tahun
       (1 tahun, beberapa tahun, atau rentang `2023-2025`), dan teks pertanyaan;
     - Jika kode saham tidak ditemukan pada pesan, bot mengirim tombol inline (`InlineKeyboardMarkup`)
       untuk memilih emiten yang tersedia di pustaka.
2. **Progres 1 pesan ter-throttle (`16.3a`):**
   - Class `ThrottledStatusUpdater` mengirim 1 pesan awal (*"⏳ Memulai analisis..."*) lalu
     **mengedit pesan yang sama** setiap tahap berubah (`extraction`, `market`, `analyst`, `reporting`,
     atau `identifikasi`, `parse`, `potong`, `indeks` saat unggah PDF) dengan jeda minimum `1,2 s`
     agar aman dari batas rate-limit Telegram (`±1 edit/detik/chat`).
   - Eksekusi berat (`run_analysis()` dan `identify()`/`add_document()`) dijalankan di worker thread
     via `asyncio.to_thread(...)` + `loop.call_soon_threadsafe(...)` untuk menjadwalkan edit pesan
     secara aman tanpa memblokir event loop bot!
3. **Alur unggah PDF dengan konfirmasi tombol (`16.3b`):**
   - Pengguna mengirim dokumen `.pdf` → bot mengunduh ke `data/uploads/` → menjalankan `identify()`
     → menampilkan kartu pratinjau berisi `Nama Emiten`, `Kode Saham`, `Tahun Buku`, `Sektor`,
     `Status Validasi`, dan `Sumber` (*sudah ada di pustaka / cache* vs *deteksi baru*) dengan 2
     tombol inline: **`✅ Konfirmasi & Indeks`** dan **`❌ Batal`** (plus instruksi singkat
     `/koreksi <kode> <tahun>` bila tebakan perlu diubah sebelum konfirmasi).
   - Setelah dikonfirmasi → menjalankan `add_document(pdf_path, ticker, year, progress=...)` dengan
     progres 1 pesan → jika hash sudah ada di pustaka, langsung selesai dari cache dalam hitungan detik!
4. **Format keluaran 3 lapis (`16.3d`):**
   - **Pesan 1 (teks HTML):** `res["telegram_summary"]` (`≤ 4.096` karakter, bebas tabel Markdown);
   - **Pesan 2 (gambar PNG):** grafik rasio keuangan dari `src/charts.py` (`render_ratio_chart()`)
     dengan garis ambang OJK & label *belum divalidasi* bila non-bank;
   - **Pesan 3 (dokumen `.md`):** file `laporan_<ticker>_<tahun>.md` berisi `res["report"]` lengkap
     dengan seluruh tabel & sitasi halaman/URL.

---

## Langkah 0 — Siapkan Kredensial Telegram di `.env` · 10 menit

*(Bisa dilakukan paralel atau sesudah Langkah 1–4 selesai.)*

1. Buka Telegram, cari **`@BotFather`**, kirim `/newbot`, beri nama (mis. `OJK Finance Agent`) dan
   username berakhiran `bot` → salin token ke `.env` sebagai `TELEGRAM_BOT_TOKEN=...`.
2. Cari **`@userinfobot`**, kirim `/start` → salin angka `Id` Anda ke `.env` sebagai
   `TELEGRAM_ALLOWED_USERS=<id_anda>`.
3. *(Opsional untuk unggah PDF `> 20 MB`, R18)* Daftar di https://my.telegram.org → *API development
   tools* → salin `App api_id` dan `App api_hash` ke `.env` sebagai `TELEGRAM_API_ID` dan
   `TELEGRAM_API_HASH`.
4. Cek konfigurasi:
   ```powershell
   python -m src.config
   ```

---

## Langkah 1 — Bangun Baseline Single-Agent (`src/baseline/single_agent.py`, `16.1`–`16.2`) · ½ hari

Bangun `src/baseline/single_agent.py` (100% generik, 0 hardcode emiten):

1. **`SINGLE_AGENT_SYSTEM_PROMPT`:** 1 prompt terpadu yang menginstruksikan seluruh alur kerja
   (ekstraksi angka laporan keuangan Indonesia + satuan → perhitungan 6 rasio SEOJK atau 2 rasio
   umum lewat `python_calculator` → pencarian berita/OJK lewat `search_market_news` → penulisan
   laporan Markdown 5 bagian lengkap dengan sitasi halaman & URL + penafian non-rekomendasi).
2. **`run_single_agent(query, ticker, year=None, *, sector=None, max_steps=12, log_timing=True, timing_csv=None, llm=None, tools=None) -> dict[str, Any]`:**
   - Validasi `ticker` wajib (R9);
   - Mengikat `tools or ALL_AGENT_TOOLS` ke `llm or config.get_llm(effort=config.REASONING_EFFORT, max_tokens=max(config.MAX_TOKENS, 6144))`;
   - Menjalankan loop tool-calling ReAct hingga `max_steps` memakai `invoke_with_tool_recovery()`
     (`15.2b`), mengeksekusi setiap `tool_call`, dan mencatat `retrieved_chunks` lewat
     `set_chunk_recorder()`;
   - Mengakumulasi `llm_calls`, `tool_calls`, `tool_error_retries`, `input_tokens`, `output_tokens`,
     `total_tokens`, serta `wall_seconds`;
   - Mencatat ke **`results/timing.csv`** lewat `append_timing_csv(..., architecture="single_agent")`
     (`16.2`);
   - Mengembalikan dict hasil berstruktur sejalan dengan `run_analysis()` (`run_id`, `architecture`,
     `ticker`, `year`, `report`, `retrieved_chunks`, `tool_trace`, `metrics_auto`, `timing_summary`).
3. **CLI smoke test:**
   ```powershell
   python -m src.baseline.single_agent --ticker bbca --year 2025 --out results/baseline_report_bbca_2025.md
   ```

---

## Langkah 2 — Pemeriksaan Baseline Single-Agent (`scripts/check_baseline.py`) · 1–2 jam

Buat `scripts/check_baseline.py` dengan mode `--offline` (`0` token LLM) dan `--live` (BBCA 2025):

- **A. Kesetaraan konfigurasi & tool (`16.1`):** memakai `ALL_AGENT_TOOLS` persis sama dengan
  Multi-Agent (`search_annual_report`, `python_calculator`, `search_market_news`) & 0 kebocoran
  emiten/Catatan di `src/baseline/single_agent.py`.
- **B. Loop tool-calling & instrumentasi `timing.csv` (`16.2`):** mock LLM memanggil 2 tool lalu
  menghasilkan laporan Markdown → `timing.csv` mencatat `architecture="single_agent"` dengan skema
  kolom identik `multi_agent` + `retrieved_chunks` terekam.
- **C. Uji negatif (3 kasus):**
  1. `ticker=""` → ditolak `ValueError` (R9);
  2. Simulasi `400 tool_use_failed` → pulih lewat `invoke_with_tool_recovery()` (`15.2b`);
  3. Mock LLM selalu memanggil tool tak henti → berhenti bersih di `max_steps` tanpa crash/hang.
- **D. Uji live (`--live`):** jalankan `run_single_agent()` penuh untuk **BBCA 2025** dengan query
  yang **sama persis** dengan uji E2E Minggu 15 → simpan laporan ke
  `results/baseline_report_bbca_2025.md`, ringkasan ke `results/check_baseline.json`, dan baris
  `single_agent` ke `results/timing.csv` (sekaligus pratinjau perbandingan Multi-Agent vs
  Single-Agent!).

---

## Langkah 3 — Grafik Rasio (`src/charts.py`) & Docker Local Bot API (`docker-compose.telegram.yml`) · 2 jam

1. **`src/charts.py` (`16.3d`):**
   - Memakai `matplotlib.use("Agg")` (headless);
   - `render_ratio_chart(ratios, company, ticker, out_path) -> Path | None`:
     - Merender bar chart 1 tahun atau multi-tahun (grouped bars) dengan angka label jelas, garis
       ambang prudensial OJK (CAR ≥ 8%, ROA > 1,5%, ROE > 15%, NIM > 3%, NPL < 5%, LDR 78–92%), dan
       penanda eksplisit ***Belum Divalidasi*** untuk profil non-bank (`R17`);
     - Mengembalikan `None` secara aman jika tidak ada rasio `ok`.
2. **`docker-compose.telegram.yml` (mitigasi R18):**
   - Menjalankan `aiogram/telegram-bot-api:latest` pada port `8081:8081` dengan volume lokal untuk
     cache file dan membaca `TELEGRAM_API_ID` / `TELEGRAM_API_HASH` dari `.env` (`--local`).

---

## Langkah 4 — Bangun Bot Telegram (`src/telegram_bot.py`, `16.3`–`16.3d`) & Uji Otomatis (`scripts/check_telegram_bot.py`) · ½–1 hari

1. **Bangun `src/telegram_bot.py`:**
   - Helper murni yang mudah diuji offline:
     - `parse_allowed_users(raw)` & `is_user_authorized(user_id, allowed)` (*fail-closed*, R19);
     - `list_library_entries()` & `format_library_html(entries)` (`/pustaka`, `16.3c`);
     - `parse_analysis_request(text, available_tickers)` (ekstrak ticker, tahun/rentang, query);
     - `detect_local_bot_api(url)` & `check_upload_size(file_size_bytes, local_api_active)` (R18);
     - `ThrottledStatusUpdater` (edit 1 pesan maks. `1× / 1,2 s`, `16.3a`);
     - `format_identity_card_html(identity, filename)` (kartu konfirmasi unggah PDF, `16.3b`).
   - Handler async `python-telegram-bot==22.8`:
     - `/start`, `/help`, `/pustaka`, `/analisis`, `/koreksi`;
     - `MessageHandler(filters.Document.PDF)` → unduh → `identify()` → tombol inline konfirmasi;
     - `CallbackQueryHandler` → konfirmasi unggah (`add_document()`) / batal / pilih emiten;
     - `MessageHandler(filters.TEXT & ~filters.COMMAND)` → analisis natural → `run_analysis()` +
       kirim HTML summary + grafik PNG (`src/charts.py`) + file `.md`.
2. **Buat `scripts/check_telegram_bot.py --offline`:**
   - **A.** Allowlist *fail-closed* (empty → tolak semua; terdaftar → izin; asing → tolak, R19);
   - **B.** `/pustaka` membaca pustaka nyata (`bbca` & `bmri` 2023–2025) & merender HTML valid `≤ 4.096` char;
   - **C.** Parser query (`"Analisis BBCA 2025"`, `"/analisis bmri 2023-2025 tren NPL"`, tanpa ticker → `None`);
   - **D.** Pagar ukuran unggahan R18 (`55 MB` ditolak ramah bila `local_api=False`, diizinkan bila `local_api=True`) & throttle editor;
   - **E.** `render_ratio_chart()` menghasilkan file PNG valid (1 tahun bank, multi-tahun bank, non-bank *belum divalidasi*, dan `None` saat rasio kosong).

---

## Langkah 5 — Uji Live Bot Telegram & Ambil 3–4 Screenshot Bab 4 (`16.4`) · ½–1 jam

Setelah `TELEGRAM_BOT_TOKEN` & `TELEGRAM_ALLOWED_USERS` diisi di `.env`:

1. *(Opsional untuk PDF > 20 MB)* Nyalakan Local Bot API Server:
   ```powershell
   docker compose -f docker-compose.telegram.yml up -d
   ```
2. Jalankan bot dalam mode polling:
   ```powershell
   python -m src.telegram_bot
   ```
3. Uji langsung dari akun Telegram Anda dan ambil **3–4 screenshot** (`results/screenshots/`):
   - Screenshot 1: perintah **`/pustaka`** menampilkan daftar BBCA & BMRI 2023–2025;
   - Screenshot 2: **unggah PDF** (bisa uji ulang PDF yang sudah ada di pustaka → kartu konfirmasi
     muncul & selesai cepat dari cache);
   - Screenshot 3: **progres 1 pesan** saat analisis berjalan (`extraction → market → analyst → reporting`);
   - Screenshot 4: **hasil akhir** berupa pesan ringkasan HTML + grafik rasio PNG + lampiran file `.md`.

---

## Langkah 6 — Verifikasi GATE 5, Catat Hasil, & Commit ke Branch `dev` · ½ jam

1. Isi **Lembar hasil** di bawah.
2. Centang butir **GATE 5** di bawah dan `16.1`–`16.4` di [ROADMAP.md](file:///c:/TugasAkhir/docs/ROADMAP.md).
3. Jalankan seluruh pemeriksaan offline proyek (7 skrip sekaligus) — pastikan semuanya **LULUS**:
   ```powershell
   .venv\Scripts\python.exe scripts\check_telegram_bot.py --offline
   .venv\Scripts\python.exe scripts\check_baseline.py --offline
   .venv\Scripts\python.exe scripts\check_graph.py --offline
   .venv\Scripts\python.exe scripts\check_reporting.py --offline
   .venv\Scripts\python.exe scripts\check_market.py --offline
   .venv\Scripts\python.exe scripts\check_analyst.py --offline
   .venv\Scripts\python.exe scripts\check_extraction.py --offline
   ```
4. Commit & push ke branch **`dev`** (pastikan `.env` dan token bot tidak pernah ikut ter-commit).

---

## Gerbang — GATE 5 (Feature Freeze)

- [x] **16.1** `src/baseline/single_agent.py` memakai LLM, knowledge base, dan 3 tool (`ALL_AGENT_TOOLS`) yang sama persis dengan Multi-Agent + pemulihan `tool_use_failed` *(30-11-2026: termasuk pola 502 `Model called python tool` & sintesis bersih bebas `ToolMessage`)*
- [x] **16.2** Instrumentasi waktu & token Baseline tercatat ke `results/timing.csv` (`architecture="single_agent"`) dengan skema identik Multi-Agent *(30-11-2026: terverifikasi BBCA 2025 `48,13 s`, `62.508` tok)*
- [x] **16.3** `src/telegram_bot.py` berjalan mode polling dengan allowlist user ID (*fail-closed*, R19) *(30-11-2026: lolos `check_telegram_bot.py --offline`)*
- [x] **16.3a** Progres langkah agent & unggah mengedit 1 pesan ter-throttle (`≥ 1,2 s`) *(30-11-2026: `ThrottledStatusUpdater` teruji)*
- [x] **16.3b** Alur unggah PDF (`identify()` → tombol konfirmasi → `add_document()` + cache hash) & dukungan Local Bot API Server Docker (`docker-compose.telegram.yml`, R18) *(30-11-2026: pagar 20 MB & pemetaan volume Docker siap)*
- [x] **16.3c** Perintah `/pustaka` menampilkan emiten × tahun × sektor × status validasi *(30-11-2026: teruji pada ChromaDB nyata BBCA & BMRI 2023–2025)*
- [x] **16.3d** Keluaran 3 lapis: ringkasan HTML (`≤ 4.096` char) + grafik rasio PNG (`src/charts.py`) + file laporan lengkap `.md` *(30-11-2026: contoh grafik `results/sample_chart_bbca_2023_2025.png` `148.804 B` dicek visual)*
- [ ] **16.4** 3–4 screenshot percakapan Telegram tersimpan ke `results/screenshots/` untuk Bab 4 (`/pustaka`, unggah, progres, hasil laporan) *(riwayat chat live sudah lengkap & terverifikasi 30-11-2026 — tinggal di-crop kapan saja sebelum penulisan Bab 4)*
- [x] **GATE 5 (FEATURE FREEZE):** **LULUS PENUH (30-11-2026)** — Sistem Multi-Agent **DAN** Baseline Single-Agent dua-duanya lulus uji end-to-end live, serta Bot Telegram + Docker Local Bot API Server (`R18`) lulus uji live penuh (BBCA 2023–2025, unggah & analisis bank baru BJBR 2025, serta bank syariah BRIS 2025 berlabel *Belum Divalidasi* dengan conditional retry aktif di `results/timing.csv`). **Mulai sini FEATURE FREEZE aktif — fokus penuh ke Pengujian Skenario 1–3 (Minggu 17–20)!**

---

## Kalau ada masalah

| Gejala | Penyebab | Perbaikan |
|---|---|---|
| `telegram.error.BadRequest: File is too big` saat unggah PDF > 20 MB | Bot masih memakai server Telegram standar (batas unduh 20 MB, R18) | Jalankan `docker compose -f docker-compose.telegram.yml up -d` dengan `TELEGRAM_API_ID` & `TELEGRAM_API_HASH` di `.env`, lalu restart bot (atau gunakan fallback CLI `python -m src.ingest.pipeline`) |
| `telegram.error.RetryAfter` saat progres berjalan | Pesan diedit lebih cepat dari 1× per detik | Gunakan `ThrottledStatusUpdater` dengan `min_interval_s=1.2` |
| `telegram.error.BadRequest: Can't parse entities` | Karakter `<`, `>`, `&` tidak di-escape pada mode HTML | Pastikan semua teks dinamis melewati `html.escape(..., quote=True)` |
| Bot membalas *"Akses ditolak"* ke akun sendiri | `TELEGRAM_ALLOWED_USERS` di `.env` belum berisi ID Telegram Anda | Kirim `/start` ke `@userinfobot`, salin angka ID ke `TELEGRAM_ALLOWED_USERS` di `.env`, lalu restart bot |
| Baseline Single-Agent berhenti sebelum selesai karena `max_steps` | 1 agent mencoba terlalu banyak pencarian/perhitungan berturut-turut | Catat jujur sebagai karakteristik/keterbatasan arsitektur Single-Agent untuk pembahasan Skenario 3 Bab 4 (jangan kurangi keadilan alatnya) |

---

## Lembar hasil — isi sambil jalan

### A. Pemeriksaan otomatis & uji negatif (Langkah 2 & 4)

| Item | Hasil |
|---|---|
| `scripts/check_baseline.py --offline` (kesetaraan tool, `timing.csv`, 3 uji negatif) | **LULUS** (30-11-2026, `0,01 s` — A: `ALL_AGENT_TOOLS` sama & 0 kebocoran emiten; B: loop ReAct, pagar ticker R9, `timing.csv` `architecture="single_agent"`; C: 3/3 uji negatif ticker kosong / `400 tool_use_failed` / `max_steps` lulus) |
| `scripts/check_telegram_bot.py --offline` (allowlist R19, `/pustaka`, query parser, batas 20 MB R18, grafik PNG) | **LULUS** (30-11-2026, `1,37 s` — A: allowlist *fail-closed*; B: `/pustaka` membaca ChromaDB nyata & 0 kebocoran emiten; C: parser query natural & kartu konfirmasi HTML; D: pagar 20 MB R18 & throttle editor; E: grafik PNG headless 1-thn, multi-thn, non-bank R17, & kosong) |
| Regresi 7 skrip offline (`telegram_bot`, `baseline`, `graph`, `reporting`, `market`, `analyst`, `extraction`) | **LULUS** (30-11-2026 — seluruh 7 skrip uji offline lulus 100% tanpa regresi) |

### B. Pratinjau Perbandingan Live: Multi-Agent vs Baseline Single-Agent (BBCA 2025 — `results/timing.csv`)

| Arsitektur | Waktu *Wall-Clock* | LLM Calls | Total Token | Rasio / Sitasi | Audit 5 Bagian & URL |
|---|---:|---:|---:|---|---|
| **Multi-Agent (`graph.py`)** | **`29,70 s`** *(paralel, 38,3% lebih cepat)* | `10` | **`60.366`** | `6/6` rasio deterministik Python + 15 komponen · `44` hal. · `5` URL | **LULUS** (`0` URL palsu, `10.657` ch) |
| **Baseline Single-Agent (`single_agent.py`)** | `48,13 s` *(termasuk 2× `tool_error_retries`)* | `9` | `62.508` | `6/6` rasio dikutip dari teks (`0`× `python_calculator`) · `38` hal. · `3` URL | 5/5 bagian hadir (`4.576` ch, tanpa tabel komponen & tanpa dokumen OJK) |

### C. Verifikasi Live Bot Telegram & Screenshot Bab 4 (Langkah 5)

| Item | Hasil / Lokasi File |
|---|---|
| Contoh grafik rasio (`src/charts.py`) | Dicek visual 30-11-2026: `results/sample_chart_bbca_2023_2025.png` (`148.804 B`, 6 panel CAR–LDR 2023–2025 + garis ambang OJK) |
| Mode API Telegram yang dipakai | **Local Bot API Server Docker** (`aiogram/telegram-bot-api` di `localhost:8081`, bebas batas 20 MB, R18) — lengkap dengan probe JSON `detect_local_bot_api()` & pemetaan path WSL2 (`:` → `\uf03a`) |
| Uji live percakapan & unggah PDF | **LULUS (30-11-2026):** `/start`, `/pustaka` (`5.638` chunk BBCA+BMRI), analisis BBCA `2023–2025` (`56,83 s`, HTML + grafik PNG + `.md`), pertanyaan investasi non-rekomendasi (`66,64 s`), unggah & indeks bank baru **BJBR 2025** (`35,85 s`, `9,3 KB` `.md`), dan unggah & analisis bank syariah **BRIS 2025** (`17,12 s`, conditional retry `#2` sukses live di `results/timing.csv`, profil `general` *Belum Divalidasi*) |
| Allowlist R19 (`TELEGRAM_ALLOWED_USERS`) | Aktif (`allowlist=1 user`, mode *fail-closed*) |
| Screenshot `/pustaka`, unggah PDF, progres, & hasil laporan + grafik | Riwayat chat live tersimpan di Telegram (siap di-crop ke `results/screenshots/` sebelum Bab 4 Minggu 21) |
