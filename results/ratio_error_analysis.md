# Analisis Error Skenario 2 — Evaluasi Akurasi Rasio MAPE 5× Run (Tugas `19.5`)

- **Tanggal evaluasi:** 02-12-2026
- **Protokol (`19.1`–`19.4`):** **6 rasio** (`CAR`, `ROA`, `ROE`, `NIM`, `NPL`, `LDR`) × **3 tahun (`2023–2025`)** × **5 run independen** per emiten via skrip langsung (`eval/ratio_eval.py`, tanpa antarmuka Telegram, tanpa Tavily/Reporting) menggunakan `openai/gpt-oss-120b` (`openrouter`, `temperature=0.0`, `reasoning_effort="low"` untuk ekstraksi) + `PythonAstREPLTool` deterministik.
- **Prinsip Pelaporan (`19.1b`):** Hasil **BBCA (emiten pengembangan)** dan **BMRI (emiten uji lintas bank — klaim utama)** dilaporkan terpisah dengan 1 formula baku tunggal SEOJK No. 9/SEOJK.03/2020 (`seojk_unified`), disertai dekomposisi **Lapis 1 GT (`0` token)** vs **Lapis 2 E2E (5× run)** dan analisis sensitivitas `after_tax_nim_ending` (`0` token tambahan).
- **Perhitungan MAPE yang Ketat:** Setiap `AE`/`APE` tahunan dihitung dari rata-rata galat absolut tiap run valid (`mean(|v_k − r| / r × 100%)`), **bukan** dari `|mean(v) − r|`, sehingga galat berlawanan tanda antar-run tidak pernah saling meniadakan.

---

## 1. Ringkasan Dekomposisi Lapis 1 (Formula GT) vs Lapis 2 (E2E 5× Run)

### A. BBCA — Emiten Pengembangan (`5` run independen: rata-rata `50,58 ± 3,76 s`, `121.009` tok/run, `0` error ekstraksi)

| Rasio | Terhitung | Lapis 1 GT MAPE | Lapis 2 MAE (`pp`) | Lapis 2 MAPE (`%`) | Std MAPE Antar-Run | Delta (`L2−L1`) | Klasifikasi |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| **CAR** | 15/15 | 0,01% | 0,003 | **0,01%** | 0,00% | +0,00 pp | Sangat Akurat |
| **ROA** | 15/15 | 21,86% | 0,886 | **23,32%** | 0,00% | +1,46 pp | Kurang Akurat *(fn.9 PAT: **0,66%**)* |
| **ROE** | 15/15 | 1,08% | 0,453 | **1,89%** | 0,00% | +0,81 pp | Sangat Akurat |
| **NIM** | 15/15 | 8,63% | 0,132 | **2,35%** | 0,00% | −6,28 pp | Akurat |
| **NPL** | 15/15 | 3,02% | 0,029 | **1,66%** | 0,50% | −1,36 pp | Sangat Akurat |
| **LDR** | 15/15 | 3,11% | 2,111 | **2,81%** | 0,09% | −0,30 pp | Akurat |
| **Rata-rata / Lolos `<5%`** | **90/90 (100%)** | `6,29%` (`4/6`) | — | **`5,34%` (`5/6`)** | — | — | *(Sensitivitas fn.9: **`1,66%`**, **`6/6`**)* |

### B. BMRI — Emiten Uji Lintas Bank / Klaim Utama (`5` run independen: rata-rata `75,75 ± 3,37 s`, `143.343` tok/run)

| Rasio | Terhitung | Lapis 1 GT MAPE | Lapis 2 MAE (`pp`) | Lapis 2 MAPE (`%`) | Std MAPE Antar-Run | Delta (`L2−L1`) | Klasifikasi |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| **CAR** | 15/15 | 0,01% | 0,001 | **0,01%** | 0,00% | +0,00 pp | Sangat Akurat |
| **ROA** | 6/15 | 3,00% | 2,495 | **63,38%** | 15,26% | +60,38 pp | Kurang Akurat |
| **ROE** | 12/15 | 4,32% | 1,395 | **5,71%** | 1,35% | +1,39 pp | Kurang Akurat *(2023–24: 3,84–4,25%)* |
| **NIM** | 0/15 | 1,09% | N/A | **N/A** | N/A | N/A | Tidak Terhitung (`insufficient_data`) |
| **NPL** | 11/15 | 0,51% | 0,324 | **31,80%** | 20,25% | +31,29 pp | Kurang Akurat *(2024–25: 0,65–0,82%)* |
| **LDR** | 11/15 | 0,69% | 17,062 | **19,62%** | 12,47% | +18,93 pp | Kurang Akurat *(2024–25: 0,76–1,18%)* |
| **Rata-rata / Lolos `<5%`** | `55/90` (61,1%) | **`1,60%` (`6/6`)** | — | **`24,10%` (`1/6`)** | — | — | *(Error murni dari ekstraksi, bukan formula)* |

