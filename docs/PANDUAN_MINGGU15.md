# Panduan Rinci Minggu 15 — Orkestrasi LangGraph

Minggu 15 menyatukan keempat agen spesialis yang telah selesai dan lulus uji (Minggu 9–14) —
**Extraction Agent**, **Financial Analyst Agent**, **Market Observer Agent**, dan **Reporting Agent**
— ke dalam satu **`StateGraph(AgentState)`** menggunakan **LangGraph** (`src/agents/graph.py`),
lengkap dengan **eksekusi paralel**, **conditional retry** saat ekstraksi gagal, penanganan error
`400 tool_use_failed`, pagar **`recursion_limit`**, instrumentasi waktu per node ke
`results/timing.csv`, ekspor diagram arsitektur untuk Bab 4, dan uji **end-to-end** penuh.

> **Target kelulusan Minggu 15 (`15.1`–`15.6`):**
> 1. `StateGraph(AgentState)` menjalankan cabang **`extraction → analyst`** secara **paralel**
>    dengan cabang **`market`**, lalu bergabung tepat satu kali (*fan-in* dengan `defer=True`) di
>    **`reporting → END`** (`15.1`);
> 2. Conditional edge pada `extraction` mengulang **maks. 1×** (`config.MAX_EXTRACTION_RETRIES`)
>    saat ekstraksi gagal/kosong; jika tetap gagal, **melewati `analyst`** dan langsung ke
>    `reporting` untuk menghasilkan laporan kegagalan yang jujur (`15.2`);
> 3. Penanganan error `400 tool_use_failed` (`15.2b`) memastikan retry memakai **pesan korektif**
>    yang menyebut daftar nama tool bahasa Inggris yang sah (bukan retry polos pada `temperature=0`);
> 4. Pagar `recursion_limit = config.RECURSION_LIMIT` (`25`) aktif pada setiap pemanggilan graph (`15.3`);
> 5. Timestamp masuk/keluar setiap node + token tercatat otomatis ke **`results/timing.csv`** (`15.4`);
> 6. Diagram arsitektur graph ter-ekspor ke **`results/graph_architecture.png`** (plus `.mmd`) untuk
>    Bab 4 (`15.5`);
> 7. `scripts/check_graph.py --offline` (termasuk 5 uji negatif: paralelisme, retry 1× berhasil,
>    retry gagal → skip analyst, simulasi `400 tool_use_failed`, dan `GraphRecursionError`) + uji
>    **`--live` end-to-end penuh** (BBCA & opsional BMRI) **LULUS** (`15.6`).

Perkiraan kerja: **3–5 hari**. Semua kode dijalankan dari `.venv` pada branch **`dev`** (jangan
langsung ke `main`).

---

## Status gerbang

