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

    subgraph Agents["3. Sistem Multi-Agent (4 Agent Spesialis)"]
        RRF --> EXT["Agent 1: Extraction Agent<br/>(JSON terstruktur + grounding & normalisasi Python)"]
        EXT --> ANA["Agent 2: Financial Analyst Agent<br/>(PythonAstREPLTool + 6 formula SEOJK & ambang OJK)"]
        WEB["Tavily Search<br/>(Domain umum + domain emiten dinamis)"] --> MKT["Agent 3: Market Observer Agent<br/>(Filter lapis-2 LLM + kunci URL/tanggal)"]
        ANA --> REP["Agent 4: Reporting Agent<br/>(Hibrida 3-lapis: tabel Python + narasi LLM + audit URL)"]
        MKT --> REP
    end

    REP --> OUT["Laporan Markdown (.md)<br/>+ Ringkasan HTML Siap-Telegram"]
```

### Prinsip Perancangan Kunci
- **Anti-Halusinasi Berlapis:** LLM tidak pernah mengonversi satuan angka, menghitung pembagian rasio, atau mengarang tautan URL di kepala. Parsing angka Indonesia (`239.468,855`, spasi `U+202F`), verifikasi *grounding*, perhitungan rasio (`PythonAstREPLTool`), penguncian URL/tanggal Tavily, hingga audit post-generasi seluruhnya dikunci oleh kode Python.
- **Isolasi Lintas Emiten (`ticker` wajib):** Seluruh indeks penyimpanan dan fungsi retrieval mewajibkan parameter `ticker` (terbukti **0/120 kebocoran** antar BBCA ↔ BMRI).
- **Bebas Hardcode Emiten (Disiplin Generalisasi):** Tidak ada nama perusahaan, kode saham, domain emiten, nomor halaman, atau nomor Catatan yang di-hardcode di kode agent maupun prompt. Domain situs resmi emiten (mis. `bca.co.id`, `bankmandiri.co.id`) dideteksi otomatis dari metadata PDF.
- **Kejujuran Data Kosong & Degradasi Mulus:** Metrik `not_found`, rasio `insufficient_data`, atau kegagalan layanan Tavily/LLM tidak menyebabkan crash maupun angka karangan — selalu dilaporkan secara transparan.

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
| **Minggu 15** | Orkestrasi LangGraph (`StateGraph` paralel, conditional retry, timing, diagram) | Berikutnya | *(segera)* |
| **Minggu 16** | Baseline Single-Agent + Bot Telegram (`Local Bot API Server`) — **GATE 5** | Terjadwal | *(segera)* |
| **Minggu 17–20** | Pengujian Skenario 1 (RAGAS), Skenario 2 (MAPE 5× run), Skenario 3 (Multi vs Single) | Terjadwal | [docs/ROADMAP.md](docs/ROADMAP.md) |

---

## Ringkasan Capaian Terverifikasi (Minggu 1–14)

Seluruh angka di bawah berasal dari skrip evaluasi & pemeriksaan otomatis yang tersimpan di folder [`results/`](results/):

| Komponen | Hasil Utama | Bukti Hasil |
| --- | --- | --- |
| **Parsing & Chunking** | `76/76` angka ground truth BBCA tepat di sel & halaman benar; parse dengan saringan **1,75–1,79× lebih cepat**; total **5.638 chunk** terindeks (BBCA + BMRI 2023–2025) dengan **0** potongan tabel tanpa header | `results/parse_timing.json`, `results/check_chunks.json` |
| **Hybrid Retrieval & Isolasi** | **BBCA:** Hit@5 **`13/15 (86,7%)`**, Hit@1 `60%`, MRR@5 `0,702` · **BMRI:** Hit@5 **`8/10 (80,0%)`**, MRR@5 `0,800` · **Kontaminasi BBCA↔BMRI:** **`0/120`** | `results/retrieval_eval.json`, `results/check_contamination.json` |
| **Extraction Agent (GATE 4)** | **BBCA:** **`23/24 (95,8%)`** · **BMRI:** **`21/24 (87,5%)`** (gap generalisasi turun dari `25,0` → `8,33` pp setelah perbaikan generik) | `results/extraction_eval.json` |
| **Financial Analyst Agent** | Lapis 1 (dari GT): **6/6 rasio < 5% MAPE** (BBCA rata-rata `2,25%` [fn9], BMRI `1,60%` [SEOJK]); Lapis 2 (E2E): BBCA **5/6 < 5%** (`3,56%`), BMRI jujur menolak `NIM` (`insufficient_data`); 4/4 uji negatif lolos | `results/analyst_eval.json` |
| **Market Observer Agent** | Domain emiten otomatis (`bca.co.id`, `bankmandiri.co.id`); BBCA **`7 → 5`** item & BMRI **`7 → 5`** item terverifikasi (siaran pers + OJK LSPI TW II 2025); 4/4 uji negatif degradasi mulus lulus | `results/check_market.json` |
| **Reporting Agent** | **BBCA:** `18/18` rasio, `44` sitasi halaman, `5` URL terverifikasi (`6,72 s`) · **BMRI:** `14/18` rasio (jujur pada `NIM` & `ROA 2025`), `33` sitasi halaman, `5` URL (`4,52 s`); **0** URL palsu; 5/5 uji negatif lulus | `results/check_reporting.json`, `results/sample_report_bbca.md`, `results/sample_report_bmri.md` |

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
│   │   ├── state.py               # `AgentState` LangGraph & skema Pydantic seluruh 4 agent
│   │   ├── parse_number.py        # Parser angka Indonesia (`U+202F`, normalisasi juta Rp, grounding check)
│   │   ├── tools.py               # `@tool`: `search_annual_report`, `python_calculator`, `search_market_news`
│   │   ├── extraction.py          # Agent 1 — Extraction Agent + `extraction_node`
│   │   ├── analyst.py             # Agent 2 — Financial Analyst Agent + `analyst_node`
│   │   ├── market.py              # Agent 3 — Market Observer Agent + `market_node`
│   │   └── reporting.py           # Agent 4 — Reporting Agent + `reporting_node` + `format_telegram_summary`
│   └── baseline/                  # Baseline Single-Agent (Minggu 16, pembanding Skenario 3)
├── eval/
│   ├── datasets/                  # Dataset evaluasi terkunci (`ragas_qa.jsonl` 30 pasang, `retrieval_queries*.jsonl`)
│   ├── retrieval_eval.py          # Evaluasi Dense vs Sparse vs Hybrid + RRF
│   ├── extraction_eval.py         # Evaluasi GATE 4 akurasi ekstraksi (BBCA & BMRI)
│   └── ratio_analyst_eval.py      # Evaluasi MAE/MAPE 2 lapis Financial Analyst Agent
├── scripts/                       # Skrip verifikasi otomatis (`check_*.py`) & pembangun ground truth
├── results/                       # Output JSON/CSV hasil eksperimen & contoh laporan Markdown
├── docs/                          # ROADMAP & panduan rinci per minggu (`PANDUAN_MINGGU1.md` – `PANDUAN_MINGGU14.md`)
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
| **LLM Judge (RAGAS)** | `gemini-2.5-flash` + `text-embedding-004` | Sengaja beda penyedia dari model sistem (hindari bias *self-preference*) |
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

Minimal untuk menjalankan seluruh 4 agent:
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

### A. Uji Regresi Offline Seluruh 4 Agent (0 Token LLM, 0 Kuota Tavily)
```powershell
python scripts\check_extraction.py --offline
python scripts\check_analyst.py --offline
python scripts\check_market.py --offline
python scripts\check_reporting.py --offline
```

### B. Menjalankan Agent & Evaluasi Secara Live
```powershell
# 1. Ingest laporan tahunan baru ke pustaka (saring -> parse -> chunk -> embed -> simpan)
python -m src.ingest.pipeline data\raw\bbca_2025.pdf

