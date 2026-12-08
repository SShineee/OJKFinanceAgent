# OJKFinanceAgent

**Sistem Agentic AI Berbasis Multi-Agent dan Hybrid RAG untuk Analisis Laporan Keuangan Emiten BEI**

Repositori ini merupakan implementasi Tugas Akhir Program Studi Informatika, Universitas Telkom:
- **Penulis:** Fransiskus Harris Berliandu (NIM `103012330401`)
- **Judul:** *Pengembangan Sistem Agentic AI Berbasis Multi-Agent dan Retrieval Augmented Generation untuk Analisis Laporan Keuangan*
- **Ruang Lingkup:** Sistem menerima laporan tahunan **emiten BEI** (PDF), mengekstrak angka keuangan secara terverifikasi, menghitung rasio keuangan secara deterministik lewat Python, mengambil konteks berita/regulasi OJK–BI terkini, lalu menyusun laporan analisis terstruktur dalam format Markdown (serta ringkasan HTML untuk bot Telegram).
  - **Sektor tervalidasi (diuji MAPE terhadap rasio resmi OJK/SEOJK):** Perbankan konvensional — **BBCA** (emiten pengembangan) dan **BMRI** (emiten uji lintas bank), periode laporan **2023–2025**.
  - **Emiten non-bank:** Tetap didukung menggunakan **profil umum** (`ROA`, `ROE`) dengan label eksplisit ***belum divalidasi***.

---

## Arsitektur Sistem

```mermaid
flowchart LR
    subgraph Ingest["1. Pipeline Ingest PDF (Dinamis per Unggahan)"]
        PDF["PDF Laporan Tahunan"] --> PF["Page Filter<br/>(pypdf, multi-satuan & istilah rasio)"]
        PF --> SUB["Subset PDF + PageMap<br/>(peta halaman asli)"]
        SUB --> DOC["Docling<br/>(TableFormer ACCURATE, GPU)"]
        DOC --> FIX["Fix Tables & HybridChunker<br/>(BGE-M3 <= 1024 tok)"]
        FIX --> CHROMA[("ChromaDB<br/>(Dense cosine)")]
        FIX --> BM25[("BM25Okapi<br/>(Sparse in-memory)")]
    end

    subgraph RAG["2. Hybrid Retrieval (Isolasi Wajib per Ticker & Tahun)"]
        CHROMA --> RRF["RRF Fusion (k=60)<br/>+ Perluasan Istilah Bank"]
        BM25 --> RRF
    end

    subgraph Agents["3. Sistem Multi-Agent — LangGraph Paralel"]
        RRF --> EXT["Agent 1: Extraction Agent<br/>(JSON terstruktur + grounding Python + retry 1x)"]
        EXT --> ANA["Agent 2: Financial Analyst Agent<br/>(PythonAstREPLTool + 6 formula SEOJK & ambang OJK)"]
        WEB["Tavily Search<br/>(Domain umum + domain emiten dinamis)"] --> MKT["Agent 3: Market Observer Agent<br/>(Filter lapis-2 LLM + kunci URL/tanggal)"]
        ANA --> REP["Agent 4: Reporting Agent (defer=True)<br/>(Hibrida 3-lapis: tabel Python + narasi LLM + audit URL)"]
        MKT --> REP
    end

    REP --> OUT["Laporan Markdown (.md)<br/>+ Ringkasan HTML Siap-Telegram"]
```

### Prinsip Perancangan Kunci
- **Anti-Halusinasi Berlapis:** LLM tidak pernah mengonversi satuan angka, menghitung pembagian rasio, atau mengarang tautan URL di kepala. Parsing angka Indonesia (`239.468,855`, spasi `U+202F`), verifikasi *grounding*, perhitungan rasio (`PythonAstREPLTool`), penguncian URL/tanggal Tavily, hingga audit post-generasi seluruhnya dikunci oleh kode Python.
- **Isolasi Lintas Emiten (`ticker` wajib):** Seluruh indeks penyimpanan, fungsi retrieval, dan pintu masuk graph mewajibkan parameter `ticker` (terbukti **0/120 kebocoran** antar BBCA ↔ BMRI).
- **Bebas Hardcode Emiten (Disiplin Generalisasi):** Tidak ada nama perusahaan, kode saham, domain emiten, nomor halaman, atau nomor Catatan yang di-hardcode di kode agent maupun prompt. Domain situs resmi emiten (mis. `bca.co.id`, `bankmandiri.co.id`) dideteksi otomatis dari metadata PDF.
- **Eksekusi Paralel & Degradasi Mulus:** Cabang `extraction → analyst` berjalan paralel dengan `market` dan bertemu tepat 1× di `reporting (defer=True)` (menghemat waktu *wall-clock* sebesar durasi Market Observer). Metrik `not_found`, rasio `insufficient_data`, atau kegagalan layanan Tavily/ekstraksi tidak menyebabkan crash maupun angka karangan.

