# Panduan Rinci Minggu 17–18 — Skenario 1: Evaluasi RAGAS

Memasuki **Bulan 5 (Pengujian)** setelah **GATE 5 (Feature Freeze)** lulus pada Minggu 16.
Minggu 17–18 menjalankan **Skenario 1: Evaluasi Kualitas RAG berbasis RAGAS** pada seluruh
**30 pasang Q&A terverifikasi** (`eval/datasets/ragas_qa.jsonl`: 20 BBCA pengembangan + 10 BMRI
uji; 12 faktual, 8 multi-hop, 6 komparatif, 4 kontekstual) dengan **LLM Judge beda penyedia**
(`gemini-2.5-flash` + embedding Google) untuk menghindari bias *self-preference* terhadap model
sistem (`openai/gpt-oss-120b` + `BAAI/bge-m3`).

> **Target kelulusan Minggu 17–18 (`17.1`–`17.7`):**
> 1. Seluruh **30/30 pertanyaan** pada `eval/datasets/ragas_qa.jsonl` dijalankan dan tersimpan
>    lengkap (`question`, `answer`, `contexts`, `reference`) di `results/ragas_runs.jsonl` (`17.2`);
> 2. Keempat metrik RAGAS — **`faithfulness`**, **`answer_relevancy`**, **`context_precision`**,
>    dan **`context_recall`** — terhitung menggunakan judge beda penyedia (`gemini-2.5-flash` +
>    embedding Google lewat `LangchainLLMWrapper` & `LangchainEmbeddingsWrapper`) dengan **0 nilai
>    `NaN`** (`17.3`, `17.4`);
> 3. Skor **per-pertanyaan** tersimpan di **`results/ragas_scores.csv`** dan ringkasan agregat
>    (total, per tipe pertanyaan, serta **BBCA vs BMRI terpisah**) tersimpan di
>    **`results/ragas_summary.json`** (`17.5`);
> 4. Analisis error lengkap pada pertanyaan berskor rendah siap dimasukkan ke **Sub-bab 4.5** (`17.6`);
> 5. Grafik Bab 4 (bar chart 4 metrik + garis target `0,80`) tersimpan di **`results/ragas_chart.png`**
>    (plus pemecahan per tipe & emiten di `results/ragas_breakdown_chart.png`, `17.7`).

Perkiraan kerja: **1–2 minggu** (Minggu 17: verifikasi `GOOGLE_API_KEY` & model embedding judge,
bangun `eval/ragas_eval.py` + uji offline & smoke 3 Q&A, jalankan penuh 30/30; Minggu 18: retry
baris error/NaN jika ada, analisis error mendalam per tipe & per bank, render grafik Bab 4, dan
draf awal Sub-bab 4.5). Semua kode dijalankan dari `.venv` pada branch **`dev`**.

> **Koreksi metodologis atas proposal (wajib dicatat di Bab 3):**
> Sub-bab 3.6.1 proposal sempat menulis RAGAS *"tanpa memerlukan ground truth"*. Itu tidak akurat —
> metrik `context_recall` dan `context_precision` (berbasis referensi) **membutuhkan** `reference`
> answer yang ditulis manual dari PDF asli (sudah diselesaikan 30/30 di Minggu 8).

---

## Status gerbang

- **GATE 5 (FEATURE FREEZE) LULUS PENUH (30-11-2026):** seluruh sistem Multi-Agent LangGraph,
  Baseline Single-Agent, dan Bot Telegram + Docker Local Bot API Server sudah lulus uji live.
  **Tidak ada penambahan fitur baru ke sistem inti selama Bulan 5 Pengujian.**
- **Dataset `17.1` SUDAH SELESAI 30/30 (sejak Minggu 8):**
  - [ragas_qa.jsonl](file:///c:/TugasAkhir/eval/datasets/ragas_qa.jsonl) terkunci (SHA-256
    `fe67bb42…4723`, lulus `python -m eval.ragas_dataset --strict-final`);
  - Komposisi: **20 BBCA + 10 BMRI** (`12` faktual, `8` multi-hop, `6` komparatif, `4` kontekstual);
  - Seluruh 30 `ref_page` terverifikasi hadir pada `data/chunks/*.jsonl`.
