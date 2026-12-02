# Panduan Rinci Minggu 19 — Skenario 2: Evaluasi Akurasi Rasio (MAPE 5× Run)

Memasuki **Skenario 2 (Bulan 5 — Pengujian)** setelah **Skenario 1 (RAGAS 30 Q&A)** tuntas pada
Minggu 17–18. Minggu 19 menguji **akurasi dan kestabilan kuantitatif perhitungan 6 rasio keuangan
perbankan (`CAR`, `ROA`, `ROE`, `NIM`, `NPL`, `LDR`)** pada periode **2023–2025** terhadap rasio
resmi OJK/laporan tahunan dalam **`data/ground_truth.xlsx`**, dijalankan sebanyak **5 run independen**
per emiten pada **BBCA (emiten pengembangan)** dan **BMRI (emiten uji lintas bank)**.

> **Target kelulusan Minggu 19 (`19.1`–`19.6`):**
> 1. **`eval/ratio_eval.py`** menjalankan **6 rasio × 3 tahun (`2023–2025`) × 5 run independen**
>    melalui skrip langsung (*bukan* lewat Telegram) untuk **BBCA** dan **BMRI**, menyimpan seluruh
>    hasil mentah per run secara *resumable* di **`results/ratio_runs.jsonl`** (`19.1`);
> 2. Hasil dilaporkan **TERPISAH** antara **BBCA (pengembangan)** dan **BMRI (uji)** — klaim utama
>    generalisasi skripsi didasarkan pada **BMRI** (`19.1b`);
> 3. Statistik per rasio & per `rasio × tahun` terhitung lengkap: **`mean`**, **`std`** (antar 5 run),
>    **`MAE` (`pp`)**, **`MAPE` (`%`)**, dan laju kelengkapan (`n_ok / 5` atau `n_ok / 15`) di
>    **`results/ratio_eval_summary.json`** (`19.2`);
> 4. Tabel Bab 4 lengkap berformat `rasio | tahun | nilai_sistem (mean ± std) | nilai_referensi | AE | APE`
>    tersimpan di **`results/ratio_eval_table.csv`** dan **`results/ratio_eval_tables.md`** (`19.3`),
>    lengkap dengan klasifikasi proposal (`< 2%` *Sangat Akurat*, `2–5%` *Akurat*, `> 5%` *Kurang
>    Akurat*, `19.4`);
> 5. **Analisis error mendalam** untuk setiap rasio dengan `MAPE > 5%` (atau `tidak_terhitung`)
>    memisahkan error *formula/definisi* (Lapis 1 GT) vs *ekstraksi/variabilitas LLM* (Lapis 2 E2E
>    5× run) terdokumentasi di **`results/ratio_error_analysis.md`** siap **Sub-bab 4.6** (`19.5`);
> 6. Grafik Bab 4 (300 DPI, headless `matplotlib` `Agg`): **`results/ratio_mape_chart.png`** (bar
>    chart MAPE per rasio BBCA vs BMRI + garis ambang `5%` & `2%`) dan
>    **`results/ratio_stability_chart.png`** (kestabilan 5 run / perbandingan Lapis 1 vs Lapis 2)
>    selesai & dicek visual (`19.6`).

Perkiraan kerja: **3–5 hari** (Langkah 0–2: bangun `eval/ratio_eval.py` + `scripts/check_ratio_eval.py --offline`;
Langkah 3: *smoke test* 1 run lalu eksekusi penuh `5 × BBCA` + `5 × BMRI` ≈ 15–20 menit total;
Langkah 4–5: analisis error terstruktur, inspeksi grafik Bab 4.6, isi Lembar Hasil, commit & push
ke branch **`dev`**).

> **Pengingat Disiplin GATE 5 (Feature Freeze):**
> **DILARANG** memodifikasi prompt, parser, atau formula pada `src/agents/extraction.py`,
> `src/agents/analyst.py`, maupun `src/ratio_profiles.py` demi "memperbagus" angka MAPE selama
> pengujian. Seluruh temuan error pada BBCA maupun BMRI (termasuk bila MAPE > 5% atau rasio
> berstatus `insufficient_data`) **wajib dilaporkan apa adanya** dan dibedah jujur pada Sub-bab 4.6
> (`19.5`).

---

## Status gerbang & titik awal