---

## Status Pengembangan

| Fase | Ruang Lingkup | Status | Dokumen Panduan |
| --- | --- | --- | --- |
| **Minggu 1** | Validasi rasio OJK/SEOJK (GATE 1) & ground truth BBCA 2023–2025 | Selesai *(menunggu finalisasi bimbingan 1.6)* | [docs/PANDUAN_MINGGU1.md](docs/PANDUAN_MINGGU1.md) |
| **Minggu 2** | Environment GPU CUDA, dependensi, & uji tool calling | Selesai | [docs/PANDUAN_MINGGU2.md](docs/PANDUAN_MINGGU2.md) |
| **Minggu 3–4** | Pipeline ingest (Page Filter, Subset+PageMap, Docling, Deteksi Sektor) — **GATE 2** | **LULUS** | [docs/PANDUAN_MINGGU3.md](docs/PANDUAN_MINGGU3.md) |
| **Minggu 5** | Perbaikan sel tabel & `HybridChunker` ber-metadata halaman/satuan | **Selesai** | [docs/PANDUAN_MINGGU5.md](docs/PANDUAN_MINGGU5.md) |
| **Minggu 6** | Indexing Dense (`BAAI/bge-m3` + ChromaDB) & Sparse (`BM25Okapi`) + `add_document()` | **Selesai** | [docs/PANDUAN_MINGGU6.md](docs/PANDUAN_MINGGU6.md) |
| **Minggu 7** | Hybrid Search + RRF + perluasan istilah perbankan — **GATE 3** | **LULUS** | [docs/PANDUAN_MINGGU7.md](docs/PANDUAN_MINGGU7.md) |
| **Minggu 8** | Ingest bank uji **BMRI**, uji kontaminasi, GT BMRI, & 30 Q&A RAGAS — **GATE 8** | **LULUS** | [docs/PANDUAN_MINGGU8.md](docs/PANDUAN_MINGGU8.md) |
| **Minggu 9–10** | **Agent 1 — Extraction Agent** generik + evaluasi BBCA & BMRI — **GATE 4** | **LULUS** | [docs/PANDUAN_MINGGU9-10.md](docs/PANDUAN_MINGGU9-10.md) |
| **Minggu 11–12** | **Agent 2 — Financial Analyst Agent** (`PythonAstREPLTool`, SEOJK, ambang OJK) | **Selesai** | [docs/PANDUAN_MINGGU11-12.md](docs/PANDUAN_MINGGU11-12.md) |
| **Minggu 13** | **Agent 3 — Market Observer Agent** (Tavily dinamis + filter lapis-2 + degradasi mulus) | **Selesai** | [docs/PANDUAN_MINGGU13.md](docs/PANDUAN_MINGGU13.md) |
| **Minggu 14** | **Agent 4 — Reporting Agent** (Markdown 5 bagian + audit URL + ringkasan Telegram) | **Selesai** | [docs/PANDUAN_MINGGU14.md](docs/PANDUAN_MINGGU14.md) |
| **Minggu 15** | **Orkestrasi LangGraph** (`StateGraph` paralel, conditional retry, timing, diagram Bab 4, E2E) | **Selesai** | [docs/PANDUAN_MINGGU15.md](docs/PANDUAN_MINGGU15.md) |
| **Minggu 16** | **Baseline Single-Agent + Bot Telegram** (`Local Bot API Server`) — **GATE 5** | **LULUS (Feature Freeze)** | [docs/PANDUAN_MINGGU16.md](docs/PANDUAN_MINGGU16.md) |
| **Minggu 17–18** | **Pengujian Skenario 1: Evaluasi RAGAS** (30 Q&A, judge Google beda penyedia, analisis error, grafik) | **Selesai** | [docs/PANDUAN_MINGGU17-18.md](docs/PANDUAN_MINGGU17-18.md) |
| **Minggu 19** | **Pengujian Skenario 2: Akurasi Rasio (MAPE)** (6 rasio × 3 tahun × 5 run BBCA & BMRI, analisis error) | **Selesai** | [docs/PANDUAN_MINGGU19.md](docs/PANDUAN_MINGGU19.md) |
| **Minggu 20** | **Pengujian Skenario 3: Multi-Agent vs Single-Agent** (60 run + *Blind LLM-as-a-Judge* 2 model × 2 tukar posisi) | **Selesai (Bulan 5 Tuntas)** | [docs/PANDUAN_MINGGU20.md](docs/PANDUAN_MINGGU20.md) |