- **Paket sudah terpasang dan terverifikasi (30-11-2026):**
  - `ragas==0.4.3` + `langchain-community==0.4.1` (dikunci sesuai mitigasi R14) — seluruh impor
    (`evaluate`, `EvaluationDataset`, `SingleTurnSample`, `LangchainLLMWrapper`,
    `LangchainEmbeddingsWrapper`, `Faithfulness`, `ResponseRelevancy`,
    `LLMContextPrecisionWithReference`, `LLMContextRecall`) lulus;
  - `langchain-google-genai` (`ChatGoogleGenerativeAI`, `GoogleGenerativeAIEmbeddings`) lulus;
  - `GOOGLE_API_KEY` sudah terisi di `.env` *(wajib diverifikasi konektivitas & model embeddingnya
    pada Langkah 0!)*.

---

## Keputusan rancangan Minggu 17–18

### Keputusan 17.A — Desain Pengumpulan `(answer, contexts)` yang Sah & Bebas Bias Konteks (`17.2`)

Pada Skenario 1, yang dievaluasi oleh RAGAS adalah **kualitas retrieval dan faithfulness jawaban
terhadap dokumen laporan tahunan PDF**:

1. **`contexts` (`retrieved_contexts`):**
   - Diambil langsung dari API produksi **`hybrid_retrieve(question, ticker=ticker, year=y, k=5, expand=True)`**
     (ChromaDB cosine + BM25 + perluasan `BANK_TERMS` + RRF `k=60`) untuk setiap tahun pada pertanyaan
     (untuk pertanyaan komparatif 3 tahun `2023–2025`, ambil `k=3` per tahun → maks. `9` chunk unik
     agar tetap muat konteks judge & tidak membanjiri `context_precision`).
   - Ini menjamin `context_precision` dan `context_recall` benar-benar mengukur performa **Hybrid RAG**
     sistem pada 30 pertanyaan (termasuk 4 pertanyaan kontekstual/kualitatif seperti penyebab kenaikan
     pendapatan bunga bersih!).
2. **`answer` (`response`):**
   - Dihasilkan menggunakan model sistem yang sama (`openai/gpt-oss-120b`, `temperature=0.0`,
     `effort="medium"`) berbasis **`contexts` terambil** + dukungan perhitungan eksak
     **`python_calculator`** (`PythonAstREPLTool`) bila pertanyaan meminta rasio/perhitungan multi-hop,
     **tanpa menyisipkan berita eksternal Tavily** (karena berita Tavily bukan bagian dari
     `retrieved_contexts` PDF — jika dicampur ke `answer`, judge `Faithfulness` akan menandainya
     sebagai klaim tak berdasar padahal berasal dari web!).
   - Jawaban disusun ringkas, padat, menjawab langsung pertanyaan pengguna (melindungi
     `answer_relevancy`), dan mencantumkan nomor halaman `(hal. X)` dari header chunk.
   - *(Sebagai pembanding di Skenario 3 Minggu 20, sistem diuji dalam mode laporan lengkap 5 bagian +
     Tavily.)*

### Keputusan 17.B — Judge Beda Penyedia & Verifikasi Model Embedding Google (`17.4`)

- **LLM Judge:** `ChatGoogleGenerativeAI(model=config.JUDGE_MODEL, temperature=0.0)`
  (`gemini-2.5-flash`) dibungkus `LangchainLLMWrapper`.
- **Embedding Judge:** `GoogleGenerativeAIEmbeddings(model=config.JUDGE_EMBED_MODEL)`
  (`models/text-embedding-004`, dengan deteksi/fallback eksplisit ke `models/gemini-embedding-001`
  jika Google menonaktifkan `text-embedding-004` pada API versi terbaru — dicek pada Langkah 0 dan
  dicatat persis nama model yang dipakai di `results/ragas_summary.json`!).
