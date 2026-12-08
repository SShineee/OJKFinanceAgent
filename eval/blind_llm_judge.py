"""
Langkah 4 Minggu 20 (tugas 20.5-20.6) -- Evaluasi Kualitas *Blind* Berbasis
LLM-as-a-Judge Lintas Keluarga Model (Google Gemini) + Acuan Ground Truth Resmi
+ Uji Tukar Posisi A<->B (Position-Bias Debiasing).

TRANSPARANSI METODOLOGIS:
  - Skrip ini secara EKSPLISIT mencatat seluruh skor sebagai `Blind LLM-as-a-Judge`
    (prefix `LLM_*` + log audit `results/blind_eval/llm_judge_audit.json`), BUKAN
    penilai manusia.
  - Tidak pernah membaca `results/blind_eval/blind_key.json` maupun
    `results/comparison_runs.jsonl` -- seluruh input laporan dibaca murni dari
    `results/blind_eval/paket_penilai.md` (teracak seimbang 5:5, 0 kebocoran label).
  - Mitigasi 3 bias klasik LLM-as-a-Judge (Zheng et al., NeurIPS 2023):
      1. *Self-preference bias*: juri dari keluarga Google Gemini
         (`gemini-3.5-flash-lite` & `gemini-3.1-flash-lite`), berbeda keluarga & penyedia
         dari model sistem (`openai/gpt-oss-120b`).
      2. *Position bias*: setiap pasangan laporan dinilai 2x dengan urutan ditukar
         (`AB`: Kandidat 1=A, Kandidat 2=B; `BA`: Kandidat 1=B, Kandidat 2=A) lalu
         dipetakan ulang secara deterministik ke A/B dan diukur konsistensi Kappa +
         pergeseran skor posisi (`mean(Pos1) - mean(Pos2)`).
      3. *Authority / Citation illusion & Verbosity bias*: menyertakan tabel angka
         resmi *Ground Truth* dari `data/ground_truth.xlsx` &
         `data/ground_truth_bmri.xlsx` serta instruksi anti-verbosity eksplisit.

CLI:
  python -m eval.blind_llm_judge --export-gt        # buat acuan_angka_resmi.md saja (0 token)
  python -m eval.blind_llm_judge --run              # jalankan 4 pass (2 model x 2 tukar posisi)
  python -m eval.blind_llm_judge --run --ids cmp01  # smoke test 1 query
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import statistics
import sys
import time
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from eval.comparison_eval import (
    BLIND_DIR,
    QUERIES_PATH,
    QUALITY_DIMS,
    compute_weighted_kappa,
    interpret_kappa_landis_koch,
    load_comparison_queries,
)
from src import config

GT_BBCA_PATH = config.DATA / "ground_truth.xlsx"
GT_BMRI_PATH = config.DATA / "ground_truth_bmri.xlsx"
GT_REFERENCE_MD_PATH = BLIND_DIR / "acuan_angka_resmi.md"
RAW_JUDGE_LOG_PATH = BLIND_DIR / "llm_judge_raw.jsonl"
AUDIT_JSON_PATH = BLIND_DIR / "llm_judge_audit.json"

DEFAULT_JUDGE_SPECS: tuple[dict[str, str], ...] = (
    {
        "rater_id": "LLM_G35Lite_AB",
        "model": config.JUDGE_MODEL,
        "model_tag": "gemini-3.5-flash-lite",
        "order": "AB",
        "csv_name": "skor_penilai_llm_g35lite_ab.csv",
    },
    {
        "rater_id": "LLM_G35Lite_BA",
        "model": config.JUDGE_MODEL,
        "model_tag": "gemini-3.5-flash-lite",
        "order": "BA",
        "csv_name": "skor_penilai_llm_g35lite_ba.csv",
    },
    {
        "rater_id": "LLM_G31Lite_AB",
        "model": "gemini-3.1-flash-lite",
        "model_tag": "gemini-3.1-flash-lite",
        "order": "AB",
        "csv_name": "skor_penilai_llm_g31lite_ab.csv",
    },
    {
        "rater_id": "LLM_G31Lite_BA",
        "model": "gemini-3.1-flash-lite",
        "model_tag": "gemini-3.1-flash-lite",
        "order": "BA",
        "csv_name": "skor_penilai_llm_g31lite_ba.csv",
    },
)

JUDGE_SYSTEM_PROMPT = """Kamu adalah penilai independen (blind evaluator) untuk kualitas laporan analisis keuangan perbankan Indonesia (BEI/OJK).
Kamu menerima:
1. Pertanyaan pengguna, emiten, dan periode tahun buku.
2. ACUAN ANGKA RESMI (GROUND TRUTH) yang telah diverifikasi langsung dari Laporan Tahunan resmi emiten (satuan miliar Rupiah dan rasio resmi %).
3. Dua laporan anonim: `Kandidat 1` dan `Kandidat 2`.