- **GATE 5 (FEATURE FREEZE) AKTIF (sejak 30-11-2026)** dan **Skenario 1 (RAGAS) SELESAI (01-12-2026, commit `74db53f`)**.
- **Ground truth terkunci (`data/ground_truth.xlsx`):**
  - Memuat angka mentah (`raw`) dan rasio resmi OJK/laporan tahunan (`official`) untuk **BBCA** (`2022–2025`) dan **BMRI** (`2022–2025`), dibaca deterministik oleh `src.agents.analyst._load_extracted_from_gt(ticker)`.
  - Sesuai keputusan ruang lingkup (`config.VALIDATED_SECTORS["bank"]["optional"] = ["bbri"]`, mitigasi R12), **BBRI tidak diunduh**; evaluasi Skenario 2 difokuskan pada pasangan wajib **BBCA (pengembangan) vs BMRI (uji)**.
- **Baseline 1-run dari Minggu 11–12 (`eval/ratio_analyst_eval.py` → `results/analyst_eval.json`):**
  - *Lapis 1 (Formula dari GT, 0 token):*
    - **BBCA (`seojk_unified`):** `4/6` < 5% (avg `6,29%`: `ROA 21,86%` karena BCA fn.9 memakai laba setelah pajak, `NIM 8,63%`); pada mode sensitivitas **`after_tax_nim_ending`** → **`6/6` < 5%** (avg `2,25%`).
    - **BMRI (`seojk_unified`):** **`6/6` < 5%** (avg **`1,60%`**: CAR `0,01%`, NPL `0,51%`, LDR `0,69%`, NIM `1,09%`, ROA `3,00%`, ROE `4,31%`).
  - *Lapis 2 (E2E 1 run — belum sah metodologis karena `n_runs = 1`):*
    - **BBCA:** `19` LLM call, `122.659` tok, `59,7 s`; `seojk_unified` `4/6` < 5% (`7,25%`), sensitivitas fn.9 `5/6` < 5% (`3,56%`, hanya `NPL 11,30%` > 5%).
    - **BMRI:** `28` LLM call, `153.717` tok, `106,5 s`; `seojk_unified` `1/6` < 5% (`CAR 0,01%`, `ROE 7,11%`, `LDR 19,41%`, `NPL 30,24%`, `ROA 61,79%` [2/3 tahun], `NIM` jujur `insufficient_data` [0/3 tahun]).
  - **Mengapa 5× run di Minggu 19 krusial:** selain membuktikan kestabilan (`std` antar-run) dan mengeliminasi bias 1 run kebetulan, 5 run independen menunjukkan apakah error BMRI/BBCA bersifat **sistematis** (terjadi di 5/5 run → masalah retrieval/layout PDF) atau **stokastik** (terjadi di 1–2/5 run → non-determinisme LLM).

---

## Keputusan rancangan Minggu 19

### Keputusan 19.A — Formula Baku Tunggal SEOJK + Dekomposisi Error 2-Lapis & Sensitivitas (`19.1b`, `19.5`)

1. **Formula Utama (Klaim Primer Sistem Agnostik-Emiten):**
   - Seluruh run BBCA dan BMRI dievaluasi menggunakan **1 formula seragam SEOJK No. 9/SEOJK.03/2020** (`roa_mode="seojk_pbt"`, `nim_use_average=True`, `allow_ending_fallback=True`) — tanpa `if ticker == ...` di sistem inti.
2. **Dekomposisi Error 2-Lapis (0 Token Tambahan untuk Lapis 1):**
   - **Lapis 1 (Formula GT):** hitung sekali dari `data/ground_truth.xlsx` (`0` token) → mengukur *batas bawah error* yang murni disebabkan definisi/aproksimasi formula (mis. rata-rata 2 titik tahunan `(t-1 + t)/2` vs rata-rata bulanan 12 titik BI/OJK, atau definisi PBT vs PAT).
   - **Lapis 2 (End-to-End 5× Run):** jalankan `extract_metrics()` + `analyze_ratios()` sebanyak **5 run independen** per emiten → selisih `MAPE_L2 − MAPE_L1` secara kuantitatif mengisolasi **kontribusi error ekstraksi LLM**!
3. **Analisis Sensitivitas Transparan (`after_tax_nim_ending`, 0 Token Tambahan):**
   - Dari `extracted_data` 5 run yang **sama persis**, hitung pula mode `after_tax_nim_ending` (`roa_mode="after_tax"`, `nim_use_average=False`) dan simpan di bagian terpisah dalam `results/ratio_eval_summary.json` untuk membuktikan di Sub-bab 4.6 bahwa gap `ROA` BBCA (~22%) berasal dari perbedaan definisi catatan kaki 9 BCA (Laba Setelah Pajak) terhadap baku SEOJK (Laba Sebelum Pajak).

