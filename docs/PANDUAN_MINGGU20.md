# Panduan Rinci Minggu 20 — Skenario 3: Perbandingan Multi-Agent vs Single-Agent

Memasuki **Skenario 3 (tahap akhir Bulan 5 — Pengujian)** setelah **Skenario 1 (RAGAS, Minggu 17–18)**
dan **Skenario 2 (MAPE 5× run, Minggu 19)** selesai. Minggu 20 membandingkan sistem utama
**Multi-Agent LangGraph** (`src/agents/graph.py`) melawan **Baseline Single-Agent ReAct**
(`src/baseline/single_agent.py`) pada **10 query identik** × **3 run independen** (`60` eksekusi
*end-to-end*), mencakup **metrik otomatis** (waktu, token termasuk penalaran, panggilan LLM,
rasio terhitung, sitasi) dan **penilaian kualitas *blind*** oleh **2–3 penilai independen** berbasis
rubrik 4 dimensi skala 1–5.

> **Target kelulusan Minggu 20 (`20.1`–`20.7`):**
> 1. **`eval/datasets/comparison_queries.jsonl`** berisi **10 query identik terkunci** campuran
>    4 kategori (`faktual`, `analisis_rasio`, `komparatif`, `komprehensif`) lintas **BBCA** &
>    **BMRI** (`20.1`);
> 2. **`eval/comparison_eval.py`** menjalankan seluruh **10 query × 2 arsitektur × 3 run = 60 run**
>    dengan `reasoning_effort` identik (`"medium"`), menyimpan seluruh keluaran + telemetri secara
>    *resumable* di **`results/comparison_runs.jsonl`** dan `results/timing.csv` (`20.2`);
> 3. Metrik otomatis terukur lengkap dan dilaporkan berdampingan (waktu eksekusi `s`, total token
>    termasuk penalaran, jumlah panggilan LLM, rasio berhasil dihitung, sitasi halaman PDF & URL
>    terverifikasi, kelengkapan 5 bagian Markdown) di **`results/comparison_summary.json`** dan
>    **`results/comparison_auto_chart.png`** (`20.3`);
> 4. **Rubrik kualitas 4 dimensi (skala 1–5)** tersedia resmi (`20.4`) bersama paket **evaluasi
>    *blind*** anonim (`Sistem A` vs `Sistem B` acak) di **`results/blind_eval/`** siap dibagikan
>    ke **2–3 penilai independen** (`20.5`);
> 5. Skor dari penilai *blind* digabungkan otomatis untuk menghitung **kesepakatan antar-penilai**
>    (*Quadratic Weighted Cohen's Kappa* `κ_w`, persentase kesepakatan `±1`, serta `mean ± std` per
>    dimensi) dan dirender ke **`results/comparison_quality_chart.png`** (`20.6`);
> 6. Seluruh tabel perbandingan otomatis + kualitas tersimpan rapi di **`results/comparison.csv`**
>    dan analisis pembahasannya siap dimasukkan ke **Sub-bab 4.7** (`20.7`).

Perkiraan kerja: **4–7 hari** (Hari 1: Langkah 0–2 bangun dataset 10 query, `eval/comparison_eval.py`,
& `scripts/check_comparison_eval.py --offline`; Hari 2: Langkah 3 eksekusi 60 run live ≈ 35–55 menit
+ bangun metrik otomatis & paket *blind*; Hari 3–5: Langkah 4 distribusi paket *blind* ke 2–3 penilai
independen; Hari 6: Langkah 5 hitung κ antar-penilai, analisis Sub-bab 4.7, commit & push ke `dev`).

> **Catatan Metodologis (Kebal Kritik Sidang):**
> Proposal hal. 21 semula menyebut evaluasi kualitatif oleh penguji — itu rawan kritik *researcher
> bias*. Dengan **rubrik terstruktur 4 dimensi + paket *blind* teracak + 2–3 penilai manusia
> independen + Cohen's Kappa**, klaim kualitas menjadi sah secara ilmiah. **Jangan pernah**
> memalsukan atau mengisi skor penilai *blind* sendiri maupun memakai LLM sebagai pengganti penilai
> manusia!

---

## Status gerbang & titik awal

- **GATE 5 (FEATURE FREEZE) TETAP AKTIF (sejak 30-11-2026):** Jangan memodifikasi logika/prompt
  pada `src/agents/*` maupun `src/baseline/single_agent.py`.
- **Baseline Single-Agent (`src/baseline/single_agent.py`) & Multi-Agent (`src/agents/graph.py`) sudah lulus uji live (Minggu 15–16):**
  - Uji awal 1 query BBCA 2025: Multi-Agent **`29,70 s`** (`60.366` tok, `6/6` rasio, `44` sitasi hal., `5` URL, hemat paralel `9,36 s`) vs Single-Agent **`48,13 s`** (`62.508` tok, `9` panggilan LLM, `6/6` rasio, `38` sitasi hal., `3` URL) — Multi-Agent **38,3% lebih cepat** pada uji awal.
  - Di Minggu 20, klaim ini diuji secara **sistematis** pada **10 query × 3 run = 60 run** lintas BBCA & BMRI dan lintas 4 kategori query!

