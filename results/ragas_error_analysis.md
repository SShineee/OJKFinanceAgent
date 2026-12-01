# Analisis Error Skenario 1 — Evaluasi RAGAS (30 Q&A, Tugas `17.6`)

- **Tanggal evaluasi:** 01-12-2026
- **Dataset:** `eval/datasets/ragas_qa.jsonl` (`n = 30`: 20 BBCA pengembangan + 10 BMRI uji; 12 faktual, 8 multi-hop, 6 komparatif, 4 kontekstual; SHA-256 `fe67bb424f5c…4723`)
- **Model sistem:** `openai/gpt-oss-120b` (`temperature=0.0`, `reasoning_effort="medium"`, dukungan `python_calculator`) + Hybrid RAG (`BAAI/bge-m3` + `BM25Okapi` + RRF `k=60`)
- **Judge beda penyedia (`17.4`):** Google AI Studio langsung — LLM **`gemini-3.5-flash-lite`** (`0,92 s`, menggantikan `gemini-2.5-flash` yang mengembalikan `404 NOT_FOUND` untuk akun baru dan `gemini-3.8-flash` yang mengalami `503 UNAVAILABLE`) + Embeddings **`models/gemini-embedding-001`** (`dim=3072`, menggantikan `models/text-embedding-004` yang `404 NOT_FOUND`)
- **Kelengkapan:** `30/30` Q&A terukur, **`0` nilai `NaN`** (`120/120` metrik valid), total waktu generasi sistem `91,8 s` (rata-rata `3,06 s`/soal; `5.971` token/soal; `python_calculator` dipakai pada `5/30` soal), `ref_page_hit = 20/30 (66,7%)` (`BBCA 12/20`, `BMRI 8/10`).

---

## 1. Ringkasan Skor Keseluruhan, Lintas Bank, dan per Tipe

### A. Keseluruhan & Generalisasi Lintas Bank (BBCA Dev vs BMRI Uji)

| Metrik RAGAS | Keseluruhan (`n=30`) | BBCA (`n=20`, Dev) | BMRI (`n=10`, Uji) | Selisih (BMRI − BBCA) | Soal `≥ 0,80` | Target `≥ 0,80` |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| **Faithfulness** | **0,8453** (±0,2036) | 0,8541 | 0,8276 | −0,0265 | 21/30 (70,0%) | **LOLOS** |
| **Answer Relevancy** | **0,8380** (±0,1619) | 0,8715 | 0,7712* | −0,1003* | 27/30 (90,0%) | **LOLOS** |
| **Context Precision** | **0,3250** (±0,4014) | 0,4160 | 0,1428 | −0,2732 | 7/30 (23,3%) | Di bawah target |
| **Context Recall** | **0,6833** (±0,3671) | 0,7583 | 0,5333 | −0,2250 | 15/30 (50,0%) | Di bawah target |

> *Catatan outlier tunggal `qa20`:* `Answer Relevancy` di BMRI tertekan oleh tepat 1 soal (`qa20 = 0,0000`) ketika model secara jujur menyatakan 2 dari 3 angka tidak tercantum di potongan konteks (`Faithfulness = 1,0000`), sehingga memicu penalti *noncommittal* bawaan `ResponseRelevancy` RAGAS. Tanpa outlier `qa20`, rata-rata `Answer Relevancy` adalah **`0,8669`** (keseluruhan `n=29`) dan **`0,8569`** (BMRI `n=9`, selisih terhadap BBCA hanya `−0,0146`).

### B. Breakdown per Tipe Pertanyaan

| Tipe Pertanyaan (`n`) | Faithfulness | Answer Relevancy | Context Precision | Context Recall |
| --- | ---: | ---: | ---: | ---: |
| **Faktual 1-hop** (`12`) | **0,9167** | 0,7907 *(0,8626 tanpa `qa20`)* | 0,5056 | 0,7083 |
| **Multi-hop** (`8`) | 0,7049 | **0,8766** | 0,1500 | 0,5417 |
| **Komparatif 3-tahun** (`6`) | **0,8623** | **0,8599** | 0,0942 | 0,6945 |
| **Kontekstual / Kualitatif** (`4`) | **0,8865** | **0,8702** | 0,4792 | **0,8750** |

---

## 2. Taksonomi Akar Masalah (4 Kategori Terverifikasi)