### Keputusan 19.B — Cakupan Eksekusi Per Run & Independensi 5 Run (`19.1`)

- Setiap run menjalankan cabang inti **`Extraction Agent` (`ext.extract_metrics` 15 metrik × 2023–2025 + 4 metrik pembanding 2022 dari dokumen 2023) → `Financial Analyst Agent` (`an.analyze_ratios` berbasis `PythonAstREPLTool`)**, **tanpa** memanggil Tavily Market Observer maupun Reporting Agent:
  - Menghemat 100% kuota Tavily dan ~20% token LLM;
  - Mengukur akurasi rasio secara murni tanpa gangguan jaringan eksternal;
  - Identik secara matematis dengan keluaran rasio pada `src/agents/graph.py` (karena `market` dan `reporting` tidak pernah memodifikasi `ratios`).
- **Independensi 5 Run (Wajib Sah Metodologis):**
  - Run `1..5` **wajib** memanggil LLM secara terpisah dan segar (`0` pemakaian ulang cache ekstraksi antar-run).
  - Jeda antar kelompok ekstraksi (`--delay 0.5`) dan jeda antar-run (`--run-delay 2.0`) menjaga kestabilan OpenRouter/Groq tanpa rate-limit.
  - **Estimasi sumber daya penuh (10 run = 5 BBCA + 5 BMRI):** `~235` panggilan LLM, `~1,38 juta` token OpenRouter (estimasi biaya `~$0,25–0,50`), durasi total **`~14–18 menit`**.

### Keputusan 19.C — Arsitektur 2-Tahap Resumable (`--run` → `--report`)

Agar tahan putus koneksi dan hemat biaya bila terjadi gangguan di run ke-7 atau ke-8:

1. **Tahap 1 (`--run`):** jalankan `(ticker, run_id)` untuk `run_id = 1..5` (BBCA lalu BMRI, atau per emiten via `--ticker bbca` / `--ticker bmri`). Setiap selesai **1 run penuh**, langsung simpan 1 objek JSON ke **`results/ratio_runs.jsonl`** (kunci unik `"{ticker}_r{run_id}"` → bila terhenti, jalankan ulang perintah yang sama dan run yang sudah selesai otomatis dilewati!).
2. **Tahap 2 (`--report`):** baca `results/ratio_runs.jsonl` (0 panggilan API LLM!) → hitung seluruh statistik Lapis 1 & Lapis 2 (5 run), hasilkan:
   - **`results/ratio_eval_summary.json`** (agregat lengkap terpisah BBCA vs BMRI, per rasio, per tahun, dekomposisi Lapis 1 vs Lapis 2, sensitivitas `after_tax_nim_ending`, dan statistik telemetri waktu/token);
   - **`results/ratio_eval_table.csv`** & **`results/ratio_eval_tables.md`** (tabel Bab 4 exact format `19.3`: `rasio | tahun | nilai_sistem (mean ± std) | nilai_referensi | AE | APE | klasifikasi`);
   - **`results/ratio_mape_chart.png`** & **`results/ratio_stability_chart.png`** (2 grafik 300 DPI siap cetak Bab 4, `19.6`).

### Keputusan 19.D — Definisi Statistik Multi-Run & Klasifikasi Proposal (`19.2`–`19.4`)

Untuk setiap pasangan `(ticker, rasio, tahun)` dengan himpunan nilai valid dari 5 run $V = \{v_1, \dots, v_m\}$ ($0 \le m \le 5$) dan nilai referensi resmi $r > 0$:

- **Nilai sistem:** $\bar{v} = \text{mean}(V)$, $s = \text{stdev}(V)$ (bila $m \ge 2$, else `0,0`; bila $m = 0$ → `N/A` / `tidak_terhitung`).
- **Error per `(rasio, tahun)` (dari `mean` 5 run serta rata-rata per-run):**
  - $\text{AE}_{\text{mean}} = |\bar{v} - r|$ (dalam *percentage points*, `pp`) dan $\text{APE}_{\text{mean}} = \frac{|\bar{v} - r|}{r} \times 100\%$ — ditampilkan pada tabel `19.3` sejajar kolom `nilai_sistem (mean ± std)` & `nilai_referensi` sehingga konsisten jika dicek manual oleh penguji!
  - Di samping itu, catat pula **rata-rata `APE` seluruh titik run valid** ($\text{MAPE}_{\text{all-runs}} = \frac{1}{N_{\text{ok}}} \sum_{t,k} \frac{|v_{t,k} - r_t|}{r_t} \times 100\%$) beserta `MAPE_std` antar 5 run di `ratio_eval_summary.json` — sehingga pembaca melihat baik akurasi rata-rata maupun penyebaran error antar-run!