# 2. Evaluasi Retrieval (Dense vs Sparse vs Hybrid + RRF) & uji kontaminasi lintas bank
python -m eval.retrieval_eval
python scripts\check_contamination.py

# 3. Extraction Agent (smoke test & evaluasi GATE 4)
python scripts\check_extraction.py --live --year 2024
python -m eval.extraction_eval --ticker bbca

# 4. Financial Analyst Agent (smoke test & evaluasi MAE/MAPE 2 lapis)
python scripts\check_analyst.py --live
python -m eval.ratio_analyst_eval --ticker bbca

# 5. Market Observer Agent (CLI & pemeriksaan live BBCA + BMRI)
python -m src.agents.market --ticker bbca --year 2025
python scripts\check_market.py --live

# 6. Reporting Agent (CLI dari hasil tersimpan & pemeriksaan live BBCA + BMRI)
python -m src.agents.reporting --from-results bbca --out results\sample_report_bbca.md
python scripts\check_reporting.py --live
```

---

## Dokumentasi Lengkap

- **Roadmap 24 Minggu & Daftar Risiko (R1–R19):** [docs/ROADMAP.md](docs/ROADMAP.md)
- **Validasi Rasio OJK/SEOJK & Bahan Bimbingan:** [docs/catatan_validasi_rasio.md](docs/catatan_validasi_rasio.md)
- **Panduan Implementasi per Fase:**
  - [Minggu 1](docs/PANDUAN_MINGGU1.md) · [Minggu 2](docs/PANDUAN_MINGGU2.md) · [Minggu 3–4](docs/PANDUAN_MINGGU3.md) · [Minggu 5](docs/PANDUAN_MINGGU5.md) · [Minggu 6](docs/PANDUAN_MINGGU6.md) · [Minggu 7](docs/PANDUAN_MINGGU7.md) · [Minggu 8](docs/PANDUAN_MINGGU8.md) · [Minggu 9–10](docs/PANDUAN_MINGGU9-10.md) · [Minggu 11–12](docs/PANDUAN_MINGGU11-12.md) · [Minggu 13](docs/PANDUAN_MINGGU13.md) · [Minggu 14](docs/PANDUAN_MINGGU14.md)

---

## Aturan Repo & Penafian

- **Branching:** Seluruh pengembangan dan eksperimen dikerjakan pada branch **`dev`**; branch `main` dijaga tetap bersih untuk rilis stabil.
- **Keamanan:** Jangan pernah meng-commit `.env`, API key, atau PDF laporan tahunan mentah ke repositori publik.
- **Penafian:** Seluruh keluaran analisis dari sistem ini disusun untuk tujuan penelitian akademis dan informatif berdasarkan laporan tahunan serta sumber publik terverifikasi, dan **bukan merupakan rekomendasi beli atau jual saham**.