---

## 2. Bedah Akar Masalah Setiap Rasio dengan `MAPE > 5%` atau `Tidak Terhitung`

### Kasus 1 — BBCA `ROA` (`23,32%`, `15/15`, `RunStd = 0,00%`) → **Kategori (a): Perbedaan Definisi Akuntansi (Bukan Error Ekstraksi)**
- **Bukti Lapis 1 vs Lapis 2:** Lapis 1 GT (dari angka resmi Excel) sudah mencatat **`21,86%`** (`2023: 22,79%`, `2024: 22,43%`, `2025: 20,36%`), dan Lapis 2 E2E hanya bergeser `+1,46 pp` menjadi **`23,32%`** dengan varians **`0,00%`** di kelima run (`4,44%`, `4,86%`, `4,77%` vs resmi `3,60%`, `3,90%`, `3,90%`).
- **Akar masalah:** Sesuai **SEOJK No. 9/SEOJK.03/2020**, formula baku tunggal sistem menghitung `ROA = Laba Sebelum Pajak (PBT) / Rata-rata Total Aset` (terbukti akurat `3,00%` pada Lapis 1 BMRI). Namun BCA pada **Catatan Kaki 9 tabel Rasio Keuangan** secara eksplisit menghitung ROA resmi dari **Laba Setelah Pajak (PAT)** — selisih beban pajak penghasilan (~20%) menimbulkan rasio sistematis `PBT/PAT ≈ 1,24×`.
- **Verifikasi sensitivitas (`0` token tambahan):** Dari `extracted_data` 5 run yang identik, mode `after_tax` menurunkan `ROA` BBCA dari `23,32%` menjadi **`0,66%` (Sangat Akurat, `RunStd = 0,00%`)**, membawa seluruh **6/6 rasio BBCA lolos `< 5%`** (rata-rata **`1,66%`**).

---

### Kasus 2 — Kegagalan Validasi *Strict JSON Schema* Groq (`HTTP 400: source_pages expected array, got null`) → **Penyebab Utama Hilangnya Data & Variabilitas Stokastik BMRI**
- **Temuan forensik kunci:** Pada `results/ratio_runs.jsonl`, tercatat **`16` kejadian `HTTP 400`** di seluruh 5 run BMRI (berbanding **`0`** di BBCA) dengan pesan *upstream* Groq identik:
  > `jsonschema: '/items/<k>/source_pages' does not validate with .../type: expected array, but got null`
- **Distribusi kejadian:** `bmri_2024/consolidated_highlights/followup` (`5/5` run), `bmri_2025/consolidated_highlights` (`4/5` run), `bmri_2025/parent_income_bank` (`4/5` run), `bmri_2024/parent_loans_deposits` (`3/5` run), dan `bmri_2023/consolidated_highlights/followup` (`1/5` run).
- **Mekanisme kegagalan:** Ketika 1 akun dalam batch ekstraksi berstatus `not_found`, `gpt-oss-120b` mengisi `"source_pages": null` alih-alih `[]`. Validasi *strict JSON schema* di sisi penyedia menolak **seluruh batch**, mengakibatkan metrik lain yang sebenarnya ada di halaman tersebut ikut jatuh ke `parse_error`.
- **Dampak terukur pada rasio BMRI:**
  - **`BMRI ROE` (`5,71%`, `12/15`, `RunStd = 1,35%`):** Pada `2023` (`5/5`, `4,25%`, `std 0,00%`) dan `2024` (`5/5`, `3,84%`, `std 0,00%`) seluruhnya **Akurat `< 5%`**. Namun pada `2025`, `bmri_2025/parent_income_bank` kena `HTTP 400` di 4/5 run; hanya 2/5 run berhasil menghitung `ROE 2025` (`r2` memakai `net_income_bank` hal. `1460–1461` yang 0,00% error → `22,02%`, APE `4,86%`; sedangkan `r4` mengalami *fallback* ke laba konsolidasian hal. `347` `Rp 61.346.133 juta` → `26,22%`, APE `13,24%`), mendorong rata-rata 3 tahun dari `4,04%` melewati ambang tipis ke `5,71%`.
  - **`BMRI ROA 2025` (`0/5`, `insufficient_data`):** Akibat `HTTP 400` pada `parent_income_bank` (4/5 run) dan `not_found` pada 1 run sisanya (`r2`), `profit_before_tax_bank[2025]` kosong di seluruh 5 run.
  - **`BMRI LDR & NPL 2024` (`2/5` run terhitung):** Pada 2 run yang tidak kena `HTTP 400` (`r1`, `r3`), ekstraksi `gross_loans_bank` (`Rp 1.310.779.402 juta`, hal. `1714`) dan `deposits_bank` (`Rp 1.326.887.854 juta`, hal. `1715–1716`) **0,00% error**, menghasilkan **`NPL 2024 = 0,82%`** dan **`LDR 2024 = 0,76%`** (keduanya **Sangat Akurat**!).

