# Tabel Hasil Skenario 2 — Evaluasi Akurasi Rasio (MAPE 5× Run, Tugas `19.3`–`19.4`)

- **Model sistem:** `openai/gpt-oss-120b` (`openrouter`, `temperature=0.0`)
- **Periode:** `2023–2025` | **Ambang Akurat Proposal:** `< 2%` Sangat Akurat, `2–5%` Akurat, `> 5%` Kurang Akurat
- **Prinsip Pelaporan (`19.1b`):** Hasil **BBCA (pengembangan)** dan **BMRI (uji lintas bank — klaim utama)** dilaporkan terpisah.

## Mode Utama — Formula Baku Tunggal SEOJK (Klaim Primer Sistem Agnostik-Emiten)

### BBCA (Pengembangan, `n_runs = 5`)

#### Ringkasan per Rasio (Lintas 2023–2025)

| Rasio | Terhitung | Lapis 1 GT MAPE | Lapis 2 MAE (`pp`) | Lapis 2 MAPE (`%`) | Std MAPE Antar-Run | Delta Ekstraksi (`L2−L1`) | Klasifikasi |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| **CAR** | 15/15 | 0,01% | 0,003 | **0,01%** | 0,00% | +0,00 pp | Sangat Akurat |
| **ROA** | 15/15 | 21,86% | 0,886 | **23,32%** | 0,00% | +1,46 pp | Kurang Akurat |
| **ROE** | 15/15 | 1,08% | 0,453 | **1,89%** | 0,00% | +0,81 pp | Sangat Akurat |
| **NIM** | 15/15 | 8,63% | 0,132 | **2,35%** | 0,00% | -6,28 pp | Akurat |
| **NPL** | 15/15 | 3,02% | 0,029 | **1,66%** | 0,50% | -1,36 pp | Sangat Akurat |
| **LDR** | 15/15 | 3,11% | 2,111 | **2,81%** | 0,09% | -0,30 pp | Akurat |
| **Rata-rata / Lolos `<5%`** | 6/6 penuh | 6,29% (`4/6`) | — | **5,34%** (`5/6`) | — | — | — |

#### Tabel Rinci per Rasio × Tahun (`19.3`)

| Rasio | Tahun | Terhitung | Nilai Sistem (`mean ± std`) | Nilai Referensi | AE (`pp`) | APE (`%`) | Klasifikasi |
| --- | :---: | :---: | ---: | ---: | ---: | ---: | --- |
| CAR | 2023 | 5/5 | 29,44% ± 0,00% | 29,44% | 0,004 | 0,01% | Sangat Akurat |
| CAR | 2024 | 5/5 | 29,36% ± 0,00% | 29,36% | 0,004 | 0,01% | Sangat Akurat |
| CAR | 2025 | 5/5 | 29,76% ± 0,00% | 29,76% | 0,003 | 0,01% | Sangat Akurat |
| ROA | 2023 | 5/5 | 4,44% ± 0,00% | 3,60% | 0,837 | 23,24% | Kurang Akurat |
| ROA | 2024 | 5/5 | 4,86% ± 0,00% | 3,90% | 0,955 | 24,49% | Kurang Akurat |
| ROA | 2025 | 5/5 | 4,77% ± 0,00% | 3,90% | 0,867 | 22,24% | Kurang Akurat |
| ROE | 2023 | 5/5 | 23,15% ± 0,00% | 23,50% | 0,346 | 1,47% | Sangat Akurat |
| ROE | 2024 | 5/5 | 23,93% ± 0,00% | 24,60% | 0,667 | 2,71% | Akurat |
| ROE | 2025 | 5/5 | 22,95% ± 0,00% | 23,30% | 0,347 | 1,49% | Sangat Akurat |
| NIM | 2023 | 5/5 | 5,76% ± 0,00% | 5,50% | 0,259 | 4,70% | Akurat |
| NIM | 2024 | 5/5 | 5,86% ± 0,00% | 5,80% | 0,056 | 0,97% | Sangat Akurat |
| NIM | 2025 | 5/5 | 5,62% ± 0,00% | 5,70% | 0,080 | 1,39% | Sangat Akurat |
| NPL | 2023 | 5/5 | 1,84% ± 0,00% | 1,86% | 0,018 | 0,98% | Sangat Akurat |
| NPL | 2024 | 5/5 | 1,73% ± 0,00% | 1,78% | 0,048 | 2,71% | Akurat |
| NPL | 2025 | 5/5 | 1,69% ± 0,03% | 1,71% | 0,022 | 1,29% | Sangat Akurat |
| LDR | 2023 | 5/5 | 72,12% ± 0,00% | 70,20% | 1,915 | 2,73% | Akurat |
| LDR | 2024 | 5/5 | 80,74% ± 0,21% | 78,40% | 2,344 | 2,99% | Akurat |
| LDR | 2025 | 5/5 | 78,87% ± 0,00% | 76,80% | 2,072 | 2,70% | Akurat |