- **Klasifikasi Proposal (Tabel 3.2, `19.4`):**
  - `MAPE < 2,0%` → **Sangat Akurat**
  - `2,0% ≤ MAPE ≤ 5,0%` → **Akurat**
  - `MAPE > 5,0%` → **Kurang Akurat**
  - `n_ok == 0` → **Tidak Terhitung (`insufficient_data`)** *(jujur menolak menghitung daripada mengarang angka — dicatat tersendiri dan tidak dihitung sebagai `0%`!)*

---

## Langkah 0 — Prasyarat & Verifikasi Kesiapan (`0` Token) · 5 menit

Pastikan environment, ground truth, dan indeks ChromaDB siap sebelum memulai 10 run:

```powershell
python -m src.config
python -m eval.ratio_analyst_eval --all --layer1-only
```

Yang diperiksa:
1. `OPENROUTER_API_KEY` aktif (`Provider LLM: openrouter`, `openai/gpt-oss-120b`);
2. Lapis 1 GT BBCA dan BMRI berjalan bersih (`0` error) dan angka referensi 6 rasio × 3 tahun terbaca lengkap.

---

## Langkah 1 — Bangun Evaluator Multi-Run (`eval/ratio_eval.py`, `19.1`–`19.6`) · ½ hari

Bangun **`eval/ratio_eval.py`** (tetap mempertahankan `eval/ratio_analyst_eval.py` dari Minggu 11–12 agar reproduksibilitas tetap utuh) dengan komponen berikut:

1. **`run_single_evaluation(ticker, run_id, delay)`:**
   - Memanggil `ext.extract_metrics(ticker, years=[2023, 2024, 2025], gate4_only=False, delay_between_groups=delay)` dan `ext.extract_metrics(ticker, years=2022, source_doc_year=2023, metric_keys=COMPARATIVE_2022_METRICS, delay_between_groups=delay)`.
   - Menjalankan `an.analyze_ratios(..., roa_mode="seojk_pbt", nim_use_average=True, allow_ending_fallback=True)` (mode utama `seojk_unified`) **dan** `an.analyze_ratios(..., roa_mode="after_tax", nim_use_average=False, allow_ending_fallback=True)` (mode sensitivitas `after_tax_nim_ending`).
   - Menyimpan record lengkap ke `results/ratio_runs.jsonl` (termasuk `extracted_data` mentah agar setiap error ekstraksi di run mana pun bisa ditelusuri sampai ke nomor halaman & nilai rupiahnya pada Langkah 4!).
2. **`aggregate_ratio_runs(runs, ticker)`:**
   - Menghitung Lapis 1 GT (`seojk_unified` & `after_tax_nim_ending`).
   - Menghitung agregat Lapis 2 lintas `N` run (`N=5`): per `(rasio, tahun)` → `n_ok`, `mean`, `std`, `min`, `max`, `official_pct`, `ae_pp`, `ape_pct`, `ape_per_run_mean`, `ape_per_run_std`, `classification`, `basis_modes`, `missing_counts`.
   - Menghitung ringkasan per rasio (lintas 3 tahun): `n_ok_total / 15`, `mae_pp`, `mape_pct`, `mape_all_runs_pct`, `mape_run_std`, `layer1_mape_pct`, `extraction_delta_mape_pp` (`L2 − L1`), `classification`, `passed_5pct`, serta daftar otomatis **rasio bermasalah (`MAPE > 5%` atau `n_ok < 15`)** lengkap dengan rincian metrik input yang hilang/meleset untuk bahan Langkah 4 (`19.5`).