---

## Keputusan rancangan Minggu 20

### Keputusan 20.A — Komposisi 10 Query Identik Terkunci (`eval/datasets/comparison_queries.jsonl`, `20.1`)

Dataset `comparison_queries.jsonl` disusun seimbang lintas **4 kategori** (sesuai ROADMAP `20.1`)
dan **2 bank** (**6 BBCA** pengembangan + **4 BMRI** uji lintas bank — proporsi `60:40` konsisten
dengan dataset RAGAS 30 Q&A):

| ID | Ticker | Tahun | Kategori | Pertanyaan Uji Identik |
| --- | :---: | :---: | --- | --- |
| `cmp01` | `bbca` | `2024` | `faktual` | Berapa laba bersih, total aset, dan dana pihak ketiga (DPK) konsolidasian BCA tahun 2024 beserta posisi rasio utamanya? |
| `cmp02` | `bmri` | `2025` | `faktual` | Berapa total aset, pendapatan bunga dan syariah neto, serta laba tahun berjalan Bank Mandiri tahun 2025? |
| `cmp03` | `bbca` | `2025` | `analisis_rasio` | Analisis seluruh rasio keuangan utama perbankan (CAR, ROA, ROE, NIM, NPL, LDR) BCA tahun 2025 berdasarkan ambang batas OJK. |
| `cmp04` | `bbca` | `2024` | `analisis_rasio` | Hitung dan evaluasi rasio permodalan (CAR), profitabilitas (ROA, ROE, NIM), kualitas aset (NPL), dan likuiditas (LDR) BCA tahun 2024. |
| `cmp05` | `bmri` | `2025` | `analisis_rasio` | Hitung dan analisis enam rasio prudensial OJK (CAR, ROA, ROE, NIM, NPL, LDR) Bank Mandiri tahun 2025 beserta status pemenuhan standarnya. |
| `cmp06` | `bbca` | `2023,2024,2025` | `komparatif` | Bandingkan tren kinerja keuangan dan enam rasio prudensial OJK BCA selama periode 2023–2025. |
| `cmp07` | `bmri` | `2023,2024,2025` | `komparatif` | Bagaimana perkembangan rasio CAR, ROA, ROE, NIM, NPL, dan LDR Bank Mandiri sepanjang periode 2023–2025? |
| `cmp08` | `bbca` | `2025` | `komprehensif` | Lakukan analisis keuangan komprehensif BCA tahun 2025 yang mencakup rasio prudensial OJK, perkembangan bisnis, dan konteks berita atau regulasi OJK/BI terkini. |
| `cmp09` | `bmri` | `2024,2025` | `komprehensif` | Susun laporan analisis menyeluruh Bank Mandiri periode 2024–2025 meliputi evaluasi rasio OJK, tren antar tahun, serta sentimen pasar dan regulasi OJK/BI terkini. |
| `cmp10` | `bbca` | `2023,2024,2025` | `komprehensif` | Evaluasi secara komprehensif fundamental BCA periode 2023–2025 dari sisi permodalan, profitabilitas, kualitas aset, likuiditas, dan dinamika regulasi OJK/BI. |

### Keputusan 20.B — Kesetaraan Ketat `reasoning_effort` & Variabel Terkontrol (`20.2`, `20.3`)

Temuan audit kode `src/agents/extraction.py:636` vs `src/baseline/single_agent.py:218`:
- `single_agent.py` memakai `config.REASONING_EFFORT` (`"medium"`), sedangkan secara bawaan
  `extraction.py` memakai `config.REASONING_EFFORT_EXTRACTION` (`"low"`).
- **Wajib sesuai ROADMAP `20.3`:** *"sebutkan `reasoning_effort` yang dipakai (harus sama di kedua
  sistem)"*.
- Oleh karena itu, **di dalam harness `eval/comparison_eval.py`** (tanpa mengubah kode `src/` agar
  GATE 5 Feature Freeze utuh!), gunakan *context manager* sementara yang menyamakan
  `config.REASONING_EFFORT = "medium"` **dan** `config.REASONING_EFFORT_EXTRACTION = "medium"`
  selama seluruh 60 run perbandingan! Dengan begitu, setiap perbedaan waktu dan token benar-benar
  berasal dari **arsitektur** (paralelisasi + pembagian konteks per agen spesialis vs 1 prompt
  ReAct gemuk), bukan dari perbedaan tingkat penalaran!

