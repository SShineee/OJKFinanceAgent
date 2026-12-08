# Analisis Hasil Skenario 3 — Perbandingan Arsitektur Multi-Agent vs Baseline Single-Agent (Minggu 20 / Sub-bab 4.7)

> **Konteks eksperimen:** Evaluasi terkontrol pada **10 pertanyaan identik** (`6` BBCA bank pengembangan + `4` BMRI bank uji tak terlihat; `2` faktual, `3` analisis rasio, `2` komparatif, `3` komprehensif; SHA-256 dataset `7572704d38750d843efeec97e0ba0569cdc065f4cea962a7eea434083875b63d`). Setiap pertanyaan dijalankan **3 run independen** pada masing-masing arsitektur (**total `60` run**), dengan model, *knowledge base*, daftar tool, dan `reasoning_effort="medium"` yang **identik**. Evaluasi kualitas *blind* dilakukan menggunakan **Automated Blind LLM-as-a-Judge lintas keluarga model** (2 model Google Gemini × 2 urutan tukar posisi `A↔B` = `40` penilaian *blind* berbasis *Ground Truth* resmi BBCA & BMRI).

---

## 1. Ringkasan Eksekutif

1. **Multi-Agent unggul telak pada reliabilitas, efisiensi token, kelengkapan, dan kualitas laporan:**
   - **Reliabilitas eksekusi:** Multi-Agent mencapai **`100,0%` (`30/30 ok`)** dengan **`0` retry tool**, sedangkan Baseline Single-Agent hanya mencapai **`63,3%` (`19/30 ok`)** akibat **`9/30` kegagalan `failed_tool_use` (`HTTP 400`)** dan **`2/30` run mentok `max_steps`** (`29` retry tool total).
   - **Efisiensi token (termasuk token penalaran):** Berlawanan dengan intuisi bahwa multi-agen lebih boros, Multi-Agent justru **`26,6%` lebih hemat token** secara keseluruhan (**`96.638 ± 38.424`** vs **`131.690 ± 70.568`** token/run), dan **`39,3%` lebih hemat token** pada bank uji **BMRI** (**`107.205`** vs **`176.627`** token/run).
   - **Waktu eksekusi *wall-clock* & paralelisasi:** Rata-rata keseluruhan Multi-Agent **`98,57 ± 72,50 s`** (menghemat **`33,22 ± 33,88 s`** berkat eksekusi paralel *Market Observer*) dibanding Single-Agent **`84,91 ± 88,00 s`** (`+13,66 s` / `+16,1%`). Namun pada bank uji korpus besar **BMRI (1.563 halaman)**, Multi-Agent **`15,9%` lebih cepat** (**`113,84 ± 48,47 s`** vs **`135,41 ± 99,49 s`**, hemat paralel **`40,20 s`**) dengan varians waktu setengahnya.
   - **Kelengkapan & keterlacakan sitasi:** Multi-Agent melaporkan **`1,91×`** lebih banyak rasio unik (**`5,60/6`** vs **`2,93/6`**; `6,00/6` konsisten di seluruh `18/18` run BBCA), **`4,67×`** lebih banyak sitasi halaman PDF (**`40,27`** vs **`8,63`**; **`13,2×`** di BMRI), **`24×`** lebih banyak URL berita/regulasi terverifikasi (**`4,80`** vs **`0,20`**; Single-Agent `0` URL di `27/30` run), dan **`100,0%` vs `70,0%`** kelengkapan 5 bagian wajib Markdown (`0` URL tidak sah pada keduanya).
   - **Kualitas *Blind* (Skala 1–5, 4 Dimensi):** Multi-Agent meraih skor rata-rata **`4,33 ± 0,66`** dibanding Single-Agent **`2,76 ± 1,00`** (**`+1,58` poin / `+57,1%`**), unggul di seluruh 4 dimensi dan pada **`8/10`** pertanyaan, meskipun seleksi paket *blind* bersifat **konservatif (menguntungkan Single-Agent)** karena hanya memilih run `ok` median (menyembunyikan `9/30` run crash Single-Agent).
   - **Konsistensi Juri *Blind*:** Kesepakatan 4-pass mencapai *Quadratic Weighted Cohen's Kappa* **$\kappa_w = 0,7974$** (*Substansial*), kesepakatan antar-model (`gemini-3.1-flash-lite` vs `gemini-3.5-flash-lite`) mencapai **$\kappa_w = 0,8725$** (*Hampir Sempurna*, `100,0%` *within-±1 agreement* di semua 4 dimensi), dan audit tukar posisi `A↔B` berhasil mendeteksi serta menetralkan bias *recency* ringan (`-0,224`) pada `gemini-3.5-flash-lite` sementara `gemini-3.1-flash-lite` mencatat pergeseran posisi **`0,000`**.