- **Kontrol Rate-Limit & Stabilitas:** gunakan `ragas.run_config.RunConfig(timeout=180, max_retries=3, max_wait=60, max_workers=2)`
  agar aman dari batas RPM free tier Google AI Studio dan meminimalkan skor `NaN`.

### Keputusan 17.C — Arsitektur 2-Tahap Resumable (`--collect` → `--score` + `--retry-nan`)

Evaluasi 30 pertanyaan × 4 metrik melibatkan ~150+ panggilan API (OpenRouter + Google). Agar hemat
kuota dan tahan putus koneksi:

1. **Tahap 1 (`--collect`):** jalankan sistem untuk 30 Q&A → append 1 objek JSON per pertanyaan ke
   **`results/ragas_runs.jsonl`**. Jika terhenti di tengah jalan, jalankan ulang perintah yang sama —
   ID yang sudah ada dilewati otomatis!
2. **Tahap 2 (`--score`):** baca `results/ragas_runs.jsonl` → nilai per batch/pertanyaan dengan
   RAGAS → simpan ke **`results/ragas_scores.csv`** (juga resumable!). Jika ada baris bernilai `NaN`
   karena timeout/error parsing judge, jalankan **`--retry-nan`** khusus untuk baris tersebut.
3. **Tahap 3 (`--report`):** hitung ringkasan statistik **`results/ragas_summary.json`** (total,
   per 4 tipe pertanyaan, dan **BBCA vs BMRI terpisah**) serta render grafik Bab 4
   **`results/ragas_chart.png`** & **`results/ragas_breakdown_chart.png`**.

### Keputusan 17.D — Definisi 4 Metrik RAGAS & Target Kelulusan (`17.3`, `17.7`)

| Metrik RAGAS | Nama Kelas (`ragas==0.4.3`) | Input yang Dipakai | Target Proposal |
| --- | --- | --- | ---: |
| **Faithfulness** | `Faithfulness` | `user_input`, `response`, `retrieved_contexts` | `≥ 0,80` |
| **Answer Relevancy** | `ResponseRelevancy` | `user_input`, `response` (+ embedding judge) | `≥ 0,80` |
| **Context Precision** | `LLMContextPrecisionWithReference` | `user_input`, `retrieved_contexts`, `reference` | `≥ 0,80` |
| **Context Recall** | `LLMContextRecall` | `user_input`, `retrieved_contexts`, `reference` | `≥ 0,80` |

*(Catatan: jika ada metrik yang berada di bawah `0,80`, laporkan secara **jujur** apa adanya dan
telusuri akar masalahnya per tipe pertanyaan / per bank di `17.6` — jangan mengubah dataset atau
memilih-milih hasil!)*

---

## Langkah 0 — Verifikasi `GOOGLE_API_KEY`, `gemini-2.5-flash`, & Model Embedding Judge · 15 menit

Sebelum menjalankan 30 pertanyaan, pastikan kunci Google di `.env` valid untuk **chat LLM** DAN
**embeddings**:

```powershell
python -m eval.ragas_eval --check-judge
```