### Keputusan 20.C — Definisi Metrik Otomatis yang Adil & Setara (`20.3`)

Karena struktur keluaran internal Multi-Agent (`report_audit`) dan Single-Agent (`metrics_auto`)
sedikit berbeda, `eval/comparison_eval.py` menerapkan **fungsi ukur teks akhir yang SAMA PERSIS**
pada laporan Markdown kedua sistem (selain mencatat metrik audit internal masing-masing):

| Metrik Otomatis | Definisi Seragam pada Kedua Sistem | Catatan |
| --- | --- | --- |
| **`wall_seconds`** | Waktu *wall-clock* total dari pemanggilan hingga laporan Markdown selesai (`s`) | Multi-Agent juga mencatat `sum_node_seconds` & `parallel_saved_seconds` |
| **`total_tokens`** | Total token input + output **termasuk token penalaran** seluruh panggilan LLM | Wajib dilaporkan berdampingan dengan `wall_seconds` (`20.3`) |
| **`llm_calls`** | Jumlah total pemanggilan API LLM (termasuk retry `tool_use_failed`) | Membedakan biaya orkestrasi multi-agen vs loop ReAct |
| **`ratios_reported_distinct`** | Jumlah jenis rasio unik (`0–6`: `CAR`, `ROA`, `ROE`, `NIM`, `NPL`, `LDR`) yang benar-benar tercetak dengan nilai `%` di laporan | Diukur dengan regex seragam pada Markdown akhir + dicatat pula `ratios_ok_total` internal Multi-Agent |
| **`page_citation_count`** | Jumlah sitasi halaman eksplisit (`hal. X` / `halaman X`) pada laporan Markdown | Mengukur keterlacakan (*traceability*) ke PDF asli |
| **`verified_url_count`** | Jumlah URL unik (`https://...`) pada laporan Markdown | Plus cek apakah seluruh URL valid (tidak terpotong/palsu) |
| **`all_sections_present`** | Boolean apakah ke-5 bagian wajib Markdown (Ringkasan, Rasio, Tren, Pasar, Kesimpulan) lengkap | Mengukur konsistensi struktur laporan |
| **`tool_calls_count`** & **`status`** | Jumlah pemanggilan tool & status akhir (`ok`, `max_steps_reached`, `audit_failed`, dll.) | Mendeteksi degradasi Single-Agent saat `max_steps=12` tercapai |

### Keputusan 20.D — Arsitektur 3-Tahap Resumable (`--run` → `--prepare-blind` → `--report`)

1. **Tahap 1 (`--run`):** Jalankan 10 query × 2 arsitektur × 3 run = **60 run** secara *resumable*
   ke **`results/comparison_runs.jsonl`** (kunci `{query_id}_{arch}_r{run_id}`; guard menolak
   menyimpan run gagal `0` token). Mendukung filter `--ids cmp01 cmp02` agar bisa dicicil per
   batch bila perlu.
   - *Estimasi total 60 run:* `~35–55 menit`, `~4–5 juta` token OpenRouter (`~$0,80–1,50`), dan
     `~60` panggilan Tavily (aman jauh di bawah batas 1.000/bulan).
2. **Tahap 2 (`--prepare-blind`):** Pilih 1 keluaran representatif per `(query_id, arch)` (bawaan:
   run dengan waktu *median* dari 3 run agar tidak memilih run ekstrem/kebetulan!), acak penempatan
   **`Sistem A`** vs **`Sistem B`** per query memakai seed terkunci (`seed=42`), hapus semua jejak
   nama arsitektur, lalu hasilkan folder **`results/blind_eval/`**:
   - `rubrik_penilaian.md` (rubrik resmi 4 dimensi skala 1–5);
   - `paket_penilai.md` (10 pasang laporan anonim A vs B siap dinilai);
   - `lembar_skor_template.csv` (20 baris: 10 query × A/B siap disalin menjadi `skor_penilai_1.csv`, `skor_penilai_2.csv`, `skor_penilai_3.csv`);
   - `blind_key.json` (kunci pemetaan A/B ↔ `multi_agent`/`single_agent` — disimpan terpisah oleh peneliti, **TIDAK** diberikan ke penilai!).