Berdasarkan pemeriksaan langsung terhadap seluruh baris `results/ragas_scores.csv` dan `results/ragas_runs.jsonl`, skor di bawah `0,70` terbagi menjadi **4 akar masalah utama**:

### Kategori (a) — Keterbatasan *Single-Query Retrieval* (`k=5`) pada Soal Multi-Tabel & Korpus Besar BMRI
- **Berdampak pada:** `Context Recall` (`15/30` soal `< 0,70`, terutama `multi_hop = 0,5417` dan `BMRI = 0,5333`).
- **Mekanisme:** Evaluasi Skenario 1 menjalankan **1 kueri datar** (`hybrid_retrieve(question, k=5)` per tahun). Namun, soal `multi_hop` dan sebagian soal `faktual` gabungan menanyakan **2–4 tabel akuntansi berbeda sekaligus** (mis. Ikhtisar Rasio + Neraca Entitas Induk + Catatan KPMM + Catatan NPL). Pada korpus **BMRI** (`4.007` chunk dari PDF hingga ~1.720 halaman — **2,5× lebih besar** dari BBCA `1.631` chunk), `top-5` satu kueri kerap hanya menangkap **1 dari 3–4 halaman target** (sehingga uniknya `ref_page_hit` BMRI tinggi `8/10 = 80%`, namun `Context Recall` hanya `0,5333`).
- **Contoh nyata:** `qa20` (dapat hal. `1503` DPK, lepas hal. `1502` kredit & CKPN), `qa24` (dapat hal. `353–354` & `1432`, lepas Neraca/Laba Rugi induk `1456/1460`), `qa25` (dapat hal. `354`, lepas `1456/1460`), `qa04` (dapat kredit hal. `609`, lepas ekuitas hal. `20`), `qa10` (dapat KPMM hal. `1701` & rasio LDR hal. `287`, lepas Neraca induk `1714–1715`).
- **Kontras penting dengan sistem produksi:** Pada arsitektur Multi-Agent produksi (`src/agents/extraction.py`), **Extraction Agent** tidak memakai 1 kueri datar melainkan **dekomposisi *multi-query* iteratif** per akun — yang terbukti di GATE 4 mencapai akurasi ekstraksi **95,8% (BBCA)** dan **87,5% (BMRI)**.

### Kategori (b) — Penalti *Noncommittal* & Klaim Pengetahuan Umum Saat Konteks Parsial
- **Berdampak pada:** `Answer Relevancy` (`1/30` soal `< 0,70`: `qa20 = 0,0000`) dan `Faithfulness` (`4/7` soal `< 0,70`: `qa09`, `qa13`, `qa22`, `qa24`).
- **Mekanisme 1 (Penalti Kejujuran):** Pada `qa20`, model mematuhi instruksi anti-halusinasi dengan melaporkan DPK `1.242.145.598 juta` secara akurat (`Faithfulness = 1,000`) dan menyatakan *"Tidak tercantum"* untuk 2 pos yang hilang dari `top-5`. Metrik `ResponseRelevancy` RAGAS secara definisi memberi flag `noncommittal = 1` → skor `0,000` pada jawaban yang menolak menjawab sebagian pertanyaan.
- **Mekanisme 2 (Klaim Rumus Umum / Interpretasi):** Ketika konteks tidak memuat catatan kaki definisi rasio (`qa09`, `qa22`, `qa24`), model tetap menjawab nilai rasio resmi dari konteks lalu menambahkan rumus umum buku teks (`ROA = Laba Bersih ÷ Total Aset`, `LDR = Kredit Bruto ÷ DPK × 100%`) atau kesimpulan meta. Pada `qa13`, seluruh 9 nilai rasio 2023–2025 akurat 100%, namun tambahan komentar interpretatif (*"hampir mencapai batas atas yang biasanya dianggap aman"*) ditandai judge `Faithfulness` sebagai klaim tak tersurat di teks (`0,682`).