Yang diperiksa:
1. `ChatGoogleGenerativeAI(model=config.JUDGE_MODEL)` merespons normal pada 1 prompt uji;
2. `GoogleGenerativeAIEmbeddings(model=config.JUDGE_EMBED_MODEL)` mengembalikan vektor embedding
   valid (jika `models/text-embedding-004` ditolak `404 NOT_FOUND`, uji `models/gemini-embedding-001`
   dan perbarui `JUDGE_EMBED_MODEL` di [config.py](file:///c:/TugasAkhir/src/config.py));
3. Jika `GOOGLE_API_KEY` berformat kunci Vertex/Express dan ditolak oleh endpoint Google AI Studio,
   buat kunci gratis baru di https://aistudio.google.com/apikey (`AIza...`) lalu simpan ke `.env`.

---

## Langkah 1 — Bangun Evaluator RAGAS (`eval/ragas_eval.py`, `17.2`–`17.7`) · ½ hari

Bangun `eval/ragas_eval.py` dengan mode modular:

1. **`load_ragas_dataset()`:** memuat 30 item dari `eval/datasets/ragas_qa.jsonl` sekaligus
   memverifikasi integritas jumlah (30 pasang) dan sidik jari SHA-256.
2. **`collect_one_sample(item)`:**
   - Mengambil `contexts` via `hybrid_retrieve(question, ticker, year, k=5 atau k=3/tahun)` +
     format metadata `[hal=... | unit=...]`;
   - Memanggil sistem penjawab terfokus (`openai/gpt-oss-120b` + `python_calculator` opsional via
     `invoke_with_tool_recovery()` untuk soal multi-hop/rasio) → menghasilkan `answer`, mencatat
     `system_seconds`, `system_tokens`, dan `ref_page_hit` (apakah `ref_page` ikut terambil di
     `contexts` — sangat berguna untuk diagnosis error `17.6`!).
3. **`score_samples_ragas(runs, ...)`:**
   - Membungkus `config.get_judge()` dengan `LangchainLLMWrapper` dan `GoogleGenerativeAIEmbeddings`
     dengan `LangchainEmbeddingsWrapper`;
   - Menjalankan `ragas.evaluate()` per pertanyaan (atau mini-batch `batch_size=3`) dengan
     `RunConfig(timeout=180, max_retries=3, max_workers=2)` dan langsung menyimpan progres ke
     `results/ragas_scores.csv` agar tidak pernah kehilangan hasil bila kena rate-limit.
4. **`summarize_and_plot(scores_csv)`:**
   - Menghitung statistik keseluruhan, per tipe (`faktual`, `multi_hop`, `komparatif`, `kontekstual`),
     dan per bank (`bbca` vs `bmri`) → **`results/ragas_summary.json`**;
   - Mengidentifikasi otomatis **5–8 pertanyaan berskor terendah** lengkap dengan diagnosis
     (`ref_page_hit`, selisih panjang jawaban, tipe pertanyaan) untuk bahan Sub-bab 4.5 (`17.6`);
   - Merender 2 grafik PNG (`matplotlib` headless `Agg`, 300 DPI siap cetak skripsi):
     - **`results/ragas_chart.png`**: bar chart 4 metrik RAGAS + error bar (std) + garis ambang
       target `0,80` (`17.7`);
     - **`results/ragas_breakdown_chart.png`**: 2 panel perbandingan skor per **tipe pertanyaan**
       dan **BBCA (pengembangan) vs BMRI (uji)**.
5. **CLI lengkap:**
   ```powershell
   python -m eval.ragas_eval --check-judge          # verifikasi API key & model Google
   python -m eval.ragas_eval --smoke 3              # uji 3 Q&A pertama end-to-end (hemat kuota)
   python -m eval.ragas_eval --collect              # tahap 1: kumpulkan 30/30 jawaban & konteks
   python -m eval.ragas_eval --score                # tahap 2: nilai 30/30 dengan judge Gemini
   python -m eval.ragas_eval --retry-nan            # ulang hanya baris NaN jika ada
   python -m eval.ragas_eval --report               # tahap 3: ringkasan JSON + grafik Bab 4
   ```

---

## Langkah 2 — Pemeriksaan Otomatis Offline (`scripts/check_ragas_eval.py`) · 1 jam

Buat `scripts/check_ragas_eval.py --offline` (`0` panggilan API LLM/Google) untuk memastikan skrip
evaluasi bebas bug sebelum menghabiskan kuota:

- **A.** Verifikasi dataset `ragas_qa.jsonl` tepat 30 pasang (20 BBCA + 10 BMRI; 12/8/6/4);
- **B.** Verifikasi `retrieve_contexts_for_qa()` pada 2 sampel nyata BBCA & BMRI (isolasi ticker
  terjaga, 0 kontaminasi antar bank, `ref_page` terdeteksi benar);
- **C.** Verifikasi resume/checkpoint `ragas_runs.jsonl` & `ragas_scores.csv` (tidak menggandakan ID);
- **D.** Verifikasi agregasi `summarize_and_plot()` pada skor sintetis menghasilkan JSON lengkap +
  2 grafik PNG valid (`ragas_chart.png`, `ragas_breakdown_chart.png`) dengan header PNG valid.

---

## Langkah 3 — Smoke Test 3 Pertanyaan → Evaluasi Penuh 30/30 (`17.2`–`17.5`) · ½–1 hari

1. Jalankan `python -m eval.ragas_eval --check-judge`.
2. Jalankan `python -m eval.ragas_eval --smoke 3` (1 faktual BBCA, 1 multi-hop, 1 BMRI) dan cek
   bahwa keempat metrik menghasilkan angka valid `[0, 1]` tanpa `NaN`.
3. Jalankan penuh:
   ```powershell
   python -m eval.ragas_eval --collect
   python -m eval.ragas_eval --score
   python -m eval.ragas_eval --report
   ```
4. Jika ada baris `NaN` karena timeout API Google, jalankan `python -m eval.ragas_eval --retry-nan`
   lalu `python -m eval.ragas_eval --report`.

---

## Langkah 4 — Analisis Error & Inspeksi Grafik Bab 4 (`17.6`–`17.7`) · ½ hari

1. Buka `results/ragas_scores.csv` dan `results/ragas_summary.json`, lalu telaah:
   - Metrik mana yang tertinggi dan terendah? Apakah semua `≥ 0,80`?
   - Bagaimana perbandingan **4 tipe pertanyaan** (`faktual` vs `multi_hop` vs `komparatif` vs
     `kontekstual`)?
   - Bagaimana selisih **BBCA (pengembangan)** vs **BMRI (uji)**?
   - Untuk setiap pertanyaan dengan skor `< 0,70`: klasifikasikan apakah penyebabnya
     *(a) retrieval miss (`ref_page_hit == False`)*, *(b) jawaban terlalu panjang/kurang fokus*,
     *(c) perbedaan definisi/pembulatan angka*, atau *(d) sensitivitas judge terhadap bahasa
     Indonesia / istilah akuntansi OJK*.
2. Periksa visual **`results/ragas_chart.png`** dan **`results/ragas_breakdown_chart.png`** —
   pastikan label, legenda, garis target `0,80`, dan angka rapi untuk langsung ditempel ke Bab 4.

---

## Langkah 5 — Catat Hasil, Verifikasi, & Commit ke Branch `dev` · ½ jam

1. Isi **Lembar hasil** di bawah.
2. Centang `17.1`–`17.7` di [ROADMAP.md](file:///c:/TugasAkhir/docs/ROADMAP.md) dan perbarui status
   di [README.md](file:///c:/TugasAkhir/README.md).
3. Commit & push hasil evaluasi (`eval/ragas_eval.py`, `scripts/check_ragas_eval.py`,
   `results/ragas_runs.jsonl`, `results/ragas_scores.csv`, `results/ragas_summary.json`,
   `results/ragas_chart.png`, `results/ragas_breakdown_chart.png`, docs) ke branch **`dev`**.

---

## Gerbang (kriteria lolos Minggu 17–18)

- [x] **17.1** Dataset 30 pasang Q&A terverifikasi lengkap (`eval/datasets/ragas_qa.jsonl`, 20 BBCA + 10 BMRI, SHA-256 `fe67bb42…4723`)
- [x] **17.2** Seluruh 30/30 pertanyaan dijalankan & tersimpan (`question`, `answer`, `contexts`, `reference`) di `results/ragas_runs.jsonl` *(01-12-2026: 30/30 selesai, rata-rata `3,06 s`/soal, `ref_page_hit = 20/30`)*
- [x] **17.3** `eval/ragas_eval.py` menghitung 4 metrik RAGAS (`faithfulness`, `answer_relevancy`, `context_precision`, `context_recall`) dengan 0 nilai `NaN` *(01-12-2026: `120/120` metrik valid, `0` `NaN`; uji offline `scripts/check_ragas_eval.py --offline` LULUS)*
- [x] **17.4** Judge LLM beda penyedia (Google AI Studio langsung: `gemini-3.5-flash-lite` + `models/gemini-embedding-001` `dim=3072` dibungkus `LangchainLLMWrapper` & `LangchainEmbeddingsWrapper`) terverifikasi *(01-12-2026: menggantikan `gemini-2.5-flash` & `models/text-embedding-004` yang ditutup `404` untuk akun baru dan `gemini-3.8-flash` yang `503`)*
- [x] **17.5** Skor per-pertanyaan tersimpan di `results/ragas_scores.csv` & agregat (total, per tipe, BBCA vs BMRI) di `results/ragas_summary.json`
- [x] **17.6** Analisis error pertanyaan berskor rendah selesai terdokumentasi di `results/ragas_error_analysis.md` & Lembar Hasil di bawah (siap Sub-bab 4.5)
- [x] **17.7** Grafik bar chart 4 metrik + garis target `0,80` (`results/ragas_chart.png` & `results/ragas_breakdown_chart.png`) selesai & dicek visual (300 DPI, bebas tumpang tindih legenda/label)

---

## Kalau ada masalah

| Gejala | Penyebab | Perbaikan |
|---|---|---|
| `401/403 API key not valid` saat `--check-judge` | `GOOGLE_API_KEY` di `.env` bukan kunci Google AI Studio (`AIza...`) atau belum aktif untuk Generative Language API | Buat API key gratis di https://aistudio.google.com/apikey lalu ganti `GOOGLE_API_KEY` di `.env` |
| `404 models/text-embedding-004 is not found` atau `404 gemini-2.5-flash` | Google mendeprekasi endpoint lama pada akun baru (`404`) atau `503` pada model Flash terbaru | Gunakan penerus resmi aktif (`gemini-3.5-flash-lite` + `models/gemini-embedding-001`, terdeteksi otomatis di `--check-judge` dan tersimpan di `src/config.py`) |
| `429 ResourceExhausted` saat menilai 30 pertanyaan | Batas RPM free tier Gemini terlampaui oleh worker paralel | Turunkan `max_workers=1` dan tambahkan jeda `2–4 s` antar pertanyaan; gunakan `--score` resumable agar hasil sebelumnya tidak hilang |
| Beberapa baris menghasilkan `NaN` pada 1 metrik | Output JSON internal judge RAGAS sempat terpotong atau timeout | Jalankan `python -m eval.ragas_eval --retry-nan` untuk mengulang hanya baris yang `NaN` |
| `import ragas` gagal setelah upgrade paket | Risiko R14: `langchain-community >= 0.4.2` menghapus modul `vertexai` | Pertahankan `langchain-community==0.4.1` sesuai `requirements.in` / `requirements.txt` |

---

## Lembar hasil — terisi lengkap (01-12-2026)

### A. Verifikasi Judge & Pemeriksaan Offline (Langkah 0 & 2)

| Item | Hasil |
|---|---|
| `python -m eval.ragas_eval --check-judge` | **LULUS** — Google AI Studio langsung: LLM **`gemini-3.5-flash-lite`** (`0,92 s`, menggantikan `gemini-2.5-flash` `404` & `gemini-3.8-flash` `503`) + Embeddings **`models/gemini-embedding-001`** (`dim=3072`, menggantikan `models/text-embedding-004` `404`) |
| `python scripts/check_ragas_eval.py --offline` | **LULUS** (`10,94 s`, seluruh 4 pemeriksaan A–D: dataset 30 Q&A, isolasi retrieval BBCA/BMRI 0 kontaminasi, checkpoint JSONL/CSV + detektor NaN, agregasi JSON + 2 PNG 300 DPI) |
| *Smoke test* `--smoke 3` & evaluasi penuh 30/30 | **LULUS** (`30/30` Q&A di `results/ragas_runs.jsonl` & `results/ragas_scores.csv`, **`0` nilai `NaN`**, `ref_page_hit = 20/30` / `66,7%`, rata-rata generasi `3,06 s` & `5.971` tok/soal) |

### B. Hasil Skenario 1 — Skor RAGAS 30 Q&A (`results/ragas_scores.csv`, `results/ragas_summary.json`)

| Metrik RAGAS | Keseluruhan (30 Q&A) | BBCA (20 Q&A — Dev) | BMRI (10 Q&A — Uji) | Target `≥ 0,80` |
|---|---:|---:|---:|---|
| **Faithfulness** | **0,8453** (±0,2036) | 0,8541 | 0,8276 | ✅ **LOLOS** (`21/30` ≥ 0,80) |
| **Answer Relevancy** | **0,8380** (±0,1619) | 0,8715 | 0,7712* | ✅ **LOLOS** (`27/30` ≥ 0,80) |
| **Context Precision** | **0,3250** (±0,4014) | 0,4160 | 0,1428 | ⚠️ Di bawah target (`7/30` ≥ 0,80) |
| **Context Recall** | **0,6833** (±0,3671) | 0,7583 | 0,5333 | ⚠️ Di bawah target (`15/30` ≥ 0,80) |

*\*Tanpa 1 outlier `qa20` (`R=0,000` karena penalti noncommittal saat sistem jujur menyatakan 2/3 pos tidak ada di top-5 meski `Faithfulness=1,000`), `Answer Relevancy` mencapai **0,8669** (keseluruhan, `n=29`) dan **0,8569** (BMRI, `n=9`).*

### C. Breakdown per Tipe Pertanyaan & Analisis Error (Langkah 4 — Bahan Sub-bab 4.5)

| Tipe Pertanyaan (`n`) | Faithfulness | Answer Relevancy | Context Precision | Context Recall | Catatan Error Utama (`results/ragas_error_analysis.md`) |
|---|---:|---:|---:|---:|---|
| Faktual 1-hop (`12`) | **0,9167** | 0,7907 *(0,8626 tanpa `qa20`)* | 0,5056 | 0,7083 | 1 outlier penalti *noncommittal* (`qa20`); retrieval miss parsial pada soal 2–3 akun sekaligus (`qa04`, `qa05`, `qa17`); paradoks `qa02` (`P=0,000` meski `C=1,000`, `F=1,000`). |
| Multi-hop (`8`) | 0,7049 | **0,8766** | 0,1500 | 0,5417 | 1 kueri datar `k=5` kesulitan mengambil 3–4 tabel berbeda sekaligus (terutama BMRI 4.007 chunk: `qa24`, `qa25`), memicu klaim rumus umum buku teks (`qa09`, `qa22`, `qa24`). |
| Komparatif (`6`) | **0,8623** | **0,8599** | 0,0942 | 0,6945 | Referensi komposit lintas 3 tahun (`9` chunk) dinilai sangat ketat per-chunk oleh `LLMContextPrecisionWithReference` (`qa12`, `qa13`, `qa26`: `C=1,000` namun `P=0,000–0,143`). |
| Kontekstual (`4`) | **0,8865** | **0,8702** | 0,4792 | **0,8750** | Terkuat (3/4 metrik lolos `≥ 0,80`); hanya `qa29` kehilangan narasi penyebab beban penyisihan (`C=0,500`, `P=0,000`). |

> **Status Minggu 17–18 (`17.1`–`17.7`):** ✅ **SELESAI (01-12-2026)** — Seluruh artefak Skenario 1 (`results/ragas_runs.jsonl`, `results/ragas_scores.csv`, `results/ragas_summary.json`, `results/ragas_error_analysis.md`, `results/ragas_chart.png`, `results/ragas_breakdown_chart.png`) lengkap dan siap dipakai di **Sub-bab 4.5**. Lanjut ke **Minggu 19 — Skenario 2: Akurasi Rasio (MAPE 5× run)**!