---

## 2. Protokol Kesetaraan Eksperimen

Agar perbandingan arsitektur valid secara ilmiah dan bebas dari tuduhan *strawman baseline*, seluruh faktor non-arsitektural disamakan antara Multi-Agent (`src/agents/graph.py`) dan Baseline Single-Agent (`src/baseline/single_agent.py`):

| Dimensi Kontrol | Multi-Agent (LangGraph Paralel) | Baseline Single-Agent (ReAct) |
| :--- | :--- | :--- |
| **Model LLM & Suhu** | `openai/gpt-oss-120b` via OpenRouter, `temperature = 0,0` | Identik (`openai/gpt-oss-120b`, `temperature = 0,0`) |
| **Penalaran (`reasoning_effort`)** | **`medium`** *(diseragamkan via context manager `uniform_reasoning_effort()` tanpa mengubah `src/`)* | **`medium`** *(identik)* |
| **Batas Waktu & Retry HTTP** | `timeout = 90 s`, `max_retries = 2` | Identik (`timeout = 90 s`, `max_retries = 2`) |
| **Knowledge Base & Retrieval** | Hybrid RAG (ChromaDB BGE-M3 + BM25 RRF, filter `ticker` wajib) | Identik (`search_annual_report` dari modul sama) |
| **Kumpulan Tool & Formula** | `search_annual_report`, kalkulasi Python deterministik (SEOJK), `search_market_news` (Tavily) | `ALL_AGENT_TOOLS` (`search_annual_report`, `python_calculator`, `search_market_news`) + instruksi rumus SEOJK, ambang OJK, & 5 bagian wajib identik |
| **Perbedaan Tunggal (Variabel Bebas)** | **4 agen spesialis terisolasi + *state graph* terstruktur + cabang *Market Observer* paralel + kalkulasi rasio Python deterministik** | **1 agen ReAct tunggal + 1 jendela konteks kumulatif sekuensial** |

---

## 3. Analisis Metrik Otomatis (60 Run, Tugas `20.3`)

> **Konvensi pelaporan jujur:** Waktu eksekusi, total token, dan jumlah panggilan LLM dirata-ratakan pada **run yang tuntas** (`MA = 30`, `SA = 21`) agar 9 run gagal `0`-token milik Single-Agent tidak menurunkan rata-rata biaya secara artifisial. Sebaliknya, kelengkapan rasio, sitasi halaman, URL unik, 5 bagian wajib, dan tingkat sukses dirata-ratakan pada **seluruh `30` run per arsitektur** (`0` untuk run gagal).

### 3.1 Ringkasan Keseluruhan (`n = 60` run)

| Metrik Otomatis | Multi-Agent (`n = 30`) | Single-Agent (`n = 30`) | Selisih / Rasio (MA vs SA) |
| :--- | :---: | :---: | :--- |
| **Keberhasilan Bersih (`status = ok`)** | **`100,0%` (`30/30`)** | `63,3%` (`19/30`) | **`+36,7 pp`** (`SA`: `9× failed_tool_use`, `2× max_steps`) |
| **Waktu *Wall-Clock* (`s`)** *(run tuntas)* | `98,57 ± 72,50` *(min `23,60`, maks `265,61`)* | **`84,91 ± 88,00`** *(min `15,58`, maks `267,30`)* | `+13,66 s` (`+16,1%`); hemat paralel MA **`33,22 ± 33,88 s`** |
| **Total Token (incl. penalaran)** *(run tuntas)* | **`96.638 ± 38.424`** | `131.690 ± 70.568` | **`−35.053` tok (`−26,6%` lebih hemat)** |
| **Jumlah Panggilan LLM** *(run tuntas)* | `15,03 ± 5,96` | **`11,10 ± 2,86`** | `+3,93` panggilan *(konteks sempit terfokus)* |
| **Jumlah Pemanggilan Tool** *(run tuntas)* | `18,57 ± 8,11` | `7,91 ± 2,96` | `+10,66` panggilan *(cakupan ekstraksi + berita penuh)* |
| **Rasio Unik Dilaporkan (`/6`)** | **`5,60 ± 0,72`** | `2,93 ± 2,39` | **`+2,67` (`1,91×` lebih lengkap)** |
| **Sitasi Halaman PDF (`hal. X`)** | **`40,27 ± 6,22`** | `8,63 ± 11,59` | **`+31,64` (`4,67×` lebih banyak)** |
| **URL Berita/Regulasi Unik Terverifikasi** | **`4,80 ± 0,48`** | `0,20 ± 0,66` | **`+4,60` (`24,0×` lebih banyak)** |
| **Kelengkapan 5 Bagian Wajib Markdown** | **`100,0%` (`30/30`)** | `70,0%` (`21/30`) | **`+30,0 pp`** |
| **Total Retry Error Tool / URL Tidak Sah** | **`0` / `0`** | `29` / `0` | **`−29` retry tool** |