---

### Kasus 3 — BMRI `ROA` (`63,38%`, `6/15`, `RunStd = 15,26%`) → **Kategori (b)+(c): Salah Baris 2023 + Mismatch Basis Induk/Konsolidasian 2024 + `HTTP 400` 2025**
- **Lapis 1 GT = `3,00%` (Akurat)** → mengonfirmasi 100% bahwa formula SEOJK tepat untuk BMRI; seluruh `+60,38 pp` berasal dari 3 masalah ekstraksi yang berbeda tiap tahunnya:
  1. **`2023` (`1/5` run, `0,005%` vs resmi `4,03%`, APE `99,88%`):** Pada Laporan Laba Rugi Entitas Induk BMRI 2023 (hal. `1506–1507`), di **5/5 run** model secara sistematis mengekstrak `profit_before_tax_bank = Rp 98.094 juta` (baris sub-pos kecil bukan-operasional yang berdekatan) alih-alih `Rp 62.787.209 juta` (`-99,84%`). Di 4/5 run `total_assets` juga kosong sehingga ditolak; hanya `r4` menemukan `total_assets` konsolidasian (hal. `1072, 1077`) lalu menghitung `98.094 / 2.083.382.068 = 0,005%`.
  2. **`2024` (`5/5` run, `2,63% ± 0,06%` vs resmi `3,59%`, APE `26,87%`):** Pembilang `profit_before_tax_bank` diekstrak **0,00% error di 5/5 run** (`Rp 63.026.222 juta`, hal. `1718`)! Namun karena `total_assets_bank[2024]` (`Rp 1.877.321.726 juta`) tidak ditemukan (`not_found`/`parse_error` di 5/5 run), urutan kandidat `analyst.py` melakukan *fallback* ke `total_assets` **konsolidasian** (`hal. 30`, ~Rp 2,42 kuadriliun — ~29% lebih besar dari aset bank induk!). Pembagian **pembilang bank induk / penyebut konsolidasian** menghasilkan penurunan sistematis ~`27%` (`2,63%` vs `3,59%`).
  3. **`2025` (`0/5` run, `insufficient_data`):** `total_assets_bank[2025]` berhasil diambil dengan tepat di 4/5 run (`Rp 2.228.096.582 juta`, hal. `1456`), namun `profit_before_tax_bank[2025]` gagal karena `HTTP 400` (Kasus 2).

---

### Kasus 4 — BMRI `NPL` (`31,80%`, `11/15`, `RunStd = 20,25%`) & `LDR` (`19,62%`, `11/15`, `RunStd = 12,47%`) → **Kategori (b): Salah Pilih Tabel/Baris Terpusat pada BMRI 2023**
- **Lapis 1 GT sangat rendah:** `NPL = 0,51%` dan `LDR = 0,69%` (**Sangat Akurat**).
- **Akurasi 2024 & 2025 sudah Sangat Akurat `< 1,2%`:**
  - `NPL 2024`: `0,962%` vs `0,97%` (**APE `0,82%`**, `std 0,00%`, `npl_amount_bank` hal. `428` tepat `0,00%` di 5/5 run);
  - `NPL 2025`: `0,954% ± 0,013%` vs `0,96%` (**APE `0,65%`**, `5/5` run, hal. `354` & `1456`);
  - `LDR 2024`: `98,79%` vs `98,04%` (**APE `0,76%`**, `std 0,00%`, hal. `1714–1716`);
  - `LDR 2025`: `89,97% ± 1,28%` vs `88,92%` (**APE `1,18%`**, `5/5` run, hal. `1456–1458`).