3. **`export_tables_and_charts(summary)`:**
   - Ekspor **`results/ratio_eval_table.csv`** (kolom standar `19.3`) dan **`results/ratio_eval_tables.md`** (tabel Markdown rapi terpisah BBCA & BMRI siap salin ke Bab 4.6).
   - Render **`results/ratio_mape_chart.png`** (300 DPI): bar chart berdampingan **BBCA (Dev)** vs **BMRI (Uji)** untuk 6 rasio (`CAR`, `ROA`, `ROE`, `NIM`, `NPL`, `LDR`), garis putus-putus merah **Ambang Akurat `5%`**, garis tipis hijau **`2%` (Sangat Akurat)**, pembatasan visual / anotasi rapi untuk batang tinggi (`> 30%`) agar batang `< 5%` tetap terbaca jelas, serta label eksplisit **`N/A`** (bukan `0%`) untuk rasio yang `tidak_terhitung`.
   - Render **`results/ratio_stability_chart.png`** (300 DPI): 2 panel (kiri: **BBCA**; kanan: **BMRI**) membandingkan **Lapis 1 (Formula GT)** vs **Lapis 2 (E2E 5× Run, dengan *error bar* `± std` antar-run)** — langsung memvisualisasikan mana error akibat formula vs mana akibat ekstraksi LLM!
4. **CLI lengkap:**
   ```powershell
   python -m eval.ratio_eval --smoke --ticker bbca        # uji 1 run BBCA ke file sementara / cek alur
   python -m eval.ratio_eval --run --ticker bbca --runs 5 # 5 run independen BBCA (resumable)
   python -m eval.ratio_eval --run --ticker bmri --runs 5 # 5 run independen BMRI (resumable)
   python -m eval.ratio_eval --run --all --runs 5         # keduanya berurutan (resumable)
   python -m eval.ratio_eval --report                     # 0 token: JSON, CSV, MD, & 2 grafik PNG Bab 4
   ```

---

## Langkah 2 — Pemeriksaan Otomatis Offline (`scripts/check_ratio_eval.py`) · 1 jam

Buat **`scripts/check_ratio_eval.py --offline`** (`0` panggilan API LLM) untuk memverifikasi seluruh logika sebelum menghabiskan token 10 run:

- **A.** Verifikasi Lapis 1 GT BBCA & BMRI (`6` rasio × `3` tahun terbaca lengkap, 0 crash);
- **B.** Verifikasi matematika `mean`, `std`, `AE`, `APE`, `MAE`, `MAPE`, klasifikasi `<2% / 2–5% / >5% / tidak_terhitung`, dan penanganan `insufficient_data` (tidak pernah dihitung sebagai `0%` error);
- **C.** Verifikasi checkpoint *resumable* `ratio_runs.jsonl` (simpan & muat ulang tanpa menggandakan key `{ticker}_r{run_id}`);
- **D.** Verifikasi ekspor `ratio_eval_summary.json`, `ratio_eval_table.csv`, `ratio_eval_tables.md`, dan 2 grafik PNG 300 DPI valid (header `\x89PNG\r\n\x1a\n`, ukuran > 10 KB) pada data sintetis 5 run (termasuk kasus ekstrem outlier `> 50%` dan `NIM = N/A`).

---

## Langkah 3 — Eksekusi Penuh 5× Run BBCA & BMRI + Bangun Artefak (`19.1`–`19.4`, `19.6`) · ½ hari

1. Jalankan uji *offline* terlebih dulu:
   ```powershell
   python scripts/check_ratio_eval.py --offline
   ```
2. Jalankan **5 run independen BBCA** lalu **5 run independen BMRI** (resumable per run, estimasi total ~14–18 menit):
   ```powershell
   python -m eval.ratio_eval --run --ticker bbca --runs 5 --delay 0.5
   python -m eval.ratio_eval --run --ticker bmri --runs 5 --delay 0.5
   ```
   *(Catatan: pantau log setiap run — pastikan `bbca_r1..r5` dan `bmri_r1..r5` lengkap `10/10` baris di `results/ratio_runs.jsonl`.)*
3. Jalankan tahap agregasi & grafik (0 token):
   ```powershell
   python -m eval.ratio_eval --report
   ```

---

## Langkah 4 — Analisis Error Mendalam & Inspeksi Grafik Bab 4 (`19.5`–`19.6`) · ½ hari