---

## Ringkasan Capaian Terverifikasi (Minggu 1–20)

Seluruh angka di bawah berasal dari skrip evaluasi & pemeriksaan otomatis yang tersimpan di folder [`results/`](results/):

| Komponen | Hasil Utama | Bukti Hasil |
| --- | --- | --- |
| **Parsing & Chunking** | `76/76` angka ground truth BBCA tepat di sel & halaman benar; parse dengan saringan **1,75–1,79× lebih cepat**; total **5.638 chunk** terindeks (BBCA + BMRI 2023–2025) dengan **0** potongan tabel tanpa header | `results/parse_timing.json`, `results/check_chunks.json` |
| **Hybrid Retrieval & Isolasi** | **BBCA:** Hit@5 **`13/15 (86,7%)`**, Hit@1 `60%`, MRR@5 `0,702` · **BMRI:** Hit@5 **`8/10 (80,0%)`**, MRR@5 `0,800` · **Kontaminasi BBCA↔BMRI:** **`0/120`** | `results/retrieval_eval.json`, `results/check_contamination.json` |
| **Extraction Agent (GATE 4)** | **BBCA:** **`23/24 (95,8%)`** · **BMRI:** **`21/24 (87,5%)`** (gap generalisasi turun dari `25,0` → `8,33` pp setelah perbaikan generik) | `results/extraction_eval.json` |
| **Financial Analyst Agent** | Lapis 1 (dari GT): **6/6 rasio < 5% MAPE** (BBCA rata-rata `2,25%` [fn9], BMRI `1,60%` [SEOJK]); Lapis 2 (E2E): BBCA **5/6 < 5%** (`3,56%`), BMRI jujur menolak `NIM` (`insufficient_data`); 4/4 uji negatif lolos | `results/analyst_eval.json` |
| **Market Observer Agent** | Domain emiten otomatis (`bca.co.id`, `bankmandiri.co.id`); BBCA **`7 → 5`** item & BMRI **`7 → 5`** item terverifikasi (siaran pers + OJK LSPI TW II 2025); 4/4 uji negatif degradasi mulus lulus | `results/check_market.json` |
| **Reporting Agent** | **BBCA:** `18/18` rasio, `44` sitasi halaman, `5` URL terverifikasi (`6,72 s`) · **BMRI:** `14/18` rasio (jujur pada `NIM` & `ROA 2025`), `33` sitasi halaman, `5` URL (`4,52 s`); **0** URL palsu; 5/5 uji negatif lulus | `results/check_reporting.json`, `results/sample_report_bbca.md`, `results/sample_report_bmri.md` |
| **Orkestrasi LangGraph (E2E)** | Uji live penuh **BBCA 2025**: **`6/6` rasio**, `44` sitasi hal., `5` URL, *wall-clock* **`29,70 s`** vs `39,05 s` serial (**hemat paralel `9,36 s` / `24,0%`**); diagram PNG resmi ter-ekspor; 5/5 uji negatif lolos | `results/graph_architecture.png`, `results/timing.csv`, `results/e2e_report_bbca_2025.md`, `results/check_graph.json` |
| **Baseline Single-Agent & Bot Telegram (GATE 5)** | Baseline BBCA 2025: `48,13 s`, `9` panggilan, `62.508` tok (Multi-Agent **38,3% lebih cepat**); Bot Telegram + Docker Local Bot API (`R18`) lulus uji live BBCA `2023–2025`, bank baru **BJBR 2025**, & bank syariah **BRIS 2025** | `results/baseline_report_bbca_2025.md`, `results/check_baseline.json`, `results/sample_chart_bbca_2023_2025.png`, `results/timing.csv` |
| **Skenario 1: Evaluasi RAGAS (`n=30`, `0` `NaN`)** | Judge Google (`gemini-3.5-flash-lite` + `models/gemini-embedding-001`): **Faithfulness `0,8453`** ✅ (BBCA `0,8541` vs BMRI `0,8276`), **Answer Relevancy `0,8380`** ✅ (`0,8669` tanpa outlier `qa20`), **Context Recall `0,6833`** (`kontekstual 0,8750` ✅), **Context Precision `0,3250`** | `results/ragas_scores.csv`, `results/ragas_summary.json`, `results/ragas_error_analysis.md`, `results/ragas_chart.png`, `results/ragas_breakdown_chart.png` |
| **Skenario 2: Akurasi Rasio MAPE (5× Run)** | **BBCA (Dev):** `5/6` <5% SEOJK (`5,34%`; sensitivitas fn.9 **`6/6` <5%**, **`1,66%`**, `RunStd ≤ 0,50%`) · **BMRI (Uji):** L1 GT **`6/6` <5% (`1,60%`)**; L2 E2E `1/6` <5% (`CAR 0,01%` eksak, `NPL/LDR 2024–25 <1,2%`, `NIM` jujur `N/A`, avg `24,10%` akibat `16× HTTP 400` skema & error 2023) | `results/ratio_runs.jsonl`, `results/ratio_eval_summary.json`, `results/ratio_eval_tables.md`, `results/ratio_error_analysis.md`, `results/ratio_mape_chart.png`, `results/ratio_stability_chart.png` |
| **Skenario 3: Multi-Agent vs Single-Agent (`60` run + `40` *Blind Judge*)** | **Reliabilitas:** **`100%` (`30/30 ok`)** vs `63,3%` (`9× failed_tool_use`, `2× max_steps`) · **Token:** MA **`96.638`** vs SA `131.690` (**`−26,6%`**; BMRI **`−39,3%`**) · **Waktu:** `98,57 s` (hemat paralel `33,22 s`; BMRI **`−15,9%` lebih cepat**) vs `84,91 s` · **Rasio/Sitasi/URL:** `5,60/6`, `40,27`, `4,80` vs `2,93/6`, `8,63`, `0,20` · **Kualitas *Blind*** (`gemini-3.5-flash-lite` + `gemini-3.1-flash-lite` × 2 swap, Ground Truth): **`4,33 ± 0,66`** vs **`2,76 ± 1,00`** (**`+1,58`**; $\kappa_w$ 4-pass `0,7974`, antar-model `0,8725`) | `results/comparison.csv`, `results/comparison_summary.json`, `results/comparison_analysis.md`, `results/comparison_auto_chart.png`, `results/comparison_quality_chart.png`, `results/blind_eval/llm_judge_audit.json` |