- **Keempat Agent SELESAI 100% (27-11-2026):**
  - Agent 1 — [extraction.py](file:///c:/TugasAkhir/src/agents/extraction.py) (**GATE 4 LULUS**: BBCA `23/24 = 95,8%`, BMRI `21/24 = 87,5%`);
  - Agent 2 — [analyst.py](file:///c:/TugasAkhir/src/agents/analyst.py) (Lapis 1 GT **6/6 < 5% MAPE**, 4/4 uji negatif);
  - Agent 3 — [market.py](file:///c:/TugasAkhir/src/agents/market.py) (domain dinamis `bca.co.id` / `bankmandiri.co.id`, 4/4 uji negatif degradasi mulus);
  - Agent 4 — [reporting.py](file:///c:/TugasAkhir/src/agents/reporting.py) (Markdown 5 bagian + audit URL + `format_telegram_summary()`, 5/5 uji negatif).
- **`langgraph==1.2.17`** terpasang di `.venv` dan sudah diverifikasi mendukung `add_node(..., defer=True)` serta `MermaidDrawMethod.API`.
- **OpenRouter prabayar** (`openai/gpt-oss-120b`) dan **`TAVILY_API_KEY`** aktif di `.env`.
- Git aktif di branch **`dev`** (`origin/dev`), `main` tetap utuh.

> **Aturan disiplin lintas emiten (risiko R10):**
> `src/agents/graph.py` bersifat 100% agnostik emiten — menerima `ticker`, `query`, dan `year`
> secara dinamis, lalu meneruskannya ke keempat agen. Parameter `ticker` wajib terisi dan
> tervalidasi di pintu masuk graph (pagar isolasi R9).

---

## Keputusan rancangan Minggu 15

### Keputusan 15.A — Topologi Paralel + Fan-In Tunggal dengan `defer=True` (`15.1`, `15.2`)

```mermaid
flowchart TD
    START([START]) --> EXT[extraction]
    START --> MKT[market]
    EXT -->|sukses: ok > 0| ANA[analyst]
    EXT -->|gagal & retry < 1| EXT
    EXT -->|gagal permanen| REP
    ANA --> REP["reporting (defer=True)"]
    MKT --> REP
    REP --> END([END])
```

- **Kenapa paralel `extraction → analyst` ∥ `market`?**
  - `market_node` (Minggu 13) hanya membaca `ticker`, `sector`, dan `year` tanpa bergantung pada
    `extracted_data` maupun `ratios` (Keputusan 13.D).
  - Menjalankannya paralel dengan cabang `extraction → analyst` memangkas waktu *wall-clock* sebesar
    durasi penuh Market Observer (`±5–8 s`) — memperkuat efisiensi Multi-Agent pada **Skenario 3
    (Minggu 20)**.
- **Kenapa `reporting` WAJIB memakai `defer=True`?**
  - Di LangGraph Pregel, `market` biasanya selesai lebih cepat (`~5 s`, superstep 1) dibanding
    `extraction` (`~12–35 s`, atau sampai superstep 2–3 bila terjadi retry + `analyst`).
  - Tanpa `defer=True`, `reporting` akan terpicu **dua kali** (pertama segera setelah `market`
    selesai saat `ratios` masih kosong, lalu kedua setelah `analyst`).
  - Dengan `builder.add_node("reporting", reporting_fn, defer=True)` (terverifikasi tersedia di
    `langgraph==1.2.17`), LangGraph menunda eksekusi `reporting` sampai **seluruh cabang hulu
    selesai tuntas**, sehingga `reporting` berjalan **tepat 1 kali** dengan state lengkap.
- **Konkurensi State (`AgentState`):**
  - Karena `extraction` dan `market` berjalan pada superstep yang sama, setiap field yang ditulis
    keduanya secara bersamaan **wajib memiliki reducer**:
    - `messages`: sudah memakai `Annotated[list[AnyMessage], add_messages]` ✓;
    - `node_timings`: wajib memakai **`Annotated[list[dict[str, Any]], operator.add]`** agar log
      timing dari cabang paralel digabung tanpa memicu `InvalidUpdateError`;
    - Field lainnya terpisah tegas (`extraction` → `sector`, `extracted_data`, `retrieved_chunks`,
      `extraction_errors`, `extraction_retries`, `extraction_stats`; `market` → `market_context`,
      `market_errors`, `market_stats`).

### Keputusan 15.B — Conditional Retry Ekstraksi & Pemulihan `400 tool_use_failed` (`15.2`, `15.2b`)

1. **Conditional Edge `route_after_extraction(state)` (`15.2`):**
   - Menghitung jumlah metrik berstatus `"ok"` pada `state["extracted_data"]`.
   - **Jalur 1 (`ok_count > 0`):** lanjut ke `"analyst"` (normal).
   - **Jalur 2 (`ok_count == 0` dan `extraction_retries < config.MAX_EXTRACTION_RETRIES`):** kembali
     ke `"extraction"` untuk **1× percobaan ulang** (total maks. 2 kali eksekusi).
   - **Jalur 3 (`ok_count == 0` dan `extraction_retries >= config.MAX_EXTRACTION_RETRIES`):** langsung
     ke `"reporting"` (**melewati `analyst`** agar tidak menghitung rasio dari data kosong!).
     `reporting_node` (Minggu 14) sudah mendukung kondisi ini dan menghasilkan laporan kegagalan
     yang jujur beserta daftar `extraction_errors`.
   - **Perbaikan penting pada `extraction_retries`:** di `src/agents/extraction.py` baris 744,
     `extraction_retries` sebelumnya diisi `followup_calls` internal per kelompok metrik. Di Minggu
     15, kita pisahkan jelas: `extraction_retries` di `AgentState` **khusus menghitung jumlah retry
     tingkat-graph** (`0` pada percobaan pertama, `1` setelah retry pertama), sementara `followup_calls`
     tetap tercatat di `extraction_stats["followup_calls"]`.
   - Jika `extract_metrics()` melempar exception (mis. timeout sementara atau kegagalan parsing),
     wrapper `extraction` di `graph.py` menangkapnya dengan bersih, mencatat ke `extraction_errors`,
     dan mengembalikan `extracted_data = {}` agar conditional edge dapat melakukan retry 1× secara
     terkendali tanpa crash.
   - **Dukungan saldo pembanding `t-1` (persiapan Skenario 2 & 3):** saat `sector == "bank"` dan
     tahun minimum yang diminta punya dokumen untuk diambil kolom pembandingnya (`min_year - 1`,
     mis. `2022` dari laporan `2023`), wrapper ekstraksi dapat ikut mengekstrak metrik saldo
     pembanding `t-1` lewat `extract_metrics(..., years=min_year - 1, source_doc_year=min_year)`
     secara opsional (`include_comparative_prev=True`, default aktif pada `bank`), sehingga perhitungan
     rata-rata `ROA`, `ROE`, dan `NIM` langsung akurat bahkan untuk permintaan 1 tahun!
2. **Pemulihan Error `400 tool_use_failed` (`15.2b`):**
   - Seluruh nama `@tool` sudah berbahasa Inggris (`search_annual_report`, `python_calculator`,
     `search_market_news` — temuan 2.5b).
   - Tambahkan helper generik **`invoke_with_tool_recovery(llm_with_tools, messages, valid_tool_names, ...)`**
     di `src/agents/tools.py` (dipakai bersama oleh agent maupun Baseline Single-Agent Minggu 16):
     - Mendeteksi error HTTP 400 dengan pola `tool_use_failed` / `failed_generation` / `not in request.tools`;
     - **TIDAK** melakukan retry polos (pada `temperature=0`, input identik menghasilkan error identik);
     - Menyisipkan pesan korektif `HumanMessage` yang secara eksplisit menyebutkan daftar nama tool
       bahasa Inggris yang sah (`valid_tool_names`) lalu mengulang 1×.

### Keputusan 15.C — Pagar `recursion_limit` & Instrumentasi `results/timing.csv` (`15.3`, `15.4`)

1. **Pagar `recursion_limit` (`15.3`):**
   - Setiap `graph.invoke(...)` / `graph.stream(...)` di `run_analysis()` wajib mengirim
     `config={"recursion_limit": recursion_limit}` dengan default `config.RECURSION_LIMIT` (`25`).
   - Diuji negatif di `check_graph.py` dengan `recursion_limit=2` pada graph yang memicu retry untuk
     membuktikan `GraphRecursionError` benar-benar menghentikan potensi *infinite loop*.
2. **Skema `results/timing.csv` Terpadu untuk Multi-Agent & Single-Agent (`15.4` & `16.2`):**
   - Wrapper `_instrument_node(name, fn)` mencatat timestamp ISO-8601 (`started_at`, `ended_at`),
     durasi presisi (`duration_s` dari `time.perf_counter()`), `status`, `llm_calls`, dan `total_tokens`
     per node, lalu menambahkannya ke `state["node_timings"]` (reducer `operator.add`).
   - Setelah run selesai, `append_timing_csv()` menulis 1 baris per node + 1 baris ringkasan
     `node="TOTAL_WALL"` ke **`results/timing.csv`** dengan kolom:
     `run_id, architecture, ticker, years, query_preview, node, attempt, started_at, ended_at, duration_s, status, llm_calls, total_tokens`
   - Karena kolom `architecture` (`"multi_agent"` vs `"single_agent"`) dan `TOTAL_WALL` sudah
     disiapkan sejak sekarang, Baseline Single-Agent di Minggu 16 (`16.2`) dan Skenario 3 di Minggu 20
     langsung menulis ke file dan format yang sama persis!

### Keputusan 15.D — Ekspor Diagram Graph untuk Bab 4 (`15.5`)

- Sediakan fungsi **`export_graph_diagram(graph, png_path, mmd_path)`**:
  1. Selalu simpan kode Mermaid teks ke `results/graph_architecture.mmd` (bekerja 100% offline);
  2. Panggil `graph.get_graph().draw_mermaid_png(output_file_path=...)` (`MermaidDrawMethod.API`)
     untuk menghasilkan gambar **`results/graph_architecture.png`** siap tempel ke Bab 4 (dengan
     penanganan ramah jika sedang offline tanpa merusak eksekusi pipeline).

### Keputusan 15.E — API Siap Bot Telegram (`on_stage` callback, persiapan `16.3a`)

- Fungsi entri utama **`run_analysis(...)`** di `src/agents/graph.py` menerima parameter opsional
  `on_stage: Callable[[str, str], None] | None = None`.
- Setiap kali node masuk/selesai (`extraction`, `analyst`, `market`, `reporting`), wrapper memanggil
  `on_stage(node_name, status_message)` secara aman.
- Hasilnya: di Minggu 16 (`16.3a`), Bot Telegram tinggal meneruskan callback yang mengedit pesan
  progres chat tanpa perlu mengubah kode orkestrasi LangGraph sama sekali!

---

## Langkah 1 — Perbarui `AgentState` & Helper `tool_use_failed` (`state.py`, `tools.py`, `extraction.py`) · 1 jam

1. **[state.py](file:///c:/TugasAkhir/src/agents/state.py):**
   - Tambahkan field reducer konkurensi pada `AgentState`:
     - `run_id: str`
     - `include_comparative_prev: bool`
     - `telegram_summary: str`
     - `node_timings: Annotated[list[dict[str, Any]], operator.add]`
2. **[tools.py](file:///c:/TugasAkhir/src/agents/tools.py):**
   - Tambahkan `is_tool_use_failed_error(exc: Exception) -> bool` dan
     `invoke_with_tool_recovery(llm_with_tools, messages, valid_tool_names, max_retries=1)` (`15.2b`).
   - Ekspor daftar `ALL_AGENT_TOOLS = [search_annual_report, python_calculator, search_market_news]`
     agar konsisten dipakai Multi-Agent maupun Baseline Single-Agent (Minggu 16).
3. **[extraction.py](file:///c:/TugasAkhir/src/agents/extraction.py):**
   - Pastikan `extraction_node` tidak mencampur `followup_calls` internal ke `extraction_retries`
     tingkat-graph (biarkan `extraction_retries` dikelola bersih sebagai counter retry graph `15.2`).

---

## Langkah 2 — Bangun Orkestrator LangGraph (`src/agents/graph.py`, `15.1`–`15.5`) · ½–1 hari

Bangun `src/agents/graph.py` dengan struktur modular & mudah diuji offline maupun live:

1. **Fungsi routing & pengecekan hasil ekstraksi (`15.2`):**
   - `count_ok_metrics(extracted_data) -> int`
   - `route_after_extraction(state: AgentState) -> Literal["analyst", "extraction", "reporting"]`:
     - `ok_count > 0` → `"analyst"`
     - `ok_count == 0` dan `retries < max_retries` → `"extraction"` (retry 1×)
     - selain itu → `"reporting"` (skip `analyst`, lapor jujur)
2. **Pembungkus instrumentasi node (`15.4`, `16.3a`):**
   - `_wrap_node(name, fn, on_stage=None)` mencatat `started_at`, `ended_at`, `duration_s`, `status`,
     `llm_calls`, `total_tokens`, dan mengembalikannya pada `node_timings: [record]`.
   - Node `extraction` yang dibungkus:
     - Menangkap exception tak terduga dengan bersih (tidak crash sebelum retry `15.2`);
     - Menginkremen `extraction_retries` hanya ketika gagal (`ok_count == 0`) agar batas
       `config.MAX_EXTRACTION_RETRIES` tepat 1× retry;
     - Jika `include_comparative_prev=True` pada sektor `bank` dan tahun minimum target `min_y` belum
       memiliki saldo `min_y - 1`, mengekstrak metrik penyebut rata-rata (`total_assets`,
       `total_assets_bank`, `tier1_capital_bank`, `earning_assets`) dari dokumen `source_doc_year=min_y`
       agar ROA/ROE/NIM pada tahun pertama tetap akurat berbasis rata-rata (`11.3`).
3. **Builder & kompilasi graph (`15.1`, `15.3`):**
   - `build_graph(*, extraction_fn=None, analyst_fn=None, market_fn=None, reporting_fn=None, max_extraction_retries=None, on_stage=None, parallel_market=True)`
   - Injeksi fungsi node opsional (`extraction_fn`, dst.) memungkinkan pengujian offline 100%
     deterministik tanpa memanggil API eksternal!
   - Memasang `reporting` dengan `defer=True` pada mode paralel (`parallel_market=True`) agar
     fan-in berjalan tepat 1×.
4. **Instrumentasi CSV & ekspor diagram (`15.4`, `15.5`):**
   - `append_timing_csv(timings, *, csv_path=config.RESULTS / "timing.csv", ...)`
   - `export_graph_diagram(graph, png_path=config.RESULTS / "graph_architecture.png", mmd_path=config.RESULTS / "graph_architecture.mmd")`
5. **API utama & CLI (`15.6`):**
   - `run_analysis(query, ticker, year=None, *, sector=None, recursion_limit=None, log_timing=True, timing_csv=None, include_comparative_prev=True, on_stage=None, compiled_graph=None) -> dict[str, Any]`
   - CLI:
     ```powershell
     python -m src.agents.graph --export-diagram
     python -m src.agents.graph --ticker bbca --year 2025 --query "Analisis kinerja keuangan dan rasio OJK BBCA 2025" --out results/e2e_report_bbca_2025.md
     ```

---

## Langkah 3 — Pemeriksaan Otomatis & Uji Negatif (`scripts/check_graph.py`) · 2–3 jam

Buat `scripts/check_graph.py` dengan mode `--offline` (`0` token LLM, `0` kuota Tavily, `< 2 s`)
dan mode `--live` (ekspor diagram PNG + uji end-to-end penuh BBCA):

- **A. Topologi paralel & fan-in tunggal (`15.1`):**
  - Mock `extraction` (`sleep 0.15 s`) & mock `market` (`sleep 0.15 s`) berjalan paralel → total
    *wall-clock* `< 0.28 s` (terbukti benar-benar paralel, bukan serial `>= 0.30 s`!), dan
    `reporting` dieksekusi **tepat 1×** (berkat `defer=True`) setelah `analyst` dan `market` selesai.
- **B. Logging `timing.csv` & callback `on_stage` (`15.4`, `16.3a`):**
  - Semua 4 node (`extraction`, `analyst`, `market`, `reporting`) + baris `TOTAL_WALL` tertulis
    valid ke file CSV sementara, lengkap dengan timestamp & `duration_s`, dan callback `on_stage`
    terpanggil urut tanpa error.
- **C. Ekspor Mermaid teks & audit bebas hardcode emiten (`15.5`, R10):**
  - `graph.get_graph().draw_mermaid()` menghasilkan sintaks Mermaid valid memuat 4 node + edge
    paralel + edge kondisional;
  - Audit regex **0 kebocoran nama emiten / Catatan** di `src/agents/graph.py`.
- **D. Uji negatif (5 kasus — HARUS tepat):**
  1. **Ekstraksi gagal sekali lalu berhasil pada retry (`15.2`):** mock `extraction` gagal pada
     panggilan ke-1 lalu sukses pada panggilan ke-2 → `extraction` dipanggil tepat **2×**,
     `analyst` tetap berjalan, laporan akhir berstatus `ok`.
  2. **Ekstraksi gagal permanen (`15.2`):** mock `extraction` selalu gagal/kosong → retry tepat
     1× (total 2 panggilan), **`analyst` dipanggil 0×** (dilewati!), `reporting` tetap menghasilkan
     laporan kegagalan jujur tanpa crash.
  3. **Simulasi error Groq `400 tool_use_failed` (`15.2b`):** mock LLM melempar `tool_use_failed`
     pada panggilan pertama → `invoke_with_tool_recovery()` menyisipkan pesan korektif berisi nama
     tool bahasa Inggris (`search_annual_report`, `python_calculator`, `search_market_news`) lalu
     berhasil pada panggilan ke-2.
  4. **Pagar `recursion_limit` (`15.3`):** jalankan graph dengan `recursion_limit=2` pada skenario
     yang memicu retry → benar-benar melempar `GraphRecursionError` (bukti proteksi *infinite loop*).
  5. **Parameter `ticker` kosong (isolasi R9):** `run_analysis(query="...", ticker="")` ditolak
     dengan `ValueError`.
- **E. Uji live end-to-end (`--live`, `15.5` & `15.6`):**
  1. Ekspor diagram graph nyata ke **`results/graph_architecture.png`** dan `results/graph_architecture.mmd`;
  2. Jalankan **`run_analysis()` penuh** untuk 1 query lengkap (mis. **BBCA 2025**, dengan
     `include_comparative_prev=True` untuk rata-rata 2024–2025) dari `START → extraction ∥ market → analyst → reporting → END`;
  3. Verifikasi `report_audit["passed"] == True`, rasio terhitung akurat, sitasi halaman & URL
     lengkap, baris baru tercatat di **`results/timing.csv`**, dan simpan laporan hasil E2E ke
     `results/e2e_report_bbca_2025.md` + ringkasan ke `results/check_graph.json`.

---

## Langkah 4 — Inspeksi Diagram Graph, `timing.csv`, & Laporan End-to-End · ½ jam

1. Periksa visual **`results/graph_architecture.png`** (pastikan terbaca tajam & akurat untuk Bab 4:
   `__start__` bercabang ke `extraction` dan `market`, conditional edge dari `extraction` ke
   `extraction`/`analyst`/`reporting`, lalu `analyst` & `market` bergabung di `reporting` → `__end__`).
2. Periksa **`results/timing.csv`** — bandingkan durasi `extraction + analyst` vs `market` vs
   `TOTAL_WALL` untuk melihat penghematan waktu *wall-clock* dari eksekusi paralel!
3. Baca **`results/e2e_report_bbca_2025.md`** — pastikan seluruh 5 bagian, angka rasio 2025, sitasi
   halaman, dan berita pasar valid dari ujung ke ujung.

---

## Langkah 5 — Catat, Verifikasi Regresi Seluruh Sistem, & Commit ke Branch `dev` · ½ jam

1. Isi **Lembar hasil** di bawah.
2. Centang butir **Gerbang Minggu 15** di bawah dan `15.1`–`15.6` di [ROADMAP.md](file:///c:/TugasAkhir/docs/ROADMAP.md).
3. Jalankan pemeriksaan offline seluruh 4 agent + graph sekaligus — pastikan semuanya **LULUS**:
   ```powershell
   .venv\Scripts\python.exe scripts\check_graph.py --offline
   .venv\Scripts\python.exe scripts\check_reporting.py --offline
   .venv\Scripts\python.exe scripts\check_market.py --offline
   .venv\Scripts\python.exe scripts\check_analyst.py --offline
   .venv\Scripts\python.exe scripts\check_extraction.py --offline
   ```
4. Commit & push ke branch **`dev`** (pastikan `.env` tidak pernah ikut ter-commit).

---

## Dampak ke Minggu 16–20 dan Bab 4

- **Minggu 16 (Bot Telegram & Baseline — GATE 5):**
  - `src/telegram_bot.py` memanggil langsung `run_analysis(..., on_stage=...)` untuk live progress
    edit pesan (`16.3a`), lalu mengirim `telegram_summary` (HTML) + file `report` (`.md`);
  - `src/baseline/single_agent.py` memakai `ALL_AGENT_TOOLS`, `invoke_with_tool_recovery()`, dan
    `append_timing_csv(..., architecture="single_agent")` yang identik agar Skenario 3 adil 100%.
- **Minggu 17–20 (Evaluasi Skenario 1–3):** seluruh skrip evaluasi (`ragas_eval.py`, `ratio_eval.py`,
  `comparison_eval.py`) tinggal memanggil satu titik masuk `run_analysis()`.
- **Bab 4 (Sub-bab 4.4 Implementasi Multi-Agent):** `results/graph_architecture.png` langsung menjadi
  gambar arsitektur resmi LangGraph, dan `results/timing.csv` menjadi data distribusi latensi per node.

---

## Gerbang (kriteria lolos Minggu 15)

- [x] **15.1** `StateGraph(AgentState)` 4 node aktif di `src/agents/graph.py` dengan eksekusi paralel (`extraction → analyst` ∥ `market`) dan fan-in tunggal `reporting (defer=True) → END` (30-11-2026)
- [x] **15.2** Conditional edge retry 1× saat ekstraksi gagal, lalu langsung ke `reporting` (melewati `analyst`) jika tetap gagal (30-11-2026)
- [x] **15.2b** Penanganan error `400 tool_use_failed` dengan pesan korektif daftar nama tool bahasa Inggris (`invoke_with_tool_recovery()` di `src/agents/tools.py`; 30-11-2026)
- [x] **15.3** `recursion_limit` (`config.RECURSION_LIMIT = 25`) diterapkan dan diverifikasi dengan uji negatif `GraphRecursionError` (30-11-2026)
- [x] **15.4** Instrumentasi timestamp masuk/keluar, durasi, & token per node tercatat ke `results/timing.csv` (skema terpadu siap Baseline Single-Agent Minggu 16; 30-11-2026)
- [x] **15.5** Diagram graph ter-ekspor ke `results/graph_architecture.png` (`18.426 B`) dan `results/graph_architecture.mmd` untuk Bab 4 (dicek visual 30-11-2026)
- [x] **15.6** Uji end-to-end live 1 query lengkap dari `START` sampai laporan Markdown valid jadi (`results/e2e_report_bbca_2025.md` & `results/check_graph.json`, `6/6` rasio, `44` sitasi halaman, `5` URL terverifikasi, hemat paralel `9,36 s` / `24,0%`) **LULUS** (30-11-2026)

---

## Kalau ada masalah

| Gejala | Penyebab | Perbaikan |
|---|---|---|
| `InvalidUpdateError: Can receive only one value per step` | Dua node paralel (`extraction` & `market`) menulis ke field `AgentState` yang sama tanpa reducer | Tambahkan reducer `Annotated[list[...], operator.add]` untuk field bersama seperti `node_timings` dan pastikan field lain hanya ditulis oleh satu cabang |
| `reporting` tereksekusi 2 kali pada mode paralel | Node `reporting` tidak diberi `defer=True`, sehingga langsung jalan saat `market` selesai duluan | Gunakan `builder.add_node("reporting", reporting_fn, defer=True)` agar LangGraph menunggu semua cabang hulu selesai sebelum memicu `reporting` |
| `draw_mermaid_png()` gagal karena koneksi / timeout `mermaid.ink` | Lingkungan tanpa internet atau layanan Mermaid Ink sedang sibuk | Simpan selalu `results/graph_architecture.mmd` lebih dulu; jalankan ekspor PNG saat online (`python -m src.agents.graph --export-diagram`) |
| `analyst` masih dipanggil ketika ekstraksi gagal total | Conditional edge lupa memisahkan jalur `ok_count == 0` saat retry habis | Pastikan `route_after_extraction` mengembalikan `"reporting"` (bukan `"analyst"`) saat `ok_count == 0` dan `extraction_retries >= max_retries` |

---

## Lembar hasil — isi sambil jalan

### A. Pemeriksaan otomatis & uji negatif (Langkah 3)

| Item | Hasil |
|---|---|
| `scripts/check_graph.py --offline` (paralelisme + fan-in 1×, `timing.csv`, Mermaid, 5 uji negatif) | **LULUS** (30-11-2026, `0,26 s` — A: paralel `extraction ∥ market` & `reporting` `defer=True` tepat 1×; B: `timing.csv` lengkap 4 node + `TOTAL_WALL` & `on_stage` callback; C: Mermaid valid & 0 kebocoran emiten di `graph.py`; D: 5/5 uji negatif lulus — retry 1× sukses, gagal permanen skip `analyst` 0×, `400 tool_use_failed` pesan korektif tool Inggris, `recursion_limit=2` → `GraphRecursionError`, `ticker=""` → `ValueError`) |
| Regresi 4 agent + graph offline (`check_graph`, `check_reporting`, `check_market`, `check_analyst`, `check_extraction`) | **LULUS** (30-11-2026 — seluruh 5 skrip uji offline lulus 100% tanpa regresi) |

### B. Uji live End-to-End & Ekspor Diagram (Langkah 3–4 — `results/check_graph.json`, `results/timing.csv`)

| Skenario | Waktu `extraction` | Waktu `analyst` | Waktu `market` *(paralel)* | Waktu `reporting` | Total `TOTAL_WALL` | Total Token | Audit Laporan |
|---|---:|---:|---:|---:|---:|---:|---|
| **E2E BBCA 2025** (`run_id`: `ma_20261130_200123_704c70`) | `25,38 s` *(8 LLM call, termasuk pembanding 2024 & load BGE-M3)* | `0,003 s` *(0 LLM call, Python)* | `9,36 s` *(1 LLM call, paralel dengan `extraction`)* | `4,31 s` *(1 LLM call, `defer=True` 1×)* | **`29,70 s`** *(vs `39,05 s` serial → hemat **`9,36 s`** / `24,0%`)* | `60.366` *(10 LLM call)* | **LULUS** (`6/6` rasio, `44` sitasi `hal.`, `5` URL terverifikasi, `0` URL palsu lolos) |

### C. Catatan untuk Bab 4 (Langkah 4)

| Item | Catatan |
|---|---|
| Diagram arsitektur (`results/graph_architecture.png`) | Dicek visual: ukuran `18.426 B`, menampilkan percabangan paralel `__start__ → extraction` & `__start__ → market`, tiga conditional edge dari `extraction` (self-loop retry, `analyst`, dan skip-analyst ke `reporting`), serta fan-in tunggal `reporting (defer = True) → __end__`. |
| Penghematan waktu paralel (`sum_nodes` vs `TOTAL_WALL`) | `extraction` (`20:01:23.352`) dan `market` (`20:01:23.358`) mulai dalam selisih `6 ms`; seluruh durasi `market` (`9,36 s`) tersembunyi penuh di balik `extraction` (`25,38 s`), memangkas *wall-clock* dari `39,05 s` menjadi `29,70 s` (**hemat 24,0%**). |
| Bukti nyata pagar anti-halusinasi saat E2E live | Pada E2E BBCA 2025, LLM sempat memotong segmen `/siaran-pers/` pada 2 URL BCA di narasi Bagian 4; audit `sanitize_and_audit_urls()` otomatis menangkap & menghapus kedua tautan rusak tersebut (`unauthorized_urls_remaining = []`), sementara kelima tautan asli Tavily tetap utuh di Daftar Sumber. |
| Kesiapan integrasi ke Bot Telegram & Baseline (Minggu 16) | Callback `on_stage(node, event, detail)` dan `state["telegram_summary"]` (`2.109` char ≤ `4.096`) terverifikasi aktif; `append_timing_csv()` siap menerima `architecture="single_agent"` dari Baseline Minggu 16. |