1. Buka `results/ratio_eval_summary.json`, `results/ratio_eval_tables.md`, dan `results/ratio_runs.jsonl`, lalu bedah secara jujur dan berbasis bukti ke **`results/ratio_error_analysis.md`**:
   - Bandingkan **BBCA (pengembangan)** vs **BMRI (uji)** secara terpisah (`19.1b`) — berapa rasio lolos `< 5%` di masing-masing bank, berapa `avg MAPE`, dan seberapa besar selisih generalisasi;
   - Ukur **konsistensi non-deterministik 5 run**: rasio mana yang memiliki `std ≈ 0` (stabil penuh lintas 5 run) vs rasio mana yang berfluktuasi antar-run;
   - Untuk **SETIAP rasio dengan `MAPE > 5%` atau `tidak_terhitung`**, lakukan **dekomposisi akar masalah** dengan membandingkan angka mentah `extracted_data` di `ratio_runs.jsonl` terhadap `data/ground_truth.xlsx`:
     - *(a) Perbedaan definisi akuntansi* (Lapis 1 sudah `> 5%` → contoh: `ROA` BBCA PBT SEOJK vs PAT fn.9);
     - *(b) Error ekstraksi sistematis* (Lapis 1 `< 5%`, namun Lapis 2 `> 5%` di `≥ 4/5` run → sebutkan persis akun mana yang salah diambil atau `not_found`, halaman yang diambil vs halaman ground truth);
     - *(c) Error ekstraksi stokastik* (hanya meleset di `1–2/5` run → memunculkan `std` besar);
     - *(d) Penolakan jujur (`insufficient_data`)* (contoh: `NIM` BMRI bila `earning_assets` tidak tercantum eksplisit sebagai satu baris total — bukti mekanisme anti-halusinasi bekerja, bukan angka karangan!).
2. Periksa visual **`results/ratio_mape_chart.png`** dan **`results/ratio_stability_chart.png`** — pastikan tidak ada label angka/legenda yang bertabrakan, garis ambang `5%` jelas, dan kasus `N/A` tertampil jujur.

---

## Langkah 5 — Catat Hasil, Verifikasi, & Commit ke Branch `dev` · ½ jam

1. Isi **Lembar hasil** di bawah (A, B, C, D).
2. Centang `19.1`, `19.1b`, `19.2`–`19.6` + tambahkan blok Status Minggu 19 di [ROADMAP.md](ROADMAP.md) dan perbarui [README.md](../README.md).
3. Verifikasi `git status` (pastikan tidak ada `.env` atau file mentah), lalu *commit* & *push* ke branch **`dev`**.

---

## Gerbang (kriteria lolos Minggu 19)

- [x] **19.1** `eval/ratio_eval.py` menjalankan 6 rasio × 3 tahun × **5 run independen** pada **BBCA** dan **BMRI** lewat skrip langsung (`10/10` run tersimpan di `results/ratio_runs.jsonl`; uji offline `scripts/check_ratio_eval.py --offline` LULUS dalam `1,21 s`)
- [x] **19.1b** Laporan **terpisah** BBCA (pengembangan) vs BMRI (uji) tersedia lengkap; klaim utama bertumpu pada BMRI (`results/ratio_eval_summary.json`, `results/ratio_eval_tables.md`)
- [x] **19.2** Statistik per rasio (`mean`, `std`, `MAE`, `MAPE`, `n_ok`, *true* MAPE per-run tanpa peniadaan galat `+`/`-`) terhitung di `results/ratio_eval_summary.json` (Lapis 1 GT + Lapis 2 E2E 5-run + sensitivitas fn.9)
- [x] **19.3** Tabel Bab 4 berformat `rasio | tahun | nilai_sistem (mean ± std) | nilai_referensi | AE | APE` tersimpan di `results/ratio_eval_table.csv` (`72` baris) & `results/ratio_eval_tables.md`
- [x] **19.4** Seluruh rasio diklasifikasikan sesuai proposal (`< 2%` sangat akurat, `2–5%` akurat, `> 5%` kurang akurat, plus `tidak_terhitung` jujur tanpa `0%`)
- [x] **19.5** Analisis error mendalam untuk setiap rasio `MAPE > 5%` / `tidak_terhitung` terdokumentasi berbasis bukti hingga ke nomor halaman & nilai rupiah di `results/ratio_error_analysis.md` (bahan Sub-bab 4.6)
- [x] **19.6** Grafik `results/ratio_mape_chart.png` (+ garis ambang `5%` & `2%`) & `results/ratio_stability_chart.png` (Lapis 1 GT vs Lapis 2 E2E 5× run `± std`, 300 DPI) selesai & dicek visual bebas tumpang tindih

---

## Kalau ada masalah