---

## Struktur Repositori

```text
OJKFinanceAgent/
├── src/
│   ├── config.py                  # Konfigurasi terpusat (model, path, parameter, get_llm/get_judge)
│   ├── ratio_profiles.py          # Profil sektor (`bank` tervalidasi & `general` belum divalidasi), formula, ambang OJK
│   ├── ingest/
│   │   ├── page_filter.py         # Penyaringan halaman cepat berbasis pypdf (multi-satuan & istilah rasio ID/EN)
│   │   ├── subset_pdf.py          # Pembuatan PDF potongan + PageMap (pemetaan ke nomor halaman asli)
│   │   ├── parse_pdf.py           # Parsing PDF lewat Docling (TableFormer ACCURATE, cache SHA-256)
│   │   ├── fix_tables.py          # Perbaikan sel gabungan & eksklusi tabel tanpa label (Pilar 3)
│   │   ├── chunk.py               # HybridChunker (tokenizer BGE-M3 <= 1024 tok) + metadata halaman & satuan
│   │   ├── detect_metadata.py     # Deteksi deterministik emiten, kode saham, tahun, satuan, sektor, & domain situs resmi
│   │   └── pipeline.py            # API terpadu `add_document()` untuk unggahan laporan baru
│   ├── retrieval/
│   │   ├── embed.py               # Wrapper BGE-M3 fp16 lokal (GPU)
│   │   ├── index.py               # ChromaDB persistent (cosine, idempoten per index_key)
│   │   ├── sparse.py              # BM25Okapi per dokumen di memori
│   │   ├── glossary.py            # Perluasan istilah perbankan (CKPN, KPMM, ATMR, DPK, dst.)
│   │   └── hybrid.py              # API tunggal `hybrid_retrieve()` (Dense + Sparse + RRF, wajib `ticker`)
│   ├── agents/
│   │   ├── state.py               # `AgentState` LangGraph (termasuk reducer `node_timings`) & skema Pydantic 4 agent
│   │   ├── parse_number.py        # Parser angka Indonesia (`U+202F`, normalisasi juta Rp, grounding check)
│   │   ├── tools.py               # `@tool` Inggris + `invoke_with_tool_recovery()` (penanganan 400/502 `tool_use_failed`)
│   │   ├── extraction.py          # Agent 1 — Extraction Agent + `extraction_node`
│   │   ├── analyst.py             # Agent 2 — Financial Analyst Agent + `analyst_node`
│   │   ├── market.py              # Agent 3 — Market Observer Agent + `market_node`
│   │   ├── reporting.py           # Agent 4 — Reporting Agent + `reporting_node` + `format_telegram_summary`
│   │   └── graph.py               # Orkestrator `StateGraph` paralel, retry kondisional, `timing.csv`, ekspor diagram
│   ├── baseline/
│   │   └── single_agent.py        # Baseline Single-Agent terkontrol (pembanding Skenario 3)
│   ├── charts.py                  # Grafik rasio keuangan `matplotlib` headless (ambang OJK & R17)
│   └── telegram_bot.py            # Antarmuka Bot Telegram (polling, allowlist R19, unggah PDF, Local API R18)
├── docker-compose.telegram.yml    # Local Bot API Server Docker (menghapus batas unduh 20 MB, R18)
├── eval/
│   ├── datasets/                  # Dataset evaluasi terkunci (`ragas_qa.jsonl` 30 pasang, `comparison_queries.jsonl` 10 query, `retrieval_queries*.jsonl`)
│   ├── retrieval_eval.py          # Evaluasi Dense vs Sparse vs Hybrid + RRF
│   ├── extraction_eval.py         # Evaluasi GATE 4 akurasi ekstraksi (BBCA & BMRI)
│   ├── ratio_analyst_eval.py      # Evaluasi MAE/MAPE 2 lapis Financial Analyst Agent (Minggu 11–12)
│   ├── ragas_eval.py              # Skenario 1: Evaluator RAGAS 30 Q&A (3-tahap resumable + grafik Bab 4)
│   ├── ratio_eval.py              # Skenario 2: Evaluator MAPE 6 rasio × 3 tahun × 5 run (BBCA & BMRI terpisah)
│   ├── comparison_eval.py         # Skenario 3: Perbandingan 60 run Multi-Agent vs Single-Agent, paket blind, Kappa, & grafik Bab 4.7
│   └── blind_llm_judge.py         # Skenario 3: Automated Blind LLM-as-a-Judge (2 model Gemini × 2 tukar posisi + Ground Truth)
├── scripts/                       # Skrip verifikasi otomatis (`check_*.py`) & pembangun ground truth
├── results/                       # Output JSON/CSV hasil eksperimen, grafik Bab 4, analisis error, & laporan Markdown
├── docs/                          # ROADMAP & panduan rinci per minggu (`PANDUAN_MINGGU1.md` – `PANDUAN_MINGGU20.md`)
├── .env.example                   # Template variabel lingkungan (API key & konfigurasi bot)
├── requirements.in                # Daftar paket utama proyek
└── requirements.txt               # Versi paket terkunci (`uv pip freeze`)
```