### BMRI (Uji Lintas Bank — Klaim Utama, `n_runs = 5`)

#### Ringkasan per Rasio (Lintas 2023–2025)

| Rasio | Terhitung | Lapis 1 GT MAPE | Lapis 2 MAE (`pp`) | Lapis 2 MAPE (`%`) | Std MAPE Antar-Run | Delta Ekstraksi (`L2−L1`) | Klasifikasi |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| **CAR** | 15/15 | 0,01% | 0,001 | **0,01%** | 0,00% | +0,00 pp | Sangat Akurat |
| **ROA** | 6/15 | 3,00% | 2,495 | **63,38%** | 15,26% | +60,38 pp | Kurang Akurat |
| **ROE** | 12/15 | 4,32% | 1,395 | **5,71%** | 1,35% | +1,39 pp | Kurang Akurat |
| **NIM** | 0/15 | 1,09% | N/A | **N/A** | N/A | N/A | Tidak Terhitung |
| **NPL** | 11/15 | 0,51% | 0,324 | **31,80%** | 20,25% | +31,29 pp | Kurang Akurat |
| **LDR** | 11/15 | 0,69% | 17,062 | **19,62%** | 12,47% | +18,93 pp | Kurang Akurat |
| **Rata-rata / Lolos `<5%`** | 4/6 penuh | 1,60% (`6/6`) | — | **24,10%** (`1/6`) | — | — | — |

#### Tabel Rinci per Rasio × Tahun (`19.3`)

| Rasio | Tahun | Terhitung | Nilai Sistem (`mean ± std`) | Nilai Referensi | AE (`pp`) | APE (`%`) | Klasifikasi |
| --- | :---: | :---: | ---: | ---: | ---: | ---: | --- |
| CAR | 2023 | 5/5 | 21,48% ± 0,00% | 21,48% | 0,001 | 0,01% | Sangat Akurat |
| CAR | 2024 | 5/5 | 20,10% ± 0,00% | 20,10% | 0,001 | 0,00% | Sangat Akurat |
| CAR | 2025 | 5/5 | 19,36% ± 0,00% | 19,36% | 0,002 | 0,01% | Sangat Akurat |
| ROA | 2023 | 1/5 | 0,00% ± 0,00% | 4,03% | 4,025 | 99,88% | Kurang Akurat |
| ROA | 2024 | 5/5 | 2,63% ± 0,06% | 3,59% | 0,965 | 26,88% | Kurang Akurat |
| ROA | 2025 | 0/5 | N/A (`insufficient_data`) | 3,19% | N/A | N/A | Tidak Terhitung |
| ROE | 2023 | 5/5 | 26,15% ± 0,00% | 27,31% | 1,160 | 4,25% | Akurat |
| ROE | 2024 | 5/5 | 23,26% ± 0,00% | 24,19% | 0,928 | 3,84% | Akurat |
| ROE | 2025 | 2/5 | 24,12% ± 2,96% | 23,15% | 2,095 | 9,05% | Kurang Akurat |
| NIM | 2023 | 0/5 | N/A (`insufficient_data`) | 5,25% | N/A | N/A | Tidak Terhitung |
| NIM | 2024 | 0/5 | N/A (`insufficient_data`) | 4,93% | N/A | N/A | Tidak Terhitung |
| NIM | 2025 | 0/5 | N/A (`insufficient_data`) | 4,59% | N/A | N/A | Tidak Terhitung |
| NPL | 2023 | 4/5 | 0,98% ± 1,11% | 1,02% | 0,958 | 93,94% | Kurang Akurat |
| NPL | 2024 | 2/5 | 0,96% ± 0,00% | 0,97% | 0,008 | 0,82% | Sangat Akurat |
| NPL | 2025 | 5/5 | 0,95% ± 0,01% | 0,96% | 0,006 | 0,65% | Sangat Akurat |
| LDR | 2023 | 4/5 | 136,14% ± 0,00% | 86,75% | 49,389 | 56,93% | Kurang Akurat |
| LDR | 2024 | 2/5 | 98,79% ± 0,00% | 98,04% | 0,746 | 0,76% | Sangat Akurat |
| LDR | 2025 | 5/5 | 89,97% ± 1,28% | 88,92% | 1,050 | 1,18% | Sangat Akurat |