- **Seluruh lonjakan MAPE terkonsentrasi di tahun `2023`:**
  - **`gross_loans_bank[2023]` (`4/5` run, APE `55,74%`):** Model secara sistematis mengambil angka `Rp 1.691.043.965 juta` dari tabel Catatan hal. `852` (bukan kredit bruto entitas induk Neraca hal. `1502` sebesar `Rp 1.085.787.427 juta`). Bersama `deposits_bank[2023]` yang **0,00% error** (`Rp 1.242.145.598 juta`, hal. `1503`), hal ini langsung menghasilkan **`LDR 2023 = 136,14%`** vs resmi `86,75%` (**APE `56,93%`**).
  - **`npl_amount_bank[2023]` (`5/5` run, galat bipolar stokastik di hal. `380`):** Pada tabel kualitas aset hal. `380`, model berosilasi antara 2 baris salah yang berdekatan: **`Rp 345.367 juta`** pada `r1, r5` (sub-pos kecil → `NPL = 0,020%`, APE `98,0%`) vs **`Rp 32.749.796 juta`** pada `r2, r3, r4` (agregat kategori lebih luas → `NPL = 1,937%`, APE `89,9%`), bukannya GT `Rp 10.999.536 juta`. Kasus bipolar ini **membuktikan secara langsung nilai metodologis 5× run (`19.1`)**: rata-rata mentah kedua galat (`0,98%`) hampir menyentuh nilai resmi (`1,02%`), padahal setiap run individu meleset `90–98%` (`APE per-run = 93,94%`, `std = 1,11 pp`).

---

### Kasus 5 — BMRI `NIM` (`N/A`, `0/15`, `Tidak Terhitung`) → **Kategori (d): Penolakan Jujur Anti-Halusinasi (`insufficient_data`)**
- **Lapis 1 GT = `1,09%` (Sangat Akurat)** ketika komponen `earning_assets` dijumlahkan manual dari beberapa akun neraca produktif pada workbook Excel.
- **Perilaku Lapis 2 E2E:** Berbeda dengan BCA yang mencetak baris eksplisit *"Total Aset Produktif"* di tabel MD&A, laporan tahunan BMRI 2022–2025 tidak menyajikan satu baris total eksplisit tersebut. Akibatnya `Extraction Agent` mengembalikan `status = not_found` di `15/15` titik (`earning_assets`), dan pagar validasi `11.4` pada `Financial Analyst Agent` **menolak menghitung `NIM` secara konsisten (`0/15`, `insufficient_data`)** alih-alih mengarang angka.

---

## 3. Kesimpulan Generalisasi Lintas Bank & Rekomendasi Bab 5

1. **Formula & Perhitungan Deterministik Tervalidasi Lintas Bank:** Lapis 1 GT BMRI mencapai **`6/6` rasio `< 5%` (rata-rata `1,60%`)** dan Lapis 2 BBCA mencapai **`5/6` `< 5%`** (SEOJK baku) / **`6/6` `< 5%` (`1,66%`)** (sensitivitas fn.9) dengan stabilitas `RunStd ≤ 0,50%` pada seluruh rasio.
2. **Kesenjangan Generalisasi BBCA (`5,34%`) vs BMRI (`24,10%`) Berasal 100% dari Ekstraksi pada Dokumen Bervolume Besar (~1.720 Halaman / `4.007` Chunk):** Meski kode 100% bebas *hardcode* emiten, dokumen BMRI yang 2,5× lebih besar memicu 3 sumber kegagalan spesifik: (i) `16×` penolakan `HTTP 400` skema `source_pages: null` pada Groq; (ii) salah pilih baris/halaman pada laporan `2023` (`hal. 380, 852, 1506`); dan (iii) *fallback* lintas-basis (`PBT` induk ÷ `Total Aset` konsolidasian pada `ROA 2024`).
3. **Peningkatan Konkret untuk Penelitian Lanjutan (Bab 5 — Tanpa Mengubah Sistem Pasca GATE 5):**
   - Menjadikan field `source_pages: list[int] | None = None` pada skema ekstraksi + normalisasi `None → []` untuk menghilangkan 100% kegagalan `HTTP 400` batch pada Groq;
   - Menambahkan penjaga kesetaraan basis (*basis-consistency guard*) di `analyst.py` agar pembilang entitas induk (`*_bank`) tidak pernah dibagi penyebut konsolidasian (`total_assets`) tanpa peringatan atau penolakan;
   - Menambahkan *cross-encoder reranker* (`BAAI/bge-reranker-v2-m3`, selaras dengan temuan Skenario 1) untuk meningkatkan presisi pemilihan tabel Neraca/Laba Rugi Entitas Induk pada laporan tahunan >1.500 halaman.