### 3.2 Perbandingan Bank Pengembangan (`BBCA`) vs Bank Uji Tak Terlihat (`BMRI`)

| Bank (Jumlah Run) | Arsitektur | Tuntas / Sukses | Waktu *Wall-Clock* (`s`) | Hemat Paralel (`s`) | Total Token / Run | Rasio (`/6`) | Sitasi Hal. | URL Unik |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **BBCA — Dev** (`36` run) | **Multi-Agent** | **`18/18` (`100%`)** | `88,38 ± 84,69` | `28,57 ± 30,44` | **`89.593 ± 36.501`** | **`6,00 ± 0,00`** | **`42,83 ± 4,99`** | **`4,83 ± 0,51`** |
| **BBCA — Dev** (`36` run) | Single-Agent | `11/18` (`61,1%`) | **`38,99 ± 41,35`** | `0,00` | `90.839 ± 49.754` | `3,33 ± 2,79` | `12,56 ± 13,27` | `0,22 ± 0,73` |
| **BMRI — Uji** (`24` run) | **Multi-Agent** | **`12/12` (`100%`)** | **`113,84 ± 48,47`** | **`40,20 ± 38,80`** | **`107.205 ± 40.378`** | **`5,00 ± 0,85`** | **`36,42 ± 6,07`** | **`4,75 ± 0,45`** |
| **BMRI — Uji** (`24` run) | Single-Agent | `10/12` (`66,7%` ok) | `135,41 ± 99,49` | `0,00` | `176.627 ± 63.500` | `2,33 ± 1,56` | `2,75 ± 4,33` | `0,17 ± 0,58` |

**Temuan Kunci Skala Dokumen:**
- Pada bank uji **BMRI** (korpus 2× lebih tebal, 1.563 hal. per laporan tahunan), Multi-Agent **menang di setiap dimensi termasuk kecepatan**: **`15,9%` lebih cepat**, varians waktu **setengahnya** (`±48,47 s` vs `±99,49 s`), **`39,3%` lebih hemat token**, **`2,15×`** lebih banyak rasio, dan **`13,2×`** lebih banyak sitasi halaman.
- Pada **BBCA**, Single-Agent yang kebetulan tidak crash memang lebih cepat (`38,99 s` vs `88,38 s`) — sebuah ***trade-off* nyata** yang kami laporkan jujur — namun kecepatan itu dibayar mahal oleh tingkat kegagalan **`38,9%` (`7/18` crash)**, hilangnya `95%` URL eksternal (`0,22` vs `4,83`), dan kelengkapan rasio yang turun hampir setengahnya (`3,33/6` vs `6,00/6`).

### 3.3 Breakdown per Kategori Query (`faktual`, `analisis_rasio`, `komparatif`, `komprehensif`)

| Kategori (`n` query) | MA Sukses | SA Sukses | MA Waktu (`s`) | SA Waktu (`s`) | MA Token | SA Token | MA Rasio | SA Rasio |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Faktual** (`2`) | **`100%` (`6/6`)** | `33,3%` (`2/6`) | **`94,83`** | `110,69` | `68.589` | `45.696`* | **`5,17`** | `0,83` |
| **Analisis Rasio** (`3`) | **`100%` (`9/9`)** | `55,6%` (`5/9`) | `72,16` | **`56,77`** | **`67.162`** | `116.031` | **`5,56`** | `2,67` |
| **Komparatif** (`2`) | **`100%` (`6/6`)** | `83,3%` (`5/6`) | **`122,40`** | `132,33` | **`152.816`** | `170.130` | **`5,67`** | `4,33` |
| **Komprehensif** (`3`) | **`100%` (`9/9`)** | `77,8%` (`7/9`) | `111,57` | **`61,02`** | **`107.360`** | `136.734` | **`5,89`** | `3,67` |