> **Catatan:** File mentah berukuran besar (`data/raw/*.pdf`, `data/markdown/`, `data/chunks/`, `chroma_db/`) dan rahasia (`.env`) sengaja dikecualikan melalui `.gitignore`.

---

## Stack Teknologi

| Komponen | Teknologi / Versi | Keterangan |
| --- | --- | --- |
| **Runtime & Hardware** | Python `3.12.13` · PyTorch `2.14.1+cu126` | Diuji di Windows 11 + NVIDIA RTX 3060 6 GB |
| **LLM Utama (Sistem)** | `openai/gpt-oss-120b` (`temperature=0.0`) | Open-weight (Apache 2.0), mendukung **OpenRouter** (prabayar) & **Groq** |
| **LLM Judge (RAGAS)** | `gemini-3.5-flash-lite` + `models/gemini-embedding-001` | Google AI Studio langsung; beda penyedia dari model sistem (penerus `gemini-2.5-flash` & `text-embedding-004` yang `404`) |
| **PDF Parsing** | `docling==2.142.1` + `pypdf` | TableFormer `ACCURATE`, `do_ocr=False` untuk PDF berbasis teks |
| **Embedding & Retrieval** | `BAAI/bge-m3` (fp16, dim 1024) · `chromadb` · `rank-bm25` | Hybrid Search + Reciprocal Rank Fusion (`k=60`) |
| **Orkestrasi & Tools** | `langgraph==1.2.17` · `langchain` · `PythonAstREPLTool` · `tavily-python==0.8.5` | Nama seluruh `@tool` berbahasa Inggris (mencegah `tool_use_failed`) |
| **Evaluasi & Antarmuka** | `ragas==0.4.3` (`langchain-community==0.4.1`) · `python-telegram-bot` | Bot Telegram + Local Bot API Server Docker (untuk PDF > 20 MB) |