TUGASMU:
Nilai `Kandidat 1` dan `Kandidat 2` secara objektif, independen, dan setara pada 4 dimensi rubrik skala bilangan bulat `1` sampai `5`:

1. `akurasi_faktual` (1-5):
   - 1: Banyak angka/rasio keliru jauh dari Ground Truth, satuan kacau, mengarang angka/asumsi/URL, atau laporan gagal.
   - 2: Beberapa kesalahan angka/satuan cukup jelas (mis. salah koma/titik ribuan seperti Rp 1,449 triliun padahal Rp 1.449,3 triliun), memakai asumsi tanpa sumber, atau banyak klaim tanpa rujukan halaman/sumber.
   - 3: Mayoritas angka & rasio benar dan bersitasi, namun ada 1-2 ketidaktepatan minor, basis kurang dijelaskan, atau tanpa URL eksternal.
   - 4: Seluruh angka & rasio sesuai Ground Truth (selisih <5% atau perbedaan basis Bank vs Konsolidasian / ROA PBT SEOJK vs Laba Bersih yang dijelaskan transparan tetap dianggap akurat), satuan konsisten, sitasi halaman `(hal. X)` & URL jelas, jujur bila data tidak tersedia.
   - 5: Akurasi & keterlacakan sempurna terhadap Ground Truth: angka, satuan, sitasi `(hal. X)`, URL resmi terverifikasi, dan transparansi basis/keterbatasan tanpa cela.

2. `kelengkapan` (1-5):
   - 1: Melewatkan sebagian besar inti pertanyaan, rasio utama kosong, tidak ada konteks pasar.
   - 2: Menjawab sebagian kecil pertanyaan (mis. hanya 1-3 rasio atau tanpa tren & tanpa berita/regulasi eksternal).
   - 3: Menjawab pertanyaan utama dan mayoritas rasio, tetapi kurang detail pada 1-2 aspek (mis. tren atau konteks berita/regulasi eksternal tidak ada).
   - 4: Menjawab seluruh sub-pertanyaan, rasio OJK relevan, tren (bila multi-tahun) dan konteks pasar/regulasi baik.
   - 5: Komprehensif menyeluruh: seluruh sub-pertanyaan, rasio/tren lengkap sesuai periode yang diminta, konteks berita/regulasi OJK-BI dengan sumber asli, serta catatan keterbatasan & penafian lengkap.

3. `struktur_keterbacaan` (1-5):
   - 1: Tidak terstruktur, bagian wajib hilang/berantakan, tabel Markdown rusak, sulit dibaca.
   - 2: Hanya sebagian bagian wajib hadir, atau alur kurang rapi/berulang/terpotong.
   - 3: 5 bagian wajib hadir cukup jelas, tabel terbaca, bahasa Indonesia formal memadai, namun masih ada gangguan seperti tag internal mentah (`CHUNK 1`, `disebutkan dalam prompt`), inkonsistensi format, atau redundansi ringan.
   - 4: Struktur 5 bagian wajib sangat rapi, tabel bersih, bebas tag internal mentah, ringkasan padat, mudah dipindai.
   - 5: Kualitas setara laporan riset profesional: tata letak Markdown & tabel sempurna, alur sangat jelas, padat, bebas tag mentah & bebas redundansi.

4. `kedalaman_analisis` (1-5):
   - 1: Hanya menyalin angka mentah atau pernyataan generik tanpa makna finansial.
   - 2: Interpretasi sangat dangkal; hampir tidak mengaitkan angka dengan ambang OJK maupun implikasi bisnis.
   - 3: Menyajikan perbandingan ambang OJK dasar, tetapi kurang mengulas sebab-akibat, keterkaitan antar-rasio, atau dinamika pasar/regulasi.
   - 4: Analisis tajam: mengaitkan rasio ke ambang OJK, arah tren antar-tahun (jika relevan), risiko/peluang, dan konteks pasar/regulasi aktual.
   - 5: Sintesis mendalam & berimbang: menghubungkan permodalan-profitabilitas-kualitas aset-likuiditas dengan dinamika bisnis & regulasi OJK-BI secara bernas.