*\*Pada `Faktual`, hanya `2/6` run Single-Agent yang tuntas (`4/6` gagal `failed_tool_use`), dan 1 di antaranya (`cmp02_r1`) berhenti dini setelah 4 panggilan LLM tanpa menghitung satu pun rasio (`0/6`) sehingga angka token rendahnya mencerminkan jawaban tidak tuntas.*

### 3.4 Mekanisme Arsitektural di Balik Penghematan Token & Reliabilitas `100%`

1. **Isolasi Konteks Memotong Pertumbuhan Kuadratik $O(T^2)$:** Pada Baseline Single-Agent, setiap potongan PDF dari `search_annual_report` dan keluaran tool menumpuk di satu riwayat percakapan ReAct. Pada iterasi ke-$t$, seluruh transkrip iterasi $1 \dots t-1$ dikirim ulang sebagai *prompt tokens*, sehingga total token tumbuh kuadratik ($O(T^2)$) dan memuncak hingga **`197.822` token/run** pada `cmp09` BMRI. Pada Multi-Agent, *Extraction Agent* memproses kelompok metrik secara terpisah lalu meneruskan **JSON ringkas** ke *Financial Analyst* (Python deterministik, `0` token LLM) dan ke *Report Writer*, sehingga kendati jumlah panggilan LLM lebih banyak (`15,03` vs `11,10`), konsumsi total tokennya **`26,6%` lebih rendah**.
2. **Eliminasi *Harmony Built-in Tool Collision*:** Model `openai/gpt-oss-120b` pada `temperature = 0,0` cenderung memanggil tool bawaan `<|call|>python` yang tidak aktif pada endpoint OpenRouter/Groq sehingga memicu `HTTP 400: Model called python tool which was not enabled for this request`. Kendati prompt Single-Agent telah melarang eksplisit pemanggilan tool `python` bawaan dan menyediakan `invoke_with_tool_recovery(max_retries=2)`, sifat deterministik *greedy decoding* tetap menjatuhkan **`9/30` (`30%`)** run Single-Agent (`29` retry tool). Multi-Agent kebal total (`0/30` kegagalan, `0` retry) karena seluruh pembagian rasio dieksekusi di node Python murni pada *Financial Analyst*.

Visualisasi metrik otomatis tersedia pada [comparison_auto_chart.png](comparison_auto_chart.png).

---

## 4. Evaluasi Kualitas *Blind* 4 Dimensi & Kesepakatan Antar-Juri (Tugas `20.4`–`20.6`)

### 4.1 Protokol & Transparansi Metodologis

Evaluasi kualitas *blind* pada 10 pasangan laporan anonim (`results/blind_eval/paket_penilai.md`, teracak seimbang `5` pasangan `A = Multi-Agent` & `5` pasangan `A = Single-Agent`, `seed = 42`, **`0` kebocoran label**) dilaksanakan melalui protokol **Automated Blind LLM-as-a-Judge** (`eval/blind_llm_judge.py`, **bukan penilai manusia**, didokumentasikan secara transparan pada `results/blind_eval/llm_judge_audit.json`) dengan 3 lapisan mitigasi bias sesuai rekomendasi literatur evaluasi LLM (Zheng et al., NeurIPS 2023):