## Analisis Sensitivitas — ROA Laba Setelah Pajak & NIM Saldo Akhir (Pembanding Bab 4.6)

### BBCA (Pengembangan, `n_runs = 5`)

#### Ringkasan per Rasio (Lintas 2023–2025)

| Rasio | Terhitung | Lapis 1 GT MAPE | Lapis 2 MAE (`pp`) | Lapis 2 MAPE (`%`) | Std MAPE Antar-Run | Delta Ekstraksi (`L2−L1`) | Klasifikasi |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| **CAR** | 15/15 | 0,01% | 0,003 | **0,01%** | 0,00% | +0,00 pp | Sangat Akurat |
| **ROA** | 15/15 | 1,68% | 0,025 | **0,66%** | 0,00% | -1,02 pp | Sangat Akurat |
| **ROE** | 15/15 | 1,08% | 0,453 | **1,89%** | 0,00% | +0,81 pp | Sangat Akurat |
| **NIM** | 15/15 | 4,59% | 0,166 | **2,91%** | 0,00% | -1,68 pp | Akurat |
| **NPL** | 15/15 | 3,02% | 0,029 | **1,66%** | 0,50% | -1,36 pp | Sangat Akurat |
| **LDR** | 15/15 | 3,11% | 2,111 | **2,81%** | 0,09% | -0,30 pp | Akurat |
| **Rata-rata / Lolos `<5%`** | 6/6 penuh | 2,25% (`6/6`) | — | **1,66%** (`6/6`) | — | — | — |

### BMRI (Uji Lintas Bank — Klaim Utama, `n_runs = 5`)

#### Ringkasan per Rasio (Lintas 2023–2025)

| Rasio | Terhitung | Lapis 1 GT MAPE | Lapis 2 MAE (`pp`) | Lapis 2 MAPE (`%`) | Std MAPE Antar-Run | Delta Ekstraksi (`L2−L1`) | Klasifikasi |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| **CAR** | 15/15 | 0,01% | 0,001 | **0,01%** | 0,00% | +0,00 pp | Sangat Akurat |
| **ROA** | 8/15 | 21,20% | 1,237 | **33,66%** | 4,95% | +12,46 pp | Kurang Akurat |
| **ROE** | 12/15 | 4,32% | 1,395 | **5,71%** | 1,35% | +1,39 pp | Kurang Akurat |
| **NIM** | 0/15 | 5,44% | N/A | **N/A** | N/A | N/A | Tidak Terhitung |
| **NPL** | 11/15 | 0,51% | 0,324 | **31,80%** | 20,25% | +31,29 pp | Kurang Akurat |
| **LDR** | 11/15 | 0,69% | 17,062 | **19,62%** | 12,47% | +18,93 pp | Kurang Akurat |
| **Rata-rata / Lolos `<5%`** | 5/6 penuh | 5,36% (`4/6`) | — | **18,16%** (`1/6`) | — | — | — |