### Kategori (c) — Salah Pilih Baris/Basis (Konsolidasian vs Entitas Induk / Sub-pos Kredit) Saat Halaman Target Tidak Terambil
- **Berdampak pada:** `Faithfulness` & `Context Recall` pada `qa05`, `qa17`, dan `qa25`.
- **Mekanisme:** Ketika tabel target tidak masuk `top-5`, model memilih angka berlabel mirip dari halaman lain:
  - **`qa05` (`bmri`/`faktual`, `F=0,500`, `C=0,000`):** Total aset konsolidasian tepat (`Rp 2.829.948.026 juta`, hal. `331`), namun karena hal. `36`/Neraca kredit bruto tidak terambil, model mengambil sub-pos kredit `Rp 636.602 juta` dari hal. `290–291` (bukan total kredit `Rp 1.849.967.956 juta`).
  - **`qa17` (`bbca`/`faktual`, `F=0,500`, `C=0,000`):** Halaman induk `701/704` tidak terambil (`ref_page_hit=False`); model mengambil NPL **konsolidasian** hal. `262–263` (`Rp 16.027 miliar` vs induk `Rp 15.498 miliar`) lalu mengalikan rasio `CKPN/NPL = 208,5%` untuk mengestimasi CKPN.
  - **`qa25` (`bmri`/`multi_hop`, `F=0,571`, `C=0,333`):** Rasio `NPL gross 0,96%` & `NIM 4,59%` benar, tetapi karena Neraca induk hal. `1456` tidak terambil, model mengambil sub-pos kredit hal. `1442` (`Rp 6.243.669 juta`) dan menghitung mundur nominal NPL.

### Kategori (d) — Sensitivitas Judge `LLMContextPrecisionWithReference` pada Referensi Multi-Klaim & Tidak Adanya *Cross-Encoder Reranker*
- **Berdampak pada:** `Context Precision` (`23/30` soal `< 0,70`, `13/30` bernilai `0,000`, mean `0,3250`).
- **Bukti paradoks kuantitatif:**
  - **8/30 soal** memperoleh `Context Precision = 0,000` padahal `Context Recall ≥ 0,500` (`qa02`, `qa04`, `qa10`, `qa11`, `qa22`, `qa23`, `qa26`, `qa29`).
  - **5/30 soal** memperoleh `Context Precision ≤ 0,200` padahal **`Context Recall = 1,000` (sempurna!)** (`qa02: P=0,000/C=1,000`, `qa12: P=0,143/C=1,000`, `qa13: P=0,111/C=1,000`, `qa21: P=0,200/C=1,000`, `qa26: P=0,000/C=1,000`).
  - Penurunan tajam mengikuti kompleksitas referensi: `faktual` (`0,5056`) & `kontekstual` (`0,4792`) vs `multi_hop` (`0,1500`) & `komparatif 3-tahun` (`0,0942`, `0/6` soal mencapai `≥ 0,80`).
- **Dua penyebab yang bekerja bersamaan:**
  1. **Sifat evaluasi per-chunk tunggal oleh judge:** `LLMContextPrecisionWithReference` menilai tiap chunk **secara terisolasi** terhadap keseluruhan string `reference`. Pada `qa02` (aset di hal. `202`, DPK+CASA di hal. `207`) dan soal komparatif 3 tahun (`9` chunk lintas `2023–2025`), tidak ada satu chunk tunggal pun yang memuat keseluruhan `reference` — sehingga judge `gemini-3.5-flash-lite` cenderung menolak (`verdict = 0`) chunk parsial yang sebenarnya esensial secara kolektif.
  2. **Peringkat RRF tanpa *reranker* pada dokumen berulang:** Laporan tahunan ratusan/ribuan halaman memuat banyak paragraf narasi ringkas yang mengulang kata kunci finansial. Karena *Average Precision* memberi bobot tinggi pada peringkat `1–2`, ketika tabel inti jatuh ke peringkat `3–5` (di bawah narasi umum), `Context Precision` merosot tajam (khususnya pada BMRI `0,1428` vs BBCA `0,4160`).

---

## 3. Bedah 8 Pertanyaan Berskor Rata-Rata Terendah (`lowest_scoring`)