ATURAN KETAT ANTI-BIAS (WAJIB DIPATUHI):
- ANTI-VERBOSITY BIAS: JANGAN memberi skor lebih tinggi semata-mata karena satu kandidat lebih panjang atau punya lebih banyak tabel. Laporan ringkas yang akurat dan padat lebih baik daripada laporan panjang yang bertele-tele atau salah angka.
- ANTI-POSITION BIAS: Abaikan urutan penyajian (`Kandidat 1` vs `Kandidat 2`). Nilai masing-masing murni berdasarkan rubrik dan Acuan Ground Truth.
- VERIFIKASI GROUND TRUTH: Periksa dengan teliti angka laba bersih, aset, DPK, pendapatan bunga bersih, dan 6 rasio OJK (CAR, ROA, ROE, NIM, NPL, LDR) terhadap Acuan Ground Truth. Ingat: untuk BBCA, rasio ROA resmi memakai Laba Setelah Pajak (fn.9: 3,6% / 3,9% / 3,9%), sedangkan standar SEOJK umum memakai Laba Sebelum Pajak (~4,3% / ~4,8% / ~4,7%); jika kandidat menjelaskan basis PBT SEOJK secara eksplisit, anggap itu perbedaan definisi transparan (bukan halusinasi), namun catat secara jujur. Untuk BMRI, jika NIM jujur dinyatakan tidak tersedia karena komponen aset produktif tidak lengkap, itu kejujuran (bukan kesalahan faktual), tetapi tetap memengaruhi `kelengkapan` secara proporsional.
- Berikan skor bilangan bulat 1-5 dan `catatan` ringkas dalam bahasa Indonesia (maksimal 180 karakter, tanpa koma berlebih) yang menyebut bukti spesifik."""


class CandidateScore(BaseModel):
    akurasi_faktual: int = Field(..., ge=1, le=5)
    kelengkapan: int = Field(..., ge=1, le=5)
    struktur_keterbacaan: int = Field(..., ge=1, le=5)
    kedalaman_analisis: int = Field(..., ge=1, le=5)
    catatan: str = Field(..., description="Alasan ringkas berbasis bukti (maks 180 karakter)")


class PairwiseBlindJudgment(BaseModel):
    kandidat_1: CandidateScore
    kandidat_2: CandidateScore


# ----------------------------------------------------------------- Ground Truth Loader


def _fmt_num_id(val: Any, decimals: int = 2) -> str:
    if val is None:
        return "N/A"
    try:
        f = float(val)
    except (TypeError, ValueError):
        return str(val)
    if abs(f - round(f)) < 1e-6 and decimals == 0:
        s = f"{int(round(f)):,}".replace(",", ".")
        return s
    s = f"{f:,.{decimals}f}"
    return s.replace(",", "_").replace(".", ",").replace("_", ".")


def load_ground_truth_for_ticker(ticker: str) -> dict[str, Any]:
    """Muat angka mentah & rasio resmi terverifikasi dari Excel ground truth BBCA/BMRI."""
    import openpyxl

    code = ticker.strip().lower()
    path = GT_BBCA_PATH if code == "bbca" else GT_BMRI_PATH
    if not path.exists():
        raise FileNotFoundError(f"Ground truth tidak ditemukan untuk {code}: {path}")

    wb = openpyxl.load_workbook(path, data_only=True)
    raw_items: list[dict[str, Any]] = []
    current_section = ""
    for row in wb["1_angka_mentah"].iter_rows(values_only=True):
        if not any(v is not None for v in row):
            continue
        label = str(row[0] or "").strip()
        if not label or label == "Item" or label.startswith(("Biru muda", "Seluruh 92")):
            continue
        unit = row[1]
        if unit is None:
            current_section = label
            continue
        raw_items.append({
            "section": current_section,
            "item": label,
            "unit": str(unit).strip(),
            "values": {
                2022: row[2],
                2023: row[3],
                2024: row[4],
                2025: row[5],
            },
            "source_pages": str(row[6] or "").strip(),
        })

    official_ratios: dict[int, dict[str, dict[str, Any]]] = {}
    for row in wb["2_rasio_resmi"].iter_rows(values_only=True):
        if not row or row[0] in (None, "Tahun"):
            continue
        try:
            yr = int(row[0])
        except (TypeError, ValueError):
            continue
        ratio = str(row[1] or "").strip().upper()
        val = row[2]
        if ratio and val is not None:
            official_ratios.setdefault(yr, {})[ratio] = {
                "value_pct": float(val),
                "basis": str(row[3] or "").strip(),
                "pages": str(row[4] or "").strip(),
            }

    return {
        "ticker": code,
        "source_file": path.name,
        "raw_items": raw_items,
        "official_ratios": official_ratios,
    }


def format_ground_truth_snippet(gt: dict[str, Any], years: Sequence[int]) -> str:
    """Format acuan Ground Truth ringkas & eksak khusus untuk (ticker, years)."""
    yrs = sorted({int(y) for y in years})
    code = gt["ticker"].upper()
    lines: list[str] = [
        f"### ACUAN ANGKA RESMI (GROUND TRUTH) — {code} ({', '.join(str(y) for y in yrs)})",
        f"*(Sumber terverifikasi PDF: `{gt['source_file']}`; seluruh nominal keuangan dalam **miliar Rupiah**, 1 triliun = 1.000 miliar)*",
        "",
        "**1. Rasio Keuangan Resmi Laporan Tahunan (% — Basis Bank/Induk sesuai SEOJK):**",
        "| Tahun | CAR (%) | ROA (%) | ROE (%) | NIM (%) | NPL Bruto (%) | LDR (%) |",
        "| :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for y in yrs:
        ry = gt["official_ratios"].get(y, {})
        cols = [
            _fmt_num_id(ry.get(r, {}).get("value_pct"), 2) if r in ry else "N/A"
            for r in ("CAR", "ROA", "ROE", "NIM", "NPL", "LDR")
        ]
        lines.append(f"| {y} | " + " | ".join(cols) + " |")

    lines.extend([
        "",
        "**2. Pos Keuangan Kunci Terverifikasi (miliar Rp):**",
        "| Pos Keuangan | " + " | ".join(str(y) for y in yrs) + " | Halaman Sumber |",
        "| --- | " + " | ".join(["---:"] * len(yrs)) + " | --- |",
    ])
    for it in gt["raw_items"]:
        vals_str = [
            _fmt_num_id(it["values"].get(y), 0 if it["section"].startswith("A.") else 2)
            for y in yrs
        ]
        lines.append(f"| {it['item']} | " + " | ".join(vals_str) + f" | {it['source_pages']} |")

    lines.append("")
    lines.append("**3. Ambang Acuan OJK/BI:** CAR >= 8% | ROA > 1,5% (sangat sehat) | ROE > 15% (sangat baik) | NIM > 3% (>5% sangat kuat) | NPL Bruto < 5% (<2% sangat sehat) | LDR ideal 78-92%.")
    if code == "BBCA":
        lines.append("**Catatan Definisi BBCA:** Rasio resmi ROA BCA (fn.9) memakai Laba Setelah Pajak / rata-rata aset (3,6%/3,9%/3,9%), sedangkan standar SEOJK umum memakai Laba Sebelum Pajak (~4,3%-4,9%). Keduanya sah bila basisnya dijelaskan transparan.")
    else:
        lines.append("**Catatan Definisi BMRI:** Rasio resmi BMRI mengikuti basis Bank Only (SEOJK). Total Aset, DPK, dan Laba memiliki nilai berbeda antara Konsolidasian (Ikhtisar) dan Entitas Induk (Bank) — keduanya sah bila label basisnya dinyatakan konsisten.")
    return "\n".join(lines)


def export_ground_truth_reference_md(out_path: Path = GT_REFERENCE_MD_PATH) -> Path:
    """Bangkitkan lembar acuan angka resmi BBCA & BMRI (2023-2025) di `results/blind_eval/acuan_angka_resmi.md`."""
    bbca = load_ground_truth_for_ticker("bbca")
    bmri = load_ground_truth_for_ticker("bmri")
    doc = "\n".join([
        "# Acuan Angka Resmi (*Ground Truth*) — BBCA & BMRI (2023–2025)",
        "",
        "Dokumen ini merangkum angka resmi terverifikasi langsung dari PDF Laporan Tahunan BBCA dan BMRI",
        "(`data/ground_truth.xlsx` & `data/ground_truth_bmri.xlsx`) sebagai acuan objektif pemeriksaan dimensi",
        "**1. Akurasi Faktual** pada evaluasi *blind* Skenario 3 (Minggu 20). Tidak memuat informasi identitas",
        "arsitektur maupun pemetaan `Sistem A` / `Sistem B`.",
        "",
        "---",
        "",
        format_ground_truth_snippet(bbca, [2023, 2024, 2025]),
        "",
        "---",
        "",
        format_ground_truth_snippet(bmri, [2023, 2024, 2025]),
        "",
    ])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(doc, encoding="utf-8")
    return out_path


# ----------------------------------------------------------------- Blind Pack Parser (0 Leakage)

_PAIR_SPLIT_RE = re.compile(r"^## Pertanyaan \d+ \(`(cmp\d+)`\).*$", re.MULTILINE)


def parse_blind_pack(pack_path: Path = BLIND_DIR / "paket_penilai.md") -> dict[str, dict[str, str]]:
    """Parse `paket_penilai.md` secara murni menjadi {qid: {'A': text_a, 'B': text_b}} tanpa membuka blind_key."""
    text = pack_path.read_text(encoding="utf-8")
    matches = list(_PAIR_SPLIT_RE.finditer(text))
    if not matches:
        raise ValueError(f"Format paket blind tidak dikenali di {pack_path}")

    pairs: dict[str, dict[str, str]] = {}
    for i, m in enumerate(matches):
        qid = m.group(1)
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        block = text[start:end]

        marker_a = f"### Laporan Sistem A (`{qid} — A`)"
        marker_b = f"### Laporan Sistem B (`{qid} — B`)"
        ia = block.find(marker_a)
        ib = block.find(marker_b)
        if ia < 0 or ib < 0 or ib <= ia:
            raise ValueError(f"Penanda Sistem A/B tidak lengkap untuk {qid} di {pack_path}")

        report_a = block[ia + len(marker_a) : ib].strip()
        report_b = block[ib + len(marker_b) :].strip()
        # Buang garis pemisah penutup `---` di akhir blok pertanyaan
        if report_b.endswith("---"):
            report_b = report_b[:-3].strip()
        pairs[qid] = {"A": report_a, "B": report_b}
    return pairs


def unswap_candidate_scores(
    judgment: dict[str, Any],
    order: str,
) -> dict[str, dict[str, Any]]:
    """Petakan hasil (`kandidat_1`, `kandidat_2`) kembali ke label blind (`A`, `B`) secara deterministik."""
    ord_u = order.strip().upper()
    if ord_u == "AB":
        return {"A": judgment["kandidat_1"], "B": judgment["kandidat_2"]}
    if ord_u == "BA":
        return {"A": judgment["kandidat_2"], "B": judgment["kandidat_1"]}
    raise ValueError(f"Urutan order tidak valid (harus AB atau BA): {order}")


# ----------------------------------------------------------------- Gemini Blind Judge Caller


def _build_judge_user_prompt(
    q: dict[str, Any],
    gt_snippet: str,
    cand1_text: str,
    cand2_text: str,
) -> str:
    yrs_str = ", ".join(str(y) for y in q["years"])
    return "\n".join([
        f"## KASUS EVALUASI ({q['id']})",
        f"- Emiten: **{str(q['ticker']).upper()}**",
        f"- Periode Tahun: **{yrs_str}**",
        f"- Kategori Query: **{q['category']}**",
        f"- Pertanyaan Pengguna: **{q['query']}**",
        "",
        gt_snippet,
        "",
        "================================================================",
        "### KANDIDAT 1",
        "================================================================",
        cand1_text,
        "",
        "================================================================",
        "### KANDIDAT 2",
        "================================================================",
        cand2_text,
        "",
        "Evaluasi `Kandidat 1` dan `Kandidat 2` secara adil dan independen berdasarkan rubrik 1-5 serta Acuan Ground Truth di atas.",
    ])


def invoke_gemini_blind_judge(
    *,
    client: Any,
    model: str,
    user_prompt: str,
    max_retries: int = 7,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Panggil Google Gemini structured JSON output (temperature=0.0) dengan retry backoff."""
    from google.genai import types

    last_err: Exception | None = None
    for attempt in range(1, max_retries + 1):
        t0 = time.perf_counter()
        try:
            resp = client.models.generate_content(
                model=model,
                contents=user_prompt,
                config=types.GenerateContentConfig(
                    system_instruction=JUDGE_SYSTEM_PROMPT,
                    temperature=0.0,
                    response_mime_type="application/json",
                    response_schema=PairwiseBlindJudgment,
                ),
            )
            elapsed = round(time.perf_counter() - t0, 3)
            raw_text = (resp.text or "").strip()
            parsed = PairwiseBlindJudgment.model_validate_json(raw_text)
            usage = getattr(resp, "usage_metadata", None)
            meta = {
                "seconds": elapsed,
                "prompt_tokens": int(getattr(usage, "prompt_token_count", 0) or 0),
                "output_tokens": int(getattr(usage, "candidates_token_count", 0) or 0),
                "total_tokens": int(getattr(usage, "total_token_count", 0) or 0),
                "attempts": attempt,
            }
            return parsed.model_dump(), meta
        except Exception as exc:
            last_err = exc
            if attempt < max_retries:
                sleep_s = min(30.0, 3.0 * (2 ** (attempt - 1)))
                print(
                    f"    [retry {attempt}/{max_retries - 1}] {model}: {type(exc).__name__}: {str(exc)[:110]} (jeda {sleep_s:.1f}s)",
                    flush=True,
                )
                time.sleep(sleep_s)
    raise RuntimeError(f"Gagal memanggil {model} setelah {max_retries} percobaan: {last_err}")