---

## Instalasi & Pengaturan (Windows / PowerShell)

### 1. Buat Virtual Environment & Pasang Dependensi
> **Penting:** Pasang PyTorch ber-CUDA **lebih dulu dan terpisah** sebelum paket lain agar `pip`/`uv` tidak mengambil versi CPU.

```powershell
# 1. Buat venv Python 3.12
uv venv --python 3.12.13 .venv
.venv\Scripts\Activate.ps1

# 2. Pasang PyTorch CUDA 12.6 terlebih dahulu
uv pip install torch --index-url https://download.pytorch.org/whl/cu126

# 3. Pasang paket proyek (opsi A: reproduksi persis dari lockfile; opsi B: dari requirements.in)
uv pip install -r requirements.txt
# atau: uv pip install -r requirements.in && uv pip install langchain-openai
```

### 2. Siapkan Variabel Lingkungan (`.env`)
Salin template `.env.example` menjadi `.env`, lalu isi API key yang diperlukan:

```powershell
Copy-Item .env.example .env
```

Minimal untuk menjalankan seluruh 4 agent & orkestrasi LangGraph:
- `OPENROUTER_API_KEY` *(disarankan — prabayar, bebas batas 8K TPM/200K TPD)* **atau** `GROQ_API_KEY`
- `TAVILY_API_KEY` *(untuk Market Observer Agent; gratis 1.000 request/bulan di https://tavily.com)*
- `GOOGLE_API_KEY` *(mulai Minggu 17 untuk evaluasi RAGAS)*
- `TELEGRAM_BOT_TOKEN`, `TELEGRAM_ALLOWED_USERS`, `TELEGRAM_API_ID`, `TELEGRAM_API_HASH` *(mulai Minggu 16 untuk bot Telegram)*

### 3. Verifikasi Environment
```powershell
python -m src.config
python scripts\check_environment.py
```

---

## Cara Menjalankan & Reproduksi Pengujian

### A. Uji Regresi Offline Seluruh 4 Agent + Orkestrator (0 Token LLM, 0 Kuota Tavily)
```powershell
python scripts\check_extraction.py --offline
python scripts\check_analyst.py --offline
python scripts\check_market.py --offline
python scripts\check_reporting.py --offline
python scripts\check_graph.py --offline
python scripts\check_baseline.py --offline
python scripts\check_telegram_bot.py --offline
python scripts\check_ragas_eval.py --offline
python scripts\check_ratio_eval.py --offline
```

### B. Menjalankan Sistem End-to-End & Evaluasi Secara Live
```powershell
# 1. Ingest laporan tahunan baru ke pustaka (saring -> parse -> chunk -> embed -> simpan)
python -m src.ingest.pipeline data\raw\bbca_2025.pdf

# 2. Jalankan analisis end-to-end Multi-Agent LangGraph (paralel) & ekspor diagram arsitektur
python -m src.agents.graph --export-diagram
python -m src.agents.graph --ticker bbca --year 2025 --out results\e2e_report_bbca_2025.md
python scripts\check_graph.py --live

# 3. Evaluasi Retrieval (Dense vs Sparse vs Hybrid + RRF) & uji kontaminasi lintas bank
python -m eval.retrieval_eval
python scripts\check_contamination.py

# 4. Evaluasi per agent (GATE 4 Ekstraksi, MAE/MAPE Rasio, Market Observer, Reporting)
python -m eval.extraction_eval --ticker bbca
python -m eval.ratio_analyst_eval --ticker bbca
python scripts\check_market.py --live
python scripts\check_reporting.py --live

# 5. Evaluasi Skenario 1: RAGAS 30 Q&A (judge Google beda penyedia, resumable)
python -m eval.ragas_eval --check-judge
python -m eval.ragas_eval --collect
python -m eval.ragas_eval --score --delay 2.5
python -m eval.ragas_eval --report

# 6. Evaluasi Skenario 2: Akurasi Rasio MAPE 5x Run (BBCA & BMRI terpisah, resumable)
python -m eval.ratio_eval --run --all --runs 5 --delay 0.5
python -m eval.ratio_eval --report

# 7. Evaluasi Skenario 3: Multi-Agent vs Single-Agent (60 run + Blind LLM-as-a-Judge 2x tukar posisi)
python scripts\check_comparison_eval.py --offline
python -m eval.comparison_eval --run --runs 3
python -m eval.comparison_eval --prepare-blind
python -m eval.blind_llm_judge --run
python -m eval.comparison_eval --report
```

---

## Dokumentasi Lengkap

- **Roadmap 24 Minggu & Daftar Risiko (R1–R19):** [docs/ROADMAP.md](docs/ROADMAP.md)
- **Validasi Rasio OJK/SEOJK & Bahan Bimbingan:** [docs/catatan_validasi_rasio.md](docs/catatan_validasi_rasio.md)
- **Panduan Implementasi per Fase:**
  - [Minggu 1](docs/PANDUAN_MINGGU1.md) · [Minggu 2](docs/PANDUAN_MINGGU2.md) · [Minggu 3–4](docs/PANDUAN_MINGGU3.md) · [Minggu 5](docs/PANDUAN_MINGGU5.md) · [Minggu 6](docs/PANDUAN_MINGGU6.md) · [Minggu 7](docs/PANDUAN_MINGGU7.md) · [Minggu 8](docs/PANDUAN_MINGGU8.md) · [Minggu 9–10](docs/PANDUAN_MINGGU9-10.md) · [Minggu 11–12](docs/PANDUAN_MINGGU11-12.md) · [Minggu 13](docs/PANDUAN_MINGGU13.md) · [Minggu 14](docs/PANDUAN_MINGGU14.md) · [Minggu 15](docs/PANDUAN_MINGGU15.md) · [Minggu 16](docs/PANDUAN_MINGGU16.md) · [Minggu 17–18](docs/PANDUAN_MINGGU17-18.md) · [Minggu 19](docs/PANDUAN_MINGGU19.md) · [Minggu 20](docs/PANDUAN_MINGGU20.md)

---

## Aturan Repo & Penafian

- **Branching:** Seluruh pengembangan dan eksperimen dikerjakan pada branch **`dev`**; branch `main` dijaga tetap bersih untuk rilis stabil.
- **Keamanan:** Jangan pernah meng-commit `.env`, API key, atau PDF laporan tahunan mentah ke repositori publik.
- **Penafian:** Seluruh keluaran analisis dari sistem ini disusun untuk tujuan penelitian akademis dan informatif berdasarkan laporan tahunan serta sumber publik terverifikasi, dan **bukan merupakan rekomendasi beli atau jual saham**.