| Peringkat | ID | Bank | Tipe | `ref_hit` | Faith | Rel | Prec | Rec | Rata² | Kategori & Diagnosis Singkat |
| :---: | --- | --- | --- | :---: | ---: | ---: | ---: | ---: | ---: | --- |
| 1 | `qa20` | BMRI | Faktual | `True` | 1,000 | **0,000** | 0,000 | 0,000 | 0,250 | **(a)+(b)** Dapat hal. `1503` (DPK akurat), lepas hal. `1502` (kredit & CKPN); jujur menjawab *"tidak tercantum"* → penalti *noncommittal* `R=0,000`. |
| 2 | `qa05` | BMRI | Faktual | `False` | 0,500 | 0,849 | 0,000 | 0,000 | 0,337 | **(a)+(c)** Total aset benar (hal. `331`), tetapi hal. `36`/Neraca kredit tidak terambil → mengambil sub-pos kredit hal. `290–291`. |
| 3 | `qa09` | BBCA | Multi-hop | `True` | **0,250** | 0,871 | 0,000 | 0,333 | 0,364 | **(a)+(b)** Nilai ROE `24,6%` benar (hal. `21`), namun catatan kaki 10 SEOJK tidak ikut di chunk terambil → klaim penjelasan meta ditolak judge `Faithfulness`. |
| 4 | `qa25` | BMRI | Multi-hop | `True` | 0,571 | 0,871 | 0,000 | 0,333 | 0,444 | **(a)+(c)** Rasio NPL `0,96%` & NIM `4,59%` benar, tetapi Neraca induk `1456/1460` tidak terambil → memakai sub-pos hal. `1442` untuk menghitung mundur NPL. |
| 5 | `qa24` | BMRI | Multi-hop | `True` | 0,667 | 0,873 | 0,000 | 0,333 | 0,468 | **(a)+(b)** Rasio ROA `3,19%` & ROE `23,15%` benar, tetapi pembilang/penyebut induk `1456/1460` tidak terambil → model menuliskan rumus umum buku teks. |
| 6 | `qa17` | BBCA | Faktual | `False` | 0,500 | 0,908 | 0,500 | 0,000 | 0,477 | **(a)+(c)** Halaman induk `701/704` tidak terambil; model mengambil NPL konsolidasian hal. `262–263` dan memperkirakan CKPN dari rasio coverage. |
| 7 | `qa22` | BBCA | Multi-hop | `True` | 0,571 | 0,851 | 0,000 | 0,500 | 0,481 | **(a)+(b)** Rasio LDR `70,2%` benar (hal. `19`), tetapi hal. `738–739` (Neraca induk) tidak terambil → mencantumkan rumus umum + DPK konsolidasian. |
| 8 | `qa28` | BMRI | Komparatif | `True` | 1,000 | 0,841 | 0,200 | 0,000 | 0,510 | **(a)+(d)** 8/9 angka lintas 2023–2025 akurat (`F=1,000`, hanya laba sebelum pajak 2025 absen), namun tersebar di 9 chunk berbeda sehingga judge memberi `C=0,000`, `P=0,200`. |

---

## 4. Kesimpulan & Implikasi untuk Sub-bab 4.5 dan Saran Bab 5

1. **Kualitas Generasi Terbukti Kuat & Tahan Halusinasi:** Kedua metrik generasi — **Faithfulness (`0,8453`)** dan **Answer Relevancy (`0,8380`; `0,8669` tanpa outlier `qa20`)** — melampaui target proposal `≥ 0,80`, dengan generalisasi `Faithfulness` yang stabil pada bank uji yang belum disentuh saat pengembangan (`BBCA 0,8541` vs `BMRI 0,8276`).
2. **Keunggulan Retrieval pada Pertanyaan Kualitatif/Kontekstual:** Pada tipe `kontekstual` (penjelasan penyebab pergerakan NIM/pendapatan bunga/beban operasional), sistem melampaui target pada **3 dari 4 metrik** (`Faithfulness 0,8865`, `Answer Relevancy 0,8702`, `Context Recall 0,8750`).
3. **Alasan Arsitektural Mengapa Sistem Produksi Menggunakan Multi-Agent Iteratif:** Keterbatasan `Context Recall` (`0,6833`, terutama `multi_hop 0,5417` dan korpus BMRI 4.007 chunk `0,5333`) pada pengambilan *single-query* `k=5` menjadi bukti empiris kuat mengapa analisis rasio perbankan membutuhkan **dekomposisi *multi-query* oleh Extraction Agent** (diuji di Skenario 2 & 3).
4. **Saran Pengembangan Bab 5:** Penambahan *cross-encoder reranker* (`BAAI/bge-reranker-v2-m3`) di atas RRF serta *query decomposition* otomatis untuk pertanyaan tanya-jawab bebas multi-tabel direkomendasikan untuk meningkatkan `Context Precision` (`0,3250`) dan `Context Recall` (`0,6833`) pada laporan tahunan bervolume besar (>1.500 halaman).