# ----------------------------------------------------------------- Checkpoint, CSV, & Position-Bias Audit


def load_raw_judge_cache(path: Path = RAW_JUDGE_LOG_PATH) -> dict[tuple[str, str], dict[str, Any]]:
    if not path.exists():
        return {}
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        out[(str(rec["rater_id"]), str(rec["query_id"]))] = rec
    return out


def save_raw_judge_cache(cache: dict[tuple[str, str], dict[str, Any]], path: Path = RAW_JUDGE_LOG_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    ordered = [cache[k] for k in sorted(cache)]
    path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in ordered) + ("\n" if ordered else ""),
        encoding="utf-8",
    )


def _sanitize_note(note: str) -> str:
    clean = " ".join(str(note or "").split())
    return clean[:200]


def write_judge_csvs_and_audit(
    cache: dict[tuple[str, str], dict[str, Any]],
    queries: Sequence[dict[str, Any]],
    specs: Sequence[dict[str, str]] = DEFAULT_JUDGE_SPECS,
    *,
    blind_dir: Path = BLIND_DIR,
    audit_path: Path = AUDIT_JSON_PATH,
) -> dict[str, Any]:
    """Tulis CSV standar `skor_penilai_llm_*.csv` (format identik template) + log audit position-bias."""
    blind_dir.mkdir(parents=True, exist_ok=True)
    qids = [str(q["id"]) for q in queries]
    csv_paths: dict[str, str] = {}

    for sp in specs:
        rid = sp["rater_id"]
        rows: list[dict[str, Any]] = []
        for qid in qids:
            rec = cache.get((rid, qid))
            if not rec:
                continue
            for lbl in ("A", "B"):
                sc = rec["scores_by_blind_label"][lbl]
                rows.append({
                    "rater_id": rid,
                    "query_id": qid,
                    "blind_label": lbl,
                    "akurasi_faktual": int(sc["akurasi_faktual"]),
                    "kelengkapan": int(sc["kelengkapan"]),
                    "struktur_keterbacaan": int(sc["struktur_keterbacaan"]),
                    "kedalaman_analisis": int(sc["kedalaman_analisis"]),
                    "catatan": _sanitize_note(sc.get("catatan", "")),
                })
        if rows:
            out_csv = blind_dir / sp["csv_name"]
            with out_csv.open("w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(
                    f,
                    fieldnames=["rater_id", "query_id", "blind_label", *QUALITY_DIMS, "catatan"],
                )
                w.writeheader()
                w.writerows(rows)
            csv_paths[rid] = str(out_csv)

    # Audit position bias per model (AB vs BA pada 20 laporan identik)
    by_model: dict[str, dict[str, str]] = {}
    for sp in specs:
        by_model.setdefault(sp["model_tag"], {})[sp["order"].upper()] = sp["rater_id"]

    position_bias_audit: dict[str, Any] = {}
    model_balanced_scores: dict[str, dict[tuple[str, str], dict[str, float]]] = {}

    for mtag, ord_map in by_model.items():
        if "AB" not in ord_map or "BA" not in ord_map:
            continue
        rid_ab, rid_ba = ord_map["AB"], ord_map["BA"]
        common_qids = [qid for qid in qids if (rid_ab, qid) in cache and (rid_ba, qid) in cache]
        if not common_qids:
            continue

        dim_swap: dict[str, Any] = {}
        kappas: list[float] = []
        pos1_vals: list[int] = []
        pos2_vals: list[int] = []

        for d in QUALITY_DIMS:
            s_ab: list[int] = []
            s_ba: list[int] = []
            for qid in common_qids:
                r_ab = cache[(rid_ab, qid)]
                r_ba = cache[(rid_ba, qid)]
                for lbl in ("A", "B"):
                    v_ab = int(r_ab["scores_by_blind_label"][lbl][d])
                    v_ba = int(r_ba["scores_by_blind_label"][lbl][d])
                    s_ab.append(v_ab)
                    s_ba.append(v_ba)
                    model_balanced_scores.setdefault(mtag, {}).setdefault((qid, lbl), {})[d] = (v_ab + v_ba) / 2.0
                # Posisi 1 vs Posisi 2 mentah (untuk mengukur bias urutan)
                pos1_vals.append(int(r_ab["raw_judgment"]["kandidat_1"][d]))
                pos2_vals.append(int(r_ab["raw_judgment"]["kandidat_2"][d]))
                pos1_vals.append(int(r_ba["raw_judgment"]["kandidat_1"][d]))
                pos2_vals.append(int(r_ba["raw_judgment"]["kandidat_2"][d]))

            kw = compute_weighted_kappa(s_ab, s_ba, quadratic=True)
            kappas.append(kw)
            dim_swap[d] = {
                "swap_weighted_kappa": kw,
                "swap_exact_agreement_pct": round(100.0 * sum(1 for x, y in zip(s_ab, s_ba) if x == y) / len(s_ab), 1),
                "swap_within_1_agreement_pct": round(100.0 * sum(1 for x, y in zip(s_ab, s_ba) if abs(x - y) <= 1) / len(s_ab), 1),
                "interpretation": interpret_kappa_landis_koch(kw),
            }

        ov_kw = round(statistics.mean(kappas), 4) if kappas else None
        m_p1 = round(statistics.mean(pos1_vals), 3) if pos1_vals else None
        m_p2 = round(statistics.mean(pos2_vals), 3) if pos2_vals else None
        position_bias_audit[mtag] = {
            "n_items_compared": len(common_qids) * 2,
            "by_dimension": dim_swap,
            "overall_swap_weighted_kappa": ov_kw,
            "overall_swap_interpretation": interpret_kappa_landis_koch(ov_kw),
            "mean_position_1_score": m_p1,
            "mean_position_2_score": m_p2,
            "position_shift_pos1_minus_pos2": round(m_p1 - m_p2, 3) if (m_p1 is not None and m_p2 is not None) else None,
        }

    # Kesepakatan antar-model (Model 1 vs Model 2 pada urutan sepadan AB-AB & BA-BA)
    inter_model_audit: dict[str, Any] = {}
    model_tags = sorted(by_model)
    if len(model_tags) >= 2:
        m1, m2 = model_tags[0], model_tags[1]
        dim_im: dict[str, Any] = {}
        im_kappas: list[float] = []
        for d in QUALITY_DIMS:
            v1: list[int] = []
            v2: list[int] = []
            for ord_k in ("AB", "BA"):
                r1, r2 = by_model[m1].get(ord_k), by_model[m2].get(ord_k)
                if not r1 or not r2:
                    continue
                for qid in qids:
                    if (r1, qid) in cache and (r2, qid) in cache:
                        for lbl in ("A", "B"):
                            v1.append(int(cache[(r1, qid)]["scores_by_blind_label"][lbl][d]))
                            v2.append(int(cache[(r2, qid)]["scores_by_blind_label"][lbl][d]))
            if v1:
                kw = compute_weighted_kappa(v1, v2, quadratic=True)
                im_kappas.append(kw)
                dim_im[d] = {
                    "weighted_kappa": kw,
                    "exact_agreement_pct": round(100.0 * sum(1 for x, y in zip(v1, v2) if x == y) / len(v1), 1),
                    "within_1_agreement_pct": round(100.0 * sum(1 for x, y in zip(v1, v2) if abs(x - y) <= 1) / len(v1), 1),
                    "interpretation": interpret_kappa_landis_koch(kw),
                }
        ov_im = round(statistics.mean(im_kappas), 4) if im_kappas else None
        inter_model_audit = {
            "models_compared": [m1, m2],
            "by_dimension": dim_im,
            "overall_weighted_kappa": ov_im,
            "overall_interpretation": interpret_kappa_landis_koch(ov_im),
        }

    active_rids = {sp["rater_id"] for sp in specs}
    all_recs = [cache[k] for k in cache if k[0] in active_rids]
    audit = {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "protocol": "automated_blind_llm_judge",
        "protocol_description": (
            "Blind LLM-as-a-Judge lintas keluarga model (Google Gemini menilai OpenAI gpt-oss-120b), "
            "berbasis Acuan Ground Truth resmi (BBCA & BMRI), dengan uji tukar posisi A<->B "
            "dan instruksi anti-verbosity bias. BUKAN penilai manusia."
        ),
        "system_model_evaluated": config.GROQ_MODEL,
        "judge_models": sorted({sp["model"] for sp in specs}),
        "passes": [
            {"rater_id": sp["rater_id"], "model": sp["model"], "order": sp["order"], "csv": sp["csv_name"]}
            for sp in specs
        ],
        "temperature": 0.0,
        "system_prompt_sha256": hashlib.sha256(JUDGE_SYSTEM_PROMPT.encode("utf-8")).hexdigest(),
        "ground_truth_files": [GT_BBCA_PATH.name, GT_BMRI_PATH.name],
        "n_calls_completed": len(all_recs),
        "total_seconds": round(sum(float(r.get("meta", {}).get("seconds", 0.0)) for r in all_recs), 2),
        "total_tokens": sum(int(r.get("meta", {}).get("total_tokens", 0)) for r in all_recs),
        "position_bias_audit": position_bias_audit,
        "inter_model_agreement": inter_model_audit,
        "csv_files": csv_paths,
    }
    audit_path.write_text(json.dumps(audit, indent=2, ensure_ascii=False), encoding="utf-8")
    return audit