1. **Mitigasi *self-preference bias*:** Menggunakan **2 model juri lintas keluarga & penyedia** dari Google Gemini (**`gemini-3.5-flash-lite`** dan **`gemini-3.1-flash-lite`**, `temperature = 0,0`, *structured JSON schema*) untuk menilai output model OpenAI (`openai/gpt-oss-120b`).
2. **Mitigasi *position bias*:** Setiap model menilai seluruh 10 pasangan laporan **2 kali dengan urutan ditukar** — Pass `AB` (`Kandidat 1 = A`, `Kandidat 2 = B`) dan Pass `BA` (`Kandidat 1 = B`, `Kandidat 2 = A`), lalu dipetakan ulang secara deterministik ke label `A`/`B` (**total `4` pass × `10` pasangan = `40` panggilan API**, `311,56 s`, `418.036` token).
3. **Mitigasi *authority/citation illusion* & *verbosity bias*:** Setiap panggilan juri dibekali **Acuan Angka Resmi (*Ground Truth*)** eksak untuk `(ticker, years)` yang diekstrak langsung dari `data/ground_truth.xlsx` & `data/ground_truth_bmri.xlsx` (juga diekspor ke `results/blind_eval/acuan_angka_resmi.md`), disertai instruksi eksplisit untuk **tidak** memberi skor lebih tinggi hanya karena teks lebih panjang atau tabel lebih banyak. Juri tidak pernah mengakses `blind_key.json` maupun `comparison_runs.jsonl`.

### 4.2 Skor Kualitas 4 Dimensi — Multi-Agent vs Single-Agent (Skala 1–5)

| Dimensi Rubrik (Skala 1–5) | Multi-Agent (`n = 40` skor) | Single-Agent (`n = 40` skor) | Selisih (MA − SA) | $\kappa_w$ 4-Pass (Kuadratik) | Agreement `±1` (`%`) | Interpretasi Landis–Koch |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **1. Akurasi Faktual** | **`3,80 ± 0,61`** | `2,28 ± 0,88` | **`+1,53`** (`+67,0%`) | `0,7551` | `94,2%` | Substansial (`0,61–0,80`) |
| **2. Kelengkapan** | **`4,58 ± 0,55`** | `2,73 ± 1,06` | **`+1,85`** (`+67,9%`) | **`0,8660`** | `98,3%` | **Hampir Sempurna (`0,81–1,00`)** |
| **3. Struktur & Keterbacaan** | **`4,73 ± 0,45`** | `3,50 ± 0,72` | **`+1,23`** (`+35,0%`) | `0,7907` | `98,3%` | Substansial (`0,61–0,80`) |
| **4. Kedalaman Analisis** | **`4,23 ± 0,62`** | `2,53 ± 0,88` | **`+1,70`** (`+67,3%`) | `0,7780` | `96,7%` | Substansial (`0,61–0,80`) |
| **Rata-rata Keseluruhan** | **`4,33 ± 0,66`** | **`2,76 ± 1,00`** | **`+1,58`** (`+57,1%`) | **`0,7974`** | **`96,9%`** | **Substansial (`0,61–0,80`)** |

Visualisasi skor kualitas tersedia pada [comparison_quality_chart.png](comparison_quality_chart.png).

### 4.3 Audit Kesepakatan Antar-Model & Audit *Position Bias* (`A↔B`)

| Uji Reliabilitas Juri | Akurasi | Kelengkapan | Struktur | Kedalaman | Keseluruhan ($\kappa_w$) | Pergeseran Posisi (`Pos1 − Pos2`) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Antar-Model (`G3.1-Lite` vs `G3.5-Lite`)** | `0,8798` *(100% ±1)* | `0,9037` *(100% ±1)* | `0,8805` *(100% ±1)* | `0,8262` *(100% ±1)* | **`0,8725`** *(Hampir Sempurna)* | — |
| **Tukar Posisi `A↔B` — `gemini-3.1-flash-lite`** | `0,7391` | `0,8393` | `0,7727` | `0,7679` | **`0,7798`** *(Substansial)* | **`0,000`** *(bebas bias posisi)* |
| **Tukar Posisi `A↔B` — `gemini-3.5-flash-lite`** | `0,6637` | `0,8382` | `0,7115` | `0,7174` | **`0,7327`** *(Substansial)* | **`−0,224`** *(bias recency ringan, dinetralkan rata-rata `AB+BA`)* |

**Signifikansi Audit Posisi:** Pengujian tukar posisi terbukti krusial secara metodologis. `gemini-3.5-flash-lite` memperlihatkan preferensi *recency* ringan sebesar `-0,224` poin (cenderung sedikit lebih tinggi pada `Kandidat 2`), sedangkan `gemini-3.1-flash-lite` menunjukkan netralitas posisi sempurna (`0,000`). Karena seluruh skor akhir dihitung rata-rata seimbang lintas urutan `AB` dan `BA`, efek bias posisi tersebut **saling meniadakan secara matematis**, sementara kesepakatan antar-model mencapai **`0,8725`** dengan **`100,0%`** skor berada dalam selisih `≤ 1` poin di keempat dimensi.