3. **Tahap 3 (`--report`):**
   - Hitung seluruh statistik metrik otomatis (keseluruhan, per 4 kategori query, dan BBCA vs BMRI)
     → **`results/comparison_summary.json`**, **`results/comparison.csv`** (`20.7`), dan grafik
     **`results/comparison_auto_chart.png`** (300 DPI).
   - Jika file `results/blind_eval/skor_penilai_*.csv` (≥ 2 penilai) sudah tersedia: buka kunci
     `blind_key.json`, hitung rata-rata & `std` 4 dimensi kualitas (Multi-Agent vs Single-Agent),
     hitung **kesepakatan antar-penilai** (*Quadratic Weighted Cohen's Kappa* `κ_w`, exact & within-±1
     agreement, plus *Fleiss' Kappa* / rata-rata pairwise `κ_w` bila 3 penilai, `20.6`), gabungkan ke
     **`results/comparison.csv`** & **`results/comparison_summary.json`**, serta render grafik
     **`results/comparison_quality_chart.png`** (300 DPI)!

---

## Rubrik Evaluasi Kualitas 4 Dimensi (Skala 1–5, Tugas `20.4`)

Rubrik ini digunakan oleh **2–3 penilai independen secara *blind*** pada setiap laporan (`Sistem A`
dan `Sistem B` untuk 10 query):

| Skor | 1. Akurasi Faktual | 2. Kelengkapan | 3. Struktur & Keterbacaan | 4. Kedalaman Analisis |
| :---: | --- | --- | --- | --- |
| **1 (Sangat Kurang)** | Banyak angka/rasio keliru, satuan kacau, atau tampak mengarang angka/URL tanpa sitasi | Melewatkan sebagian besar inti pertanyaan, rasio utama kosong, tidak ada konteks pasar | Tidak terstruktur, bagian hilang/berantakan, tabel Markdown rusak, sulit dibaca | Hanya menyalin angka mentah atau pernyataan generik tanpa makna finansial |
| **2 (Kurang)** | Beberapa kesalahan angka/satuan cukup jelas atau klaim tanpa rujukan halaman/sumber | Menjawab sebagian pertanyaan saja (mis. hanya 1–3 rasio atau tanpa tren/pasar) | Hanya sebagian bagian wajib hadir; alur kurang rapi atau bahasa kaku/berulang | Interpretasi sangat dangkal; hampir tidak mengaitkan angka dengan standar OJK |
| **3 (Cukup)** | Sebagian besar angka & rasio benar dan bersitasi, namun ada 1–2 ketidaktepatan minor atau sitasi kurang konsisten | Menjawab pertanyaan utama dan mayoritas rasio, tetapi kurang detail pada 1 aspek (mis. tren atau konteks regulasi) | 5 bagian wajib hadir cukup jelas, tabel terbaca, bahasa Indonesia formal memadai | Menyajikan perbandingan standar OJK dasar, tetapi kurang mengulas sebab-akibat atau keterkaitan lintas rasio |
| **4 (Baik)** | Seluruh angka & rasio akurat, satuan konsisten, sitasi halaman & URL jelas (jujur menyatakan bila data tidak tersedia) | Menjawab seluruh sub-pertanyaan, rasio OJK relevan, tren tahunan, dan konteks berita/regulasi dengan baik | Struktur 5 bagian sangat rapi, tabel bersih, ringkasan padat, alur logis & mudah dipindai | Analisis tajam: mengaitkan rasio ke ambang OJK, arah tren antar-tahun, serta konteks pasar/regulasi relevan |
| **5 (Sangat Baik)** | Akurasi & keterlacakan sempurna: seluruh angka, satuan, perhitungan, sitasi `(hal. X)`, URL resmi, dan transparansi keterbatasan data tanpa cela | Komprehensif menyeluruh: seluruh aspek pertanyaan, seluruh rasio/tren yang diminta, konteks OJK/BI, dan penafian akademis lengkap | Kualitas setara laporan riset profesional: tata letak Markdown/tabel sempurna, ringkas namun informatif, tanpa redundansi | Sintesis mendalam & berimbang: menghubungkan permodalan–profitabilitas–kualitas aset–likuiditas dengan dinamika makro/regulasi OJK–BI secara kritis |

---

## Langkah 0 — Prasyarat & Verifikasi Kesiapan (`0` Token) · 5 menit

Pastikan kedua sistem lulus uji *offline* dan kuota OpenRouter + Tavily tersedia:

```powershell
python -m src.config
python scripts/check_graph.py --offline
python scripts/check_baseline.py --offline
```

---

## Langkah 1 — Buat Dataset 10 Query & Evaluator Perbandingan (`20.1`–`20.7`) · ½ hari

1. Buat **`eval/datasets/comparison_queries.jsonl`** berisi 10 query identik terkunci (Keputusan 20.A).
2. Bangun **`eval/comparison_eval.py`** dengan fitur modular:
   - `load_comparison_queries()` + SHA-256;
   - `extract_uniform_report_metrics(report_md, sector)` (penghitungan metrik otomatis seragam pada teks Markdown kedua sistem);
   - `run_one_comparison(qitem, arch, run_id)` dengan *context manager* penyamaan `reasoning_effort="medium"` di kedua sistem (`20.3`);
   - `execute_comparison_runs()` (*resumable* per `{query_id}_{arch}_r{run_id}`, menolak menyimpan run `0` token);
   - `prepare_blind_eval_pack()` (pemilihan run median, pengacakan A/B dengan `seed=42`, pembuatan `rubrik_penilaian.md`, `paket_penilai.md`, `lembar_skor_template.csv`, `blind_key.json`);
   - `compute_inter_rater_agreement()` (*Quadratic Weighted Cohen's Kappa* `κ_w`, unweighted `κ`, exact & within-±1 agreement, serta rata-rata pairwise `κ_w` / Fleiss' κ untuk 3 penilai — implementasi deterministik murni Python tanpa dependensi tambahan!);
   - `generate_comparison_report()` → `results/comparison.csv`, `results/comparison_summary.json`, `results/comparison_auto_chart.png`, dan (jika skor penilai masuk) `results/comparison_quality_chart.png`.
3. CLI lengkap:
   ```powershell
   python -m eval.comparison_eval --smoke --ids cmp01                 # uji 1 query x 1 run x 2 sistem (2 run)
   python -m eval.comparison_eval --run --runs 3                      # jalankan penuh 10 query x 2 sistem x 3 run (60 run)
   python -m eval.comparison_eval --run --runs 3 --ids cmp01 cmp02    # jalankan per batch (resumable)
   python -m eval.comparison_eval --prepare-blind                     # bangkitkan paket blind A/B (0 token)
   python -m eval.comparison_eval --report                            # metrik otomatis + (opsional) skor blind & kappa
   ```

---

## Langkah 2 — Pemeriksaan Otomatis Offline (`scripts/check_comparison_eval.py`) · 1 jam

Buat **`scripts/check_comparison_eval.py --offline`** (`0` panggilan API LLM/Tavily) untuk memverifikasi:

- **A.** Integritas dataset `comparison_queries.jsonl`: tepat 10 query, 4 kategori lengkap (`2` faktual, `3` analisis_rasio, `2` komparatif, `3` komprehensif), 6 BBCA + 4 BMRI, SHA-256 valid;
- **B.** Pengukuran seragam `extract_uniform_report_metrics()` pada contoh laporan Multi-Agent & Single-Agent (menghitung rasio, sitasi halaman, URL, dan 5 bagian Markdown secara akurat);
- **C.** Checkpoint *resumable* `comparison_runs.jsonl` (menolak run `0` token, tidak menggandakan key) dan pembuatan paket *blind* (`blind_key.json` teracak seimbang, tidak ada kebocoran kata `"multi_agent"` / `"single_agent"` di `paket_penilai.md`!);
- **D.** Perhitungan *Quadratic Weighted Cohen's Kappa* (`κ_w = 1,0` pada kesepakatan identik, `κ_w` moderat pada selisih kecil, `κ_w ≈ 0` pada acak), ekspor `comparison.csv` + `comparison_summary.json`, dan 2 grafik PNG 300 DPI valid (header PNG valid, > 15 KB).

---

## Langkah 3 — Smoke Test → Eksekusi Penuh 60 Run → Metrik Otomatis & Paket *Blind* (`20.2`–`20.5`) · ½–1 hari

1. Jalankan uji *offline*:
   ```powershell
   python scripts/check_comparison_eval.py --offline
   ```
2. Jalankan *smoke test* 1 query (`cmp01`, `1` run × 2 sistem = 2 run) untuk memverifikasi `reasoning_effort="medium"` seragam, Tavily, dan pencatatan waktu/token:
   ```powershell
   python -m eval.comparison_eval --run --runs 1 --ids cmp01
   ```
3. Jalankan penuh **60 run** (otomatis melewati 2 run `cmp01_r1` yang sudah selesai; bisa dibagi 2 batch `cmp01..cmp05` lalu `cmp06..cmp10` bila diinginkan):
   ```powershell
   python -m eval.comparison_eval --run --runs 3
   ```
4. Bangkitkan **metrik otomatis (`20.3`)**, **`results/comparison.csv`**, grafik **`results/comparison_auto_chart.png`**, serta **paket *blind*** (`results/blind_eval/`):
   ```powershell
   python -m eval.comparison_eval --prepare-blind
   python -m eval.comparison_eval --report
   ```
5. Inspeksi visual `results/comparison_auto_chart.png` dan verifikasi nol kebocoran label pada `results/blind_eval/paket_penilai.md`.

---

## Langkah 4 — Penilaian Kualitas *Blind* & Perhitungan Kappa (`20.5`–`20.6`) · Selesai 08-12-2026

> **Keputusan Protokol Transparan (08-12-2026):** Karena keterbatasan ketersediaan penilai manusia dengan latar belakang analisis laporan keuangan perbankan OJK, penilaian kualitas *blind* dilaksanakan menggunakan **Automated Blind LLM-as-a-Judge lintas keluarga model** (`eval/blind_llm_judge.py`, **bukan** penilai manusia — didokumentasikan jujur untuk Bab 3, Bab 4.7, dan Keterbatasan Bab 5.2) dengan tiga lapisan mitigasi bias:
> 1. **Lintas keluarga model (anti *self-preference*):** 2 model Google Gemini (**`gemini-3.5-flash-lite`** & **`gemini-3.1-flash-lite`**, `temperature=0,0`) menilai output model OpenAI (`openai/gpt-oss-120b`).
> 2. **Uji tukar posisi `A↔B` (anti *position bias*):** setiap model menilai `10` pasangan 2× (`AB`: `Kandidat 1=A, Kandidat 2=B` dan `BA`: `Kandidat 1=B, Kandidat 2=A`) = **`4` pass (`40` panggilan)**, lalu dipetakan deterministik kembali ke `A`/`B`.
> 3. **Berbasis *Ground Truth* & anti-*verbosity bias*:** setiap panggilan menerima angka resmi terverifikasi dari `data/ground_truth.xlsx` & `data/ground_truth_bmri.xlsx` (juga diekspor ke `results/blind_eval/acuan_angka_resmi.md`) serta larangan menghargai panjang teks kosong. *(Paket `rubrik_penilaian.md`, `paket_penilai.md`, `acuan_angka_resmi.md`, & `lembar_skor_template.csv` tetap siap bila ingin ditambah validasi penilai manusia secara hybrid di kemudian hari.)*

1. Jalankan 4 pass *Blind LLM-as-a-Judge* + ekspor `acuan_angka_resmi.md`, 4 CSV `skor_penilai_llm_*.csv`, & log audit `llm_judge_audit.json`:
   ```powershell
   python -m eval.blind_llm_judge --run
   ```
2. Jalankan ulang tahap laporan (`0` token) untuk membuka kunci *blind*, menghitung *Quadratic Weighted Cohen's Kappa* (`κ_w`), memperbarui `results/comparison.csv` & `results/comparison_summary.json`, serta merender `results/comparison_quality_chart.png`:
   ```powershell
   python -m eval.comparison_eval --report
   ```
3. Susun analisis pembahasan lengkap (waktu vs token penalaran, kualitas 4 dimensi, audit *position bias*, bedah per-query termasuk `cmp04`/`cmp07`/`cmp08`, dan korelasi dengan Han et al. [1] & Lumer et al. [3]) ke **`results/comparison_analysis.md`** untuk **Sub-bab 4.7**.

---

## Langkah 5 — Catat Hasil, Verifikasi, & Commit ke Branch `dev` · ½ jam

1. Isi **Lembar hasil** di bawah (A, B, C, D).
2. Centang `20.1`–`20.7` + tambahkan blok Status Minggu 20 (dan penutupan **Bulan 5 Pengujian**) di [ROADMAP.md](ROADMAP.md) serta perbarui [README.md](../README.md).
3. Verifikasi `git status` (bebas `.env` / file mentah), lalu *commit* & *push* ke branch **`dev`**.

---

## Gerbang (kriteria lolos Minggu 20)

- [x] **20.1** Dataset 10 query identik terkunci (`eval/datasets/comparison_queries.jsonl`: 4 kategori, 6 BBCA + 4 BMRI, SHA-256 `7572704d…b63d`)
- [x] **20.2** Seluruh **60/60 run** (10 query × 2 arsitektur × 3 run, `reasoning_effort="medium"` identik) selesai tersimpan di `results/comparison_runs.jsonl` *(06-12-2026: Multi-Agent `30/30 ok`, Single-Agent `19 ok + 2 max_steps + 9 failed_tool_use`)*
- [x] **20.3** Metrik otomatis lengkap (waktu eksekusi `s`, total token termasuk penalaran, jumlah panggilan LLM, rasio berhasil dihitung, sitasi halaman & URL) tersimpan di `results/comparison_summary.json` & `results/comparison_auto_chart.png` (dicek visual bebas tumpang tindih)
- [x] **20.4** Rubrik kualitas 4 dimensi (skala 1–5) terdokumentasi di `results/blind_eval/rubrik_penilaian.md` & paket *blind* (`10` pasangan A/B seimbang `5:5`, `0` kebocoran label) siap dibagikan
- [x] **20.5** Paket *blind* anonim (`10` pasangan) selesai dinilai melalui **Automated Blind LLM-as-a-Judge lintas keluarga** (`gemini-3.5-flash-lite` & `gemini-3.1-flash-lite` × 2 tukar posisi `A↔B` = `40` panggilan berbasis Ground Truth; tersimpan di `results/blind_eval/skor_penilai_llm_*.csv` & `llm_judge_audit.json`, tercatat transparan bukan penilai manusia)
- [x] **20.6** Kesepakatan antar-juri (*Quadratic Weighted Cohen's Kappa* 4-pass **`κ_w = 0,7974`** *Substansial*; antar-model **`κ_w = 0,8725`** *Hampir Sempurna* dengan `100%` within-±1; audit *position bias* `0,000` & `−0,224` dinetralkan), grafik **`results/comparison_quality_chart.png`** (dicek visual bebas tumpang tindih), & analisis Sub-bab 4.7 di **`results/comparison_analysis.md`** selesai
- [x] **20.7** Seluruh hasil perbandingan metrik otomatis + kualitas *blind* tersimpan lengkap di `results/comparison.csv` (`20` baris terisi penuh) & `results/comparison_summary.json`

---

## Kalau ada masalah

| Gejala | Penyebab | Perbaikan |
|---|---|---|
| 60 run terasa lama atau putus koneksi di tengah jalan | 60 eksekusi penuh memakan ~35–55 menit | Gunakan `--ids cmp01 cmp02 cmp03 cmp04 cmp05` lalu batch kedua `cmp06..cmp10`; checkpoint `comparison_runs.jsonl` otomatis melanjutkan run yang tersisa |
| Tavily kena limit sementara saat 60 run berturut-turut | Request pencarian berita terlalu rapat | Tambahkan jeda `--run-delay 3.0`; Market Observer & Single-Agent sudah tahan degradasi mulus tanpa crash |
| Multi-Agent lebih cepat namun memakai lebih banyak token dari Single-Agent (atau sebaliknya) | Karakteristik model reasoning `gpt-oss-120b` + paralelisasi cabang Market Observer | Ini **temuan ilmiah penting**, bukan bug! Laporkan **waktu DAN token berdampingan** (`20.3`) serta bahas *trade-off* paralelisasi vs overhead multi-agen di Sub-bab 4.7 |
| Penilai *blind* membutuhkan waktu beberapa hari | Koordinasi jadwal penilai manusia | Selesaikan **Langkah 0–3** lebih dulu (commit hasil otomatis & paket *blind*), lalu jalankan ulang `--report` dan lengkapi Langkah 4–5 segera setelah CSV skor penilai kembali |

---

## Lembar hasil — SELESAI PENUH (08-12-2026)

### A. Pemeriksaan Offline & Telemetri 60 Run + 40 Panggilan Blind Judge (Langkah 2–4)

| Item | Hasil |
|---|---|
| `python scripts/check_comparison_eval.py --offline` | **LULUS** (`1,90 s`, seluruh 5 pemeriksaan A–E: dataset 10 query, metrik seragam + kesetaraan `effort='medium'`, checkpoint 60 run + paket *blind* 0 kebocoran label, Weighted Kappa/CSV/PNG 300 DPI, & Blind LLM-as-a-Judge offline + Ground Truth + unswap `BA`) |
| `reasoning_effort` yang digunakan (kedua sistem) | **`medium`** *(identik pada Multi-Agent & Single-Agent via context manager tanpa mengubah `src/`)* |
| Total run selesai (`results/comparison_runs.jsonl`) | **`60/60`** — Multi-Agent: **`30/30 ok (100%)`**, `0` retry tool; Single-Agent: **`19/30 ok (63,3%)`**, `2× max_steps_reached`, `9× failed_tool_use` (`Model called python tool`), `29` retry tool |
| Paket evaluasi *blind* & *Blind LLM-as-a-Judge* | **`10` pasangan seimbang (`5:5`, `0` kebocoran)** · Dinilai **`40/40`** panggilan (`311,56 s`, `418.036` tok) oleh **`gemini-3.5-flash-lite`** & **`gemini-3.1-flash-lite`** (2× tukar posisi `AB`/`BA` + Acuan Ground Truth BBCA/BMRI) |

### B. Perbandingan Metrik Otomatis — Multi-Agent vs Single-Agent (10 Query × 3 Run = 60 Run, `20.3`)

| Metrik Otomatis | Multi-Agent (`mean ± std`) | Single-Agent (`mean ± std`) | Selisih / Rasio |
|---|---:|---:|---|
| **Waktu Eksekusi *Wall-Clock* (`s`)** *(run tuntas)* | `98,57 ± 72,50` | `84,91 ± 88,00` | `+13,66 s` (`+16,1%`); hemat paralel MA **`33,22 ± 33,88 s`** *(di BMRI: MA **`113,84 s`** vs SA `135,41 s` = **15,9% lebih cepat**)* |
| **Total Token (termasuk penalaran)** *(run tuntas)* | **`96.638 ± 38.424`** | `131.690 ± 70.568` | **`−35.053` tok (`−26,6%` lebih hemat)** *(di BMRI: **`−39,3%`** lebih hemat!)* |
| **Jumlah Panggilan LLM** *(run tuntas)* | `15,03 ± 5,96` | `11,10 ± 2,86` | `+3,93` panggilan *(konteks kecil terfokus per agen spesialis)* |
| **Rasio Unik Terhitung (`/6`)** *(seluruh 30 run)* | **`5,60 ± 0,72`** | `2,93 ± 2,39` | **`+2,67` rasio (`1,91×` lebih lengkap)** *(BBCA MA `6,00/6` konsisten!)* |
| **Sitasi Halaman PDF (`hal. X`)** *(seluruh 30 run)* | **`40,27 ± 6,22`** | `8,63 ± 11,59` | **`+31,64` sitasi (`4,67×` lebih banyak)** *(di BMRI: **`13,2×`** lebih banyak)* |
| **URL Berita/Regulasi Unik** *(seluruh 30 run)* | **`4,80 ± 0,48`** | `0,20 ± 0,66` | **`+4,60` URL (`24×` lebih banyak)** *(SA `0` URL di `27/30` run)* |
| **Kelengkapan 5 Bagian Wajib (`%`)** | **`100,0%` (`30/30`)** | `70,0%` (`21/30`) | **`+30,0 pp`** |
| **Tingkat Sukses Bersih (`status == ok`)** | **`100,0%` (`30/30`)** | `63,3%` (`19/30`) | **`+36,7 pp`** *(SA `9/30 failed_tool_use`, `2/30 max_steps`)* |

### C. Breakdown Metrik Otomatis per Kategori Query (`faktual`, `analisis_rasio`, `komparatif`, `komprehensif`)

| Kategori (`n` query) | Multi-Agent Waktu (`s`) | Single-Agent Waktu (`s`) | Multi-Agent Token | Single-Agent Token | Multi-Agent Rasio | Single-Agent Rasio |
|---|---:|---:|---:|---:|---:|---:|
| Faktual (`2`) | **`94,83`** | `110,69` | `68.589` | `45.696`* | **`5,17`** | `0,83` *(4/6 gagal)* |
| Analisis Rasio (`3`) | `72,16` | `56,77` | **`67.162`** | `116.031` | **`5,56`** | `2,67` *(3/9 gagal)* |
| Komparatif (`2`) | **`122,40`** | `132,33` | **`152.816`** | `170.130` | **`5,67`** | `4,33` *(1/6 max_steps)* |
| Komprehensif (`3`) | `111,57` | `61,02` | **`107.360`** | `136.734` | **`5,89`** | `3,67` *(2/9 gagal)* |

*\*Pada `Faktual`, hanya `2/6` run Single-Agent yang tuntas (1 di antaranya `cmp02_r1` berhenti di 4 panggilan LLM dengan `0/6` rasio & `0` URL).*

### D. Evaluasi Kualitas *Blind* & Kesepakatan Antar-Juri (`20.4`–`20.6` — *Automated Blind LLM-as-a-Judge*, 4 Pass)

> **Protokol transparan:** 2 model lintas keluarga (`gemini-3.5-flash-lite` & `gemini-3.1-flash-lite`) × 2 urutan tukar posisi (`AB`, `BA`) berbasis *Ground Truth* (`data/ground_truth.xlsx` & `data/ground_truth_bmri.xlsx`), **bukan penilai manusia**. Kesepakatan antar-model **`κ_w = 0,8725`** (*Hampir Sempurna*, `100,0%` within-±1 di semua dimensi); audit *position bias* (`Pos1 − Pos2`): `gemini-3.1-flash-lite = 0,000` (`κ_w = 0,7798`), `gemini-3.5-flash-lite = −0,224` (`κ_w = 0,7327`, dinetralkan rata-rata `AB+BA`).

| Dimensi Rubrik (Skala 1–5) | Multi-Agent (`mean ± std`) | Single-Agent (`mean ± std`) | Selisih | Weighted Kappa 4-Pass (`κ_w`) | Agreement `±1` (`%`) |
|---|---:|---:|---:|---:|---:|
| **1. Akurasi Faktual** | **`3,80 ± 0,61`** | `2,28 ± 0,88` | **`+1,53`** | `0,7551` *(Substansial)* | `94,2%` |
| **2. Kelengkapan** | **`4,58 ± 0,55`** | `2,73 ± 1,06` | **`+1,85`** | **`0,8660`** *(Hampir Sempurna)* | `98,3%` |
| **3. Struktur & Keterbacaan** | **`4,73 ± 0,45`** | `3,50 ± 0,72` | **`+1,23`** | `0,7907` *(Substansial)* | `98,3%` |
| **4. Kedalaman Analisis** | **`4,23 ± 0,62`** | `2,53 ± 0,88` | **`+1,70`** | `0,7780` *(Substansial)* | `96,7%` |
| **Rata-rata Keseluruhan** | **`4,33 ± 0,66`** | **`2,76 ± 1,00`** | **`+1,58` (`+57,1%`)** | **`0,7974`** *(Substansial)* | **`96,9%`** |