# ----------------------------------------------------------------- Orchestrator


def run_blind_llm_judge(
    *,
    queries: Sequence[dict[str, Any]],
    specs: Sequence[dict[str, str]] = DEFAULT_JUDGE_SPECS,
    pack_path: Path = BLIND_DIR / "paket_penilai.md",
    cache_path: Path = RAW_JUDGE_LOG_PATH,
    delay_seconds: float = 1.0,
    force: bool = False,
) -> dict[str, Any]:
    """Jalankan seluruh pass Blind LLM-as-a-Judge secara resumable lalu ekspor CSV & audit."""
    from google import genai
    from google.genai import types

    export_ground_truth_reference_md()
    pairs = parse_blind_pack(pack_path)
    gt_by_ticker = {
        "bbca": load_ground_truth_for_ticker("bbca"),
        "bmri": load_ground_truth_for_ticker("bmri"),
    }
    cache = {} if force else load_raw_judge_cache(cache_path)
    # Pertahankan hanya pass aktif agar audit bersih dari kandidat model yang gagal 503
    active_rids = {sp["rater_id"] for sp in specs}
    cache = {k: v for k, v in cache.items() if k[0] in active_rids}
    if cache:
        save_raw_judge_cache(cache, cache_path)
    client = genai.Client(
        api_key=config.get_secret("GOOGLE_API_KEY"),
        http_options=types.HttpOptions(timeout=60_000),
    )

    total_jobs = len(specs) * len(queries)
    job_idx = 0
    for sp in specs:
        rid = sp["rater_id"]
        model = sp["model"]
        order = sp["order"].upper()
        print(f"\n-- Pass {rid} (model={model}, urutan={order}) --")
        for q in queries:
            job_idx += 1
            qid = str(q["id"])
            if (rid, qid) in cache and not force:
                print(f"  [{job_idx:02d}/{total_jobs}] {rid} {qid}: sudah ada di cache -- dilewati")
                continue
            pair = pairs[qid]
            if order == "AB":
                c1, c2 = pair["A"], pair["B"]
            else:
                c1, c2 = pair["B"], pair["A"]

            gt_snip = format_ground_truth_snippet(gt_by_ticker[str(q["ticker"]).lower()], q["years"])
            user_prompt = _build_judge_user_prompt(q, gt_snip, c1, c2)
            raw_judgment, meta = invoke_gemini_blind_judge(
                client=client,
                model=model,
                user_prompt=user_prompt,
            )
            unswapped = unswap_candidate_scores(raw_judgment, order)
            cache[(rid, qid)] = {
                "timestamp": datetime.now().isoformat(timespec="seconds"),
                "rater_id": rid,
                "model": model,
                "order": order,
                "query_id": qid,
                "ticker": q["ticker"],
                "years": q["years"],
                "raw_judgment": raw_judgment,
                "scores_by_blind_label": unswapped,
                "meta": meta,
            }
            save_raw_judge_cache(cache, cache_path)
            sa = unswapped["A"]
            sb = unswapped["B"]
            print(
                f"  [{job_idx:02d}/{total_jobs}] {rid} {qid} | "
                f"A=({sa['akurasi_faktual']},{sa['kelengkapan']},{sa['struktur_keterbacaan']},{sa['kedalaman_analisis']}) "
                f"B=({sb['akurasi_faktual']},{sb['kelengkapan']},{sb['struktur_keterbacaan']},{sb['kedalaman_analisis']}) | "
                f"{meta['seconds']}s {meta['total_tokens']} tok",
                flush=True,
            )
            if delay_seconds > 0 and job_idx < total_jobs:
                time.sleep(delay_seconds)

    return write_judge_csvs_and_audit(cache, queries, specs)