### 4.4 Bedah Per-Pertanyaan (`cmp01`–`cmp10`) & Validasi Silang Skenario 2

| Query | Bank (Tahun) | Kategori | MA Overall | SA Overall | Selisih | Catatan Temuan Kunci dari Audit Ground Truth |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- |
| `cmp01` | BBCA (2024) | Faktual | **`4,44`** | `3,00` | `+1,44` | SA salah tanda koma ribuan (`Rp 1,449 T` di narasi vs `1.449,3 T`), memakai `(asumsi)` PBT 2023, & membocorkan label `CHUNK 1`. |
| `cmp02` | BMRI (2025) | Faktual | **`4,69`** | `1,81` | `+2,88` | SA berhenti di 4 panggilan LLM (`0/6` rasio, `0` URL, gagal menyajikan pos utama lengkap); MA tuntas lengkap dengan 5 sumber resmi. |
| `cmp03` | BBCA (2025) | Analisis Rasio | **`4,81`** | `2,56` | `+2,25` | MA menyajikan seluruh `6/6` rasio + ambang OJK + 5 URL; SA melewatkan beberapa rasio utama & tanpa sumber eksternal. |
| `cmp04` | BBCA (2024) | Analisis Rasio | `3,75` | **`4,06`** | `−0,31` | ***Close call` (lihat bedah bawah):** SA menyalin tabel ringkasan 5 tahun BBCA (`ROA fn.9 3,9%`); MA menghitung SEOJK PBT (`4,86%`) & tidak membuat tabel tren untuk query 1 tahun. |
| `cmp05` | BMRI (2025) | Analisis Rasio | **`4,19`** | `2,75` | `+1,44` | MA jujur melaporkan `NIM` tidak tersedia sambil akurat pada rasio lain + 5 URL; SA tidak konsisten & tanpa URL. |
| `cmp06` | BBCA (2023–25) | Komparatif | **`4,69`** | `2,25` | `+2,44` | Pada analisis multi-tahun, MA menjaga akurasi & tren lengkap 3 tahun; SA kewalahan konteks & melenceng dari Ground Truth. |
| `cmp07` | BMRI (2023–25) | Komparatif | **`3,75`** | `2,31` | `+1,44` | **Validasi silang Skenario 2:** Juri menangkap kesalahan ekstraksi `NPL 2023` (`0,12%` vs `1,02%`) & `LDR 2023` pada MA (`Akurasi = 3,00`), namun SA gagal menampilkan seluruh tahun `2025` (`Akurasi = 2,00`). |
| `cmp08` | BBCA (2025) | Komprehensif | `3,81` | **`4,00`** | `−0,19` | ***Close call` serupa `cmp04`:** SA pada 1 dari 3 run yang berhasil (`2/3` run SA lainnya crash!) menyalin tabel ringkasan 5 tahun BBCA (`ROA 3,9%`), sedangkan MA menghitung `ROA` basis SEOJK PBT (`4,77%`). |
| `cmp09` | BMRI (2024–25) | Komprehensif | **`4,50`** | `2,44` | `+2,06` | MA mengintegrasikan rasio 2 tahun + berita/regulasi OJK–BI; SA mengonsumsi `197.822` token namun gagal pada kelengkapan & akurasi. |
| `cmp10` | BBCA (2023–25) | Komprehensif | **`4,69`** | `2,38` | `+2,31` | Pada analisis fundamental 3 tahun menyeluruh, MA unggul besar pada 4 dimensi sekaligus. |

