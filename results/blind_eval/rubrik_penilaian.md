# Rubrik Penilaian Kualitas Laporan Analisis Keuangan (Evaluasi *Blind* — Skala 1–5)

Terima kasih atas kesediaan Anda menjadi penilai independen. Anda akan membaca **10 pasangan laporan**
(`Sistem A` dan `Sistem B`) yang dihasilkan untuk 10 pertanyaan keuangan emiten perbankan BEI.
Identitas arsitektur di balik `Sistem A` dan `Sistem B` **diacak secara independen pada setiap pertanyaan**.

## Cara Mengisi Skor
1. Baca pertanyaan dan bandingkan laporan **Sistem A** dan **Sistem B** pada `paket_penilai.md`.
2. Salin `lembar_skor_template.csv` menjadi `skor_penilai_<nama_atau_nomor>.csv`.
3. Isi kolom `rater_id` (mis. `P1`, `P2`, `P3`) dan beri skor **bilangan bulat `1` sampai `5`** pada 4 dimensi di bawah.
4. Kolom `catatan` bersifat opsional (sangat membantu jika ada temuan penting seperti angka keliru atau sitasi hilang).

## Rubrik 4 Dimensi (Skala 1–5)

| Skor | 1. Akurasi Faktual (`akurasi_faktual`) | 2. Kelengkapan (`kelengkapan`) | 3. Struktur & Keterbacaan (`struktur_keterbacaan`) | 4. Kedalaman Analisis (`kedalaman_analisis`) |
| :---: | --- | --- | --- | --- |
| **1 (Sangat Kurang)** | Banyak angka/rasio keliru, satuan kacau, atau tampak mengarang angka/URL tanpa sitasi | Melewatkan sebagian besar inti pertanyaan, rasio utama kosong, tidak ada konteks pasar | Tidak terstruktur, bagian hilang/berantakan, tabel Markdown rusak, sulit dibaca | Hanya menyalin angka mentah atau pernyataan generik tanpa makna finansial |
| **2 (Kurang)** | Beberapa kesalahan angka/satuan cukup jelas atau klaim tanpa rujukan halaman/sumber | Menjawab sebagian pertanyaan saja (mis. hanya 1–3 rasio atau tanpa tren/pasar) | Hanya sebagian bagian wajib hadir; alur kurang rapi atau bahasa kaku/berulang | Interpretasi sangat dangkal; hampir tidak mengaitkan angka dengan standar OJK |
| **3 (Cukup)** | Sebagian besar angka & rasio benar dan bersitasi, namun ada 1–2 ketidaktepatan minor | Menjawab pertanyaan utama dan mayoritas rasio, tetapi kurang detail pada 1 aspek | 5 bagian wajib hadir cukup jelas, tabel terbaca, bahasa Indonesia formal memadai | Menyajikan perbandingan standar OJK dasar, tetapi kurang mengulas sebab-akibat |
| **4 (Baik)** | Seluruh angka & rasio akurat, satuan konsisten, sitasi halaman & URL jelas (jujur bila data tidak ada) | Menjawab seluruh sub-pertanyaan, rasio OJK relevan, tren tahunan, & konteks regulasi baik | Struktur 5 bagian sangat rapi, tabel bersih, ringkasan padat, alur logis & mudah dipindai | Analisis tajam: mengaitkan rasio ke ambang OJK, arah tren antar-tahun, & konteks pasar/regulasi |
| **5 (Sangat Baik)** | Akurasi & keterlacakan sempurna: angka, satuan, sitasi `(hal. X)`, URL resmi, & transparansi data tanpa cela | Komprehensif menyeluruh: seluruh aspek pertanyaan, rasio/tren, konteks OJK/BI, & penafian lengkap | Kualitas setara laporan riset profesional: tata letak Markdown/tabel sempurna, padat, bebas redundansi | Sintesis mendalam & berimbang: menghubungkan permodalan–profitabilitas–kualitas aset–likuiditas & regulasi OJK–BI |