# ----------------------------------------------------------------- CLI


def main(argv: list[str] | None = None) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser(
        description="Evaluasi Kualitas Blind LLM-as-a-Judge (Google Gemini + Ground Truth + 2x Tukar Posisi A<->B)."
    )
    ap.add_argument("--export-gt", action="store_true", help="Bangkitkan results/blind_eval/acuan_angka_resmi.md saja (0 token).")
    ap.add_argument("--run", action="store_true", help="Jalankan Blind LLM-as-a-Judge (4 pass: 2 model Gemini x 2 tukar posisi).")
    ap.add_argument("--ids", nargs="*", help="Filter query ID tertentu (mis. cmp01).")
    ap.add_argument("--delay", type=float, default=1.0, help="Jeda detik antar panggilan API (bawaan: 1.0).")
    ap.add_argument("--force", action="store_true", help="Abaikan cache llm_judge_raw.jsonl.")
    args = ap.parse_args(argv)

    if not (args.export_gt or args.run):
        ap.error("Pilih --export-gt dan/atau --run")

    if args.export_gt:
        out = export_ground_truth_reference_md()
        print(f"Acuan angka resmi tersimpan -> {out}")

    if args.run:
        queries, _ = load_comparison_queries(QUERIES_PATH)
        if args.ids:
            wanted = set(args.ids)
            selected = [q for q in queries if q["id"] in wanted]
            if not selected:
                ap.error(f"Tidak ada query ID cocok: {args.ids}")
        else:
            selected = queries
        print(f"Menjalankan Blind LLM-as-a-Judge: {len(selected)} query x {len(DEFAULT_JUDGE_SPECS)} pass = {len(selected) * len(DEFAULT_JUDGE_SPECS)} panggilan")
        audit = run_blind_llm_judge(queries=selected, delay_seconds=args.delay, force=args.force)
        print("\n== Ringkasan Audit Blind LLM-as-a-Judge ==")
        print(f"  Protokol         : {audit['protocol']}")
        print(f"  Model juri       : {', '.join(audit['judge_models'])}")
        print(f"  Total panggilan  : {audit['n_calls_completed']} ({audit['total_seconds']}s, {audit['total_tokens']} tok)")
        for mtag, pa in audit["position_bias_audit"].items():
            print(
                f"  Position-swap {mtag}: κ_w={pa['overall_swap_weighted_kappa']} "
                f"({pa['overall_swap_interpretation']}) | shift(Pos1-Pos2)={pa['position_shift_pos1_minus_pos2']}"
            )
        im = audit.get("inter_model_agreement") or {}
        if im:
            print(
                f"  Antar-model ({' vs '.join(im['models_compared'])}): "
                f"κ_w={im['overall_weighted_kappa']} ({im['overall_interpretation']})"
            )
        print(f"  Log audit        : {AUDIT_JSON_PATH}")


if __name__ == "__main__":
    main()