| Gejala | Penyebab | Perbaikan |
|---|---|---|
| OpenRouter / Groq timeout atau `502` di run ke-`k` | Gangguan sementara jaringan/provider saat 10 run panjang | Jalankan ulang perintah `--run` yang sama — checkpoint `results/ratio_runs.jsonl` otomatis melanjutkan dari run yang belum selesai (dan guard `_is_valid_run_record()` menolak menyimpan run gagal `0` token) |
| `tool_use_failed` / model memanggil tool `python` bawaan | Quirk model reasoning `gpt-oss-120b` | Sudah ditangani otomatis oleh `invoke_with_tool_recovery()` di `src/agents/tools.py`; catat frekuensi retry di telemetri run |
| Satu rasio memiliki `MAPE > 50%` sehingga merusak skala grafik | 1 outlier besar menekan batang rasio `< 5%` ke dasar grafik | Gunakan penanda batas tampilan (*capped axis* `30%` berarsir + label angka asli di atas batang, mis. `63,4%*`) agar garis ambang `5%` & `2%` tetap jelas terbaca |
| Satu rasio `0/5` run terhitung (mis. `NIM` BMRI) | Input wajib berstatus `not_found` → Analyst Agent jujur menolak (`insufficient_data`) | Jangan pernah isi `0%` atau paksa angka; tampilkan eksplisit sebagai `N/A (insufficient_data)` di tabel dan grafik serta bahas sebagai bukti mekanisme anti-halusinasi di `19.5` |

---

## Lembar hasil — terisi lengkap (02-12-2026)

### A. Pemeriksaan Offline & Telemetri 10 Run (Langkah 2 & 3)

| Item | Hasil |
|---|---|
| `python scripts/check_ratio_eval.py --offline` | **LULUS** (`1,21 s`, seluruh 4 pemeriksaan A–D: Lapis 1 GT BBCA/BMRI, klasifikasi proposal, checkpoint 10 run, CSV/MD tabel `19.3`, penolakan jujur `N/A`, & 2 grafik PNG 300 DPI) |
| BBCA — 5 run independen (`results/ratio_runs.jsonl`) | Total `252,9 s` (**rata-rata `50,58 ± 3,76 s`/run**), `605.045` token (`121.009` tok/run), `93` LLM call (`18,6`/run), `0` retry, **`0` error ekstraksi**, `90/90` rasio terhitung (`100%`) |
| BMRI — 5 run independen (`results/ratio_runs.jsonl`) | Total `378,77 s` (**rata-rata `75,75 ± 3,37 s`/run**), `716.714` token (`143.343` tok/run), `146` LLM call (`29,2`/run), `0` rate-limit/tool retry, `55/90` rasio terhitung (`61,1%`; tercatat `16×` `HTTP 400` validasi skema `source_pages: null` dari Groq) |

### B. Ringkasan MAPE per Rasio — BBCA (Pengembangan, 5× Run, Mode Baku SEOJK)

| Rasio | Terhitung (`/15`) | Lapis 1 GT MAPE | Lapis 2 E2E MAE (`pp`) | Lapis 2 E2E MAPE (`%`) | RunStd | Klasifikasi | Sensitivitas fn.9 (Catatan) |
|---|---:|---:|---:|---:|---:|---|---|
| **CAR** | `15/15` | `0,01%` | `0,003` | **`0,01%`** | `0,00%` | ✅ Sangat Akurat | — |
| **ROA** | `15/15` | `21,86%` | `0,886` | **`23,32%`** | `0,00%` | ⚠️ Kurang Akurat | L1 fn.9 `1,68%` → **L2 fn.9 `0,66%`** ✅ |
| **ROE** | `15/15` | `1,08%` | `0,453` | **`1,89%`** | `0,00%` | ✅ Sangat Akurat | — |
| **NIM** | `15/15` | `8,63%` | `0,132` | **`2,35%`** | `0,00%` | ✅ Akurat | L1 ending `4,59%` → L2 ending `2,91%` ✅ |
| **NPL** | `15/15` | `3,02%` | `0,029` | **`1,66%`** | `0,50%` | ✅ Sangat Akurat | — |
| **LDR** | `15/15` | `3,11%` | `2,111` | **`2,81%`** | `0,09%` | ✅ Akurat | — |
| **Rata-rata / Lolos `<5%`** | **`90/90` (`6/6`)** | `6,29%` (`4/6`) | — | **`5,34%` (`5/6`)** | — | — | **Sensitivitas fn.9: `1,66%` (`6/6` <5%)** |

### C. Ringkasan MAPE per Rasio — BMRI (Uji Lintas Bank — Klaim Utama, 5× Run, Mode Baku SEOJK)