**Mengapa `cmp04` & `cmp08` Menjadi Bukti Objektivitas Evaluasi (Bukan *Verbosity Bias*):**
- Fakta bahwa juri *blind* memberikan skor sedikit lebih tinggi kepada Single-Agent pada `cmp04` (`4,06` vs `3,75`) dan `cmp08` (`4,00` vs `3,81`) — meskipun laporan Multi-Agent hampir **2× lebih panjang** dan memiliki `5` URL resmi — **membuktikan secara empiris bahwa juri tidak sekadar memberi nilai tinggi karena teks lebih panjang**.
- Pada kedua query 1-tahun BBCA tersebut, run Single-Agent yang terpilih (1 dari 2 run sukses di `cmp04`, dan satu-satunya run sukses dari 3 run di `cmp08`!) langsung mengambil tabel ringkasan 5 tahun siap cetak pada halaman ikhtisar BBCA (sehingga menampilkan `ROA fn.9 = 3,9%` serta tren 5 tahun). Sebaliknya, Multi-Agent secara disiplin **menghitung ulang dari komponen mentah** mengikuti profil generik SEOJK (`ROA` berbasis PBT = `4,77%–4,86%`) dan tidak menyusun tabel tren karena pengguna hanya menanyakan satu tahun buku.
- Perlu dicatat pula bahwa pada `cmp08`, Single-Agent sebenarnya **gagal total (`failed_tool_use`) pada `2/3` run (`66,7%` crash)**; karena paket *blind* secara konservatif hanya menampilkan run `ok` median, keunggulan sesungguhnya Multi-Agent di lingkungan produksi jauh lebih besar daripada selisih `+1,58` poin pada tabel kualitas.

---

## 5. Pembahasan Umum & Korelasi dengan Literatur (Sub-bab 4.7–4.8)

1. **Sejalan dengan Han et al. [1] (*FinRobot*):** Pemisahan peran menjadi agen spesialis (ekstraksi dokumen, analisis keuangan deterministik, pemantauan pasar, dan penulis laporan) terbukti menghasilkan peningkatan kualitas laporan komprehensif yang besar (`+1,58` poin skala 1–5) dan menjaga keandalan lintas tugas majemuk (`100%` vs `63,3%`), terutama pada tugas **komparatif multi-tahun** dan **komprehensif** yang menuntut sintesis data keuangan sekaligus konteks regulasi eksternal.
2. **Sejalan dengan Lumer et al. [3] (*Toolshed / RAG-Tool-Use*):** Percobaan ini memperlihatkan bahwa menyerahkan seluruh pemilihan tool, ekstraksi tabel, perhitungan angka, pencarian berita, dan penulisan ke satu agen ReAct memicu degradasi kepatuhan instruksi (*instruction drift* — melupakan URL berita pada `27/30` run, mencampur koma satuan, dan memicu `9/30` *tool-call error*) sekaligus pembengkakan token konteks kuadratik ($O(T^2)$). Dekomposisi berbasis graf terstruktur (LangGraph) menyelesaikan kedua masalah tersebut sekaligus.
3. **Menjawab Pertanyaan Kunci *"Apakah Unggulnya Hanya Karena Prompt Lebih Panjang?"*:** Data 60 run membantah hipotesis tersebut secara kuantitatif:
   - Single-Agent sudah diberi model, `reasoning_effort`, Hybrid RAG, 3 tool, formula SEOJK, ambang OJK, dan format 5 bagian wajib yang setara.
   - Multi-Agent justru **`26,6%` lebih hemat token** (`39,3%` di BMRI) karena isolasi konteks per agen.
   - Reliabilitas **`100%` vs `63,3%`** berasal dari pemindahan komputasi ke Python deterministik, bukan panjang prompt.
   - Penghematan paralel **`33,22 s`** (`40,20 s` di BMRI) dan jaminan *structured handoff* antar-node merupakan sifat struktural graf yang tidak dapat ditiru oleh perpanjangan prompt sekuensial.
4. **Keterbatasan Jujur (Masuk Bab 5.2):**
   - Evaluasi kualitas *blind* pada penelitian ini menggunakan **Automated Blind LLM-as-a-Judge** (2 model Google Gemini × 2 tukar posisi + Ground Truth) tanpa panel penilai manusia independen. Meskipun telah dilakukan mitigasi lintas keluarga model, audit *position bias*, verifikasi Ground Truth, serta terbukti objektif pada kasus `cmp04`/`cmp08`, evaluasi otomatis tetap berpotensi menyisakan *verbosity bias* residual maupun perbedaan preferensi keterbacaan dibanding analis keuangan manusia. Validasi oleh analis perbankan/manusia independen dicatat sebagai saran penelitian lanjutan di Bab 5.3.
   - Pada pertanyaan sederhana 1-tahun di korpus lebih ringkas (`BBCA`), Single-Agent yang berhasil tanpa error dapat menyelesaikan lebih cepat (`38,99 s` vs `88,38 s`), sehingga arsitektur adaptif (*router* cepat untuk pertanyaan faktual sederhana vs pipeline Multi-Agent penuh untuk analisis komprehensif) merupakan arah pengembangan lanjutan yang menjanjikan.