| Rasio | Terhitung (`/15`) | Lapis 1 GT MAPE | Lapis 2 E2E MAE (`pp`) | Lapis 2 E2E MAPE (`%`) | RunStd | Klasifikasi | Diagnosis Singkat Error (`results/ratio_error_analysis.md`) |
|---|---:|---:|---:|---:|---:|---|---|
| **CAR** | `15/15` | `0,01%` | `0,001` | **`0,01%`** | `0,00%` | ✅ Sangat Akurat | 100% eksak & deterministik lintas 5 run |
| **ROA** | `6/15` | `3,00%` | `2,495` | **`63,38%`** | `15,26%` | ⚠️ Kurang Akurat | Salah baris PBT 2023 (`hal. 1506–1507`), *fallback* aset konsolidasian 2024 (`26,87%`), `HTTP 400` 2025 (`0/5`) |
| **ROE** | `12/15` | `4,32%` | `1,395` | **`5,71%`** | `1,35%` | ⚠️ Kurang Akurat tipis | `2023` (`4,25%`) & `2024` (`3,84%`) Akurat; `2025` terganggu `HTTP 400` (`2/5` run, `r4` *fallback* laba konsolidasian) |
| **NIM** | `0/15` | `1,09%` | `N/A` | **`N/A`** | `N/A` | ⬜ Tidak Terhitung | `earning_assets` tidak tercetak 1 baris total di PDF BMRI → penolakan jujur `insufficient_data` |
| **NPL** | `11/15` | `0,51%` | `0,324` | **`31,80%`** | `20,25%` | ⚠️ Kurang Akurat | `2024` (`0,82%`) & `2025` (`0,65%`) Sangat Akurat; galat bipolar 2023 (`0,02%` vs `1,94%`, hal. `380` & `852`) |
| **LDR** | `11/15` | `0,69%` | `17,062` | **`19,62%`** | `12,47%` | ⚠️ Kurang Akurat | `2024` (`0,76%`) & `2025` (`1,18%`) Sangat Akurat; error terpusat di kredit bruto 2023 (`hal. 852`, `56,93%`) |
| **Rata-rata / Lolos `<5%`** | `55/90` (`4/6` thn penuh) | **`1,60%` (`6/6`)** | — | **`24,10%` (`1/6`)** | — | — | Gap murni dari ekstraksi dokumen ~1.720 hal. (`4.007` chunk) + `16× HTTP 400` skema `source_pages` |

### D. Ringkasan Temuan Utama untuk Sub-bab 4.6 (`19.5`)

- **Validitas formula & kestabilan sangat tinggi:** Lapis 1 GT BMRI lolos **`6/6` rasio `< 5%` (`1,60%`)** membuktikan formula SEOJK akurat lintas bank, dan Lapis 2 BBCA mencapai **`5/6` `< 5%`** (SEOJK) / **`6/6` `< 5%` (`1,66%`)** (sensitivitas fn.9) dengan `RunStd ≤ 0,50%` di semua rasio (`0,00%` pada `CAR`, `ROA`, `ROE`, `NIM`).
- **Akar masalah kesenjangan generalisasi BMRI (`24,10%`) terpetakan tuntas:** (1) `16×` penolakan *strict JSON schema* Groq (`HTTP 400: source_pages expected array, got null`) yang menggugurkan batch ekstraksi `2024–2025`; (2) salah pilih baris/halaman pada laporan `2023` (`hal. 380, 852, 1506–1507`), padahal pada `2024–2025` rasio `CAR` (`0,00–0,01%`), `NPL` (`0,65–0,82%`), dan `LDR` (`0,76–1,18%`) sangat akurat; (3) *fallback* lintas-basis (`PBT` induk ÷ `Total Aset` konsolidasian pada `ROA 2024`); dan (4) penolakan jujur `NIM` (`0/15` `insufficient_data`) saat baris total aset produktif absen.
- **Pembuktian nilai metodologis 5× run:** Kasus bipolar `NPL BMRI 2023` (`0,020%` vs `1,937%`) menunjukkan bahwa pengukuran *true* MAPE per-run + `std` antar-run wajib dilakukan agar galat `+`/`-` tidak saling meniadakan.

> **Status Minggu 19 (`19.1`–`19.6`):** ✅ **SELESAI (02-12-2026)** — Seluruh artefak Skenario 2 (`results/ratio_runs.jsonl`, `results/ratio_eval_summary.json`, `results/ratio_eval_table.csv`, `results/ratio_eval_tables.md`, `results/ratio_error_analysis.md`, `results/ratio_mape_chart.png`, `results/ratio_stability_chart.png`) lengkap dan siap dipakai di **Sub-bab 4.6**. Lanjut ke **Minggu 20 — Skenario 3: Perbandingan Multi-Agent vs Single-Agent**!
