"""
Minggu 20 (tugas 20.1-20.7, Keputusan 20.A-20.D) -- Skenario 3: Perbandingan Multi-Agent
LangGraph (`src/agents/graph.py`) vs Baseline Single-Agent ReAct (`src/baseline/single_agent.py`)
pada 10 query identik x 3 run independen = 60 run terkontrol.
docs/PANDUAN_MINGGU20.md.

Prinsip kesetaraan eksperimen (20.2-20.3):
  - Model LLM identik (`openai/gpt-oss-120b`, `temperature=0.0`);
  - `reasoning_effort` disamakan (`"medium"`) pada kedua arsitektur lewat context manager sementara
    tanpa memodifikasi kode `src/` (menjaga GATE 5 Feature Freeze);
  - Knowledge base (ChromaDB + BM25 RRF) & Tavily API identik;
  - Metrik otomatis diukur seragam pada laporan Markdown akhir kedua sistem, dan waktu eksekusi
    WAJIB dilaporkan berdampingan dengan total token (termasuk token penalaran).

Arsitektur 3-tahap resumable:
  1. `--run`           : jalankan 10 query x 2 sistem x N run -> `results/comparison_runs.jsonl`;
  2. `--prepare-blind` : pilih run median, acak A/B (seed=42, 0 kebocoran label) -> `results/blind_eval/`;
  3. `--report`        : hitung metrik otomatis + (bila tersedia) skor blind & Quadratic Weighted
                         Cohen's Kappa -> `results/comparison.csv`, `results/comparison_summary.json`,
                         `results/comparison_auto_chart.png`, & `results/comparison_quality_chart.png`.

Jalankan:
  python -m eval.comparison_eval --run --runs 1 --ids cmp01
  python -m eval.comparison_eval --run --runs 3
  python -m eval.comparison_eval --prepare-blind
  python -m eval.comparison_eval --report
"""

import argparse
import contextlib
import csv
import hashlib
import json
import math
import random
import re
import statistics
import sys
import time
from collections.abc import Iterator, Sequence
from datetime import datetime
from itertools import combinations
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import config
from src import ratio_profiles as rp

QUERIES_PATH = config.EVAL_DATASETS / "comparison_queries.jsonl"
RUNS_PATH = config.RESULTS / "comparison_runs.jsonl"
SUMMARY_JSON_PATH = config.RESULTS / "comparison_summary.json"
COMPARISON_CSV_PATH = config.RESULTS / "comparison.csv"
CHART_AUTO_PATH = config.RESULTS / "comparison_auto_chart.png"
CHART_QUALITY_PATH = config.RESULTS / "comparison_quality_chart.png"
BLIND_DIR = config.RESULTS / "blind_eval"

ARCHITECTURES: tuple[str, ...] = ("multi_agent", "single_agent")
CATEGORIES: tuple[str, ...] = ("faktual", "analisis_rasio", "komparatif", "komprehensif")
CATEGORY_LABELS: dict[str, str] = {
    "faktual": "Faktual",
    "analisis_rasio": "Analisis Rasio",
    "komparatif": "Komparatif",
    "komprehensif": "Komprehensif",
}
QUALITY_DIMS: tuple[str, ...] = (
    "akurasi_faktual",
    "kelengkapan",
    "struktur_keterbacaan",
    "kedalaman_analisis",
)
QUALITY_DIM_LABELS: dict[str, str] = {
    "akurasi_faktual": "Akurasi Faktual",
    "kelengkapan": "Kelengkapan",
    "struktur_keterbacaan": "Struktur & Keterbacaan",
    "kedalaman_analisis": "Kedalaman Analisis",
}

COMPARISON_CSV_COLUMNS: tuple[str, ...] = (
    "query_id",
    "ticker",
    "years",
    "category",
    "architecture",
    "n_runs",
    "wall_seconds_mean",
    "wall_seconds_std",
    "parallel_saved_mean",
    "total_tokens_mean",
    "total_tokens_std",
    "llm_calls_mean",
    "tool_calls_mean",
    "ratios_reported_mean",
    "page_citations_mean",
    "unique_urls_mean",
    "all_sections_rate_pct",
    "ok_status_rate_pct",
    "hit_max_steps_count",
    "blind_akurasi_faktual",
    "blind_kelengkapan",
    "blind_struktur_keterbacaan",
    "blind_kedalaman_analisis",
    "blind_overall_mean",
)

_PAGE_CITE_RE = re.compile(r"\b(?:hal\.?|halaman)\s*\d+", re.IGNORECASE)
_PAGE_NUM_RE = re.compile(r"\b(?:hal\.?|halaman)\s*(\d+)", re.IGNORECASE)
_URL_RE = re.compile(r"https?://[^\s<>\]\)\"']+")
_DISCLAIMER_RE = re.compile(r"bukan\s+(?:merupakan\s+)?rekomendasi|informatif|akademis", re.IGNORECASE)
_SECTION_PATTERNS: dict[str, re.Pattern[str]] = {
    "ringkasan_eksekutif": re.compile(r"ringkasan\s+eksekutif", re.IGNORECASE),
    "rasio_interpretasi": re.compile(r"rasio.*interpretasi|rasio\s+keuangan", re.IGNORECASE),
    "tren_antar_tahun": re.compile(r"tren\s+antar\s+tahun|\btren\b", re.IGNORECASE),
    "konteks_pasar": re.compile(r"konteks\s+pasar", re.IGNORECASE),
    "kesimpulan": re.compile(r"kesimpulan", re.IGNORECASE),
}
_BLIND_LEAK_RE = re.compile(
    r"\b(?:multi[-_\s]?agent|single[-_\s]?agent|langgraph|baseline\s+single)\b",
    re.IGNORECASE,
)


# ----------------------------------------------------------------- Dataset & Checkpoint


def load_comparison_queries(path: Path = QUERIES_PATH) -> tuple[list[dict[str, Any]], str]:
    """Muat dataset 10 query identik terkunci beserta sidik jari SHA-256."""
    raw = path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    items = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line.strip()]
    return items, sha


def make_run_key(query_id: str, architecture: str, run_id: int) -> str:
    return f"{query_id}_{architecture}_r{int(run_id)}"


def _is_valid_run_record(rec: dict[str, Any]) -> bool:
    """Terima run sukses (>=1 token & laporan non-kosong) ATAU kegagalan arsitektur tercatat (bukan offline error)."""
    if rec.get("is_recorded_failure") and str(rec.get("status", "")).startswith("failed_"):
        return True
    if int(rec.get("total_tokens", 0)) <= 0:
        return False
    report = str(rec.get("report_md") or "").strip()
    return len(report) >= 80


def _classify_architectural_failure(exc: Exception) -> str | None:
    """Bedakan kegagalan arsitektur/model (400 tool_use_failed, recursion) dari gangguan jaringan sementara."""
    msg = str(exc).lower()
    if any(
        p in msg
        for p in (
            "called python tool",
            "not enabled for this request",
            "tool_use_failed",
            "failed_generation",
            "not in request.tools",
            "unknown tool",
        )
    ):
        return "failed_tool_use"
    if "recursion" in msg and "limit" in msg:
        return "failed_recursion_limit"
    if "error code: 400" in msg or "invalidrequesterror" in type(exc).__name__.lower():
        return "failed_api_400"
    return None


def _build_failure_record(
    qitem: dict[str, Any],
    architecture: str,
    run_id: int,
    *,
    effort: str,
    status: str,
    error_message: str,
    wall_seconds: float,
) -> dict[str, Any]:
    qid = str(qitem["id"])
    return {
        "run_key": make_run_key(qid, architecture, run_id),
        "query_id": qid,
        "ticker": str(qitem["ticker"]).strip().lower(),
        "years": [int(y) for y in qitem["years"]],
        "category": str(qitem["category"]),
        "query": str(qitem["query"]),
        "architecture": architecture,
        "run_id": int(run_id),
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "provider": config.get_llm_provider(),
        "model": config.GROQ_MODEL,
        "reasoning_effort": effort,
        "wall_seconds": round(wall_seconds, 3),
        "sum_node_seconds": round(wall_seconds, 3),
        "parallel_saved_seconds": 0.0,
        "llm_calls": 0,
        "tool_calls": 0,
        "total_tokens": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "status": status,
        "is_recorded_failure": True,
        "error_message": error_message[:350],
        "hit_max_steps": False,
        "tool_error_retries": 0,
        "internal_ratios_ok": 0,
        "internal_ratios_total": 6,
        "unauthorized_urls_count": 0,
        "uniform_metrics": extract_uniform_report_metrics("", sector="bank"),
        "report_md": "",
    }


def load_runs_map(path: Path = RUNS_PATH) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    out: dict[str, dict[str, Any]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        key = str(rec.get("run_key") or make_run_key(rec["query_id"], rec["architecture"], int(rec["run_id"])))
        out[key] = rec
    return out


def save_runs_map(runs_map: dict[str, dict[str, Any]], path: Path = RUNS_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    ordered = sorted(
        runs_map,
        key=lambda k: (
            str(runs_map[k].get("query_id", "")),
            str(runs_map[k].get("architecture", "")),
            int(runs_map[k].get("run_id", 0)),
        ),
    )
    lines = [json.dumps(runs_map[k], ensure_ascii=False) for k in ordered]
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


# ----------------------------------------------------------------- Pengukuran Seragam & Kesetaraan


def extract_uniform_report_metrics(report_md: str, sector: str = "bank") -> dict[str, Any]:
    """Hitung metrik otomatis secara IDENTIK pada teks Markdown keluaran Multi-Agent & Single-Agent."""
    text = report_md or ""
    sections = {k: bool(pat.search(text)) for k, pat in _SECTION_PATTERNS.items()}
    page_cites = _PAGE_CITE_RE.findall(text)
    unique_pages = sorted({int(m.group(1)) for m in _PAGE_NUM_RE.finditer(text)})
    urls = sorted({u.rstrip(".,;:!?)") for u in _URL_RE.findall(text)})

    profile = rp.get_profile(sector)
    ratios_reported: list[str] = []
    for rname in profile.ratio_names:
        # Deteksi baris tabel atau kalimat yang menyebut rasio disertai angka persentase valid
        if re.search(rf"\b{re.escape(rname)}\b[^\n]{{0,100}}\d+[.,]\d+\s*%", text, re.IGNORECASE):
            ratios_reported.append(rname)

    return {
        "all_sections_present": all(sections.values()),
        "sections_present": sections,
        "ratios_reported": ratios_reported,
        "ratios_reported_distinct": len(ratios_reported),
        "ratios_expected": len(profile.ratio_names),
        "page_citation_count": len(page_cites),
        "unique_page_count": len(unique_pages),
        "unique_url_count": len(urls),
        "has_disclaimer": bool(_DISCLAIMER_RE.search(text)),
        "markdown_chars": len(text),
        "word_count": len(text.split()),
    }


@contextlib.contextmanager
def uniform_reasoning_effort(effort: str = "medium", *, timeout_s: float = 90.0) -> Iterator[None]:
    """Samakan `reasoning_effort` & timeout HTTP kedua sistem tanpa mengubah `src/` (GATE 5 Freeze)."""
    old_main = config.REASONING_EFFORT
    old_ext = config.REASONING_EFFORT_EXTRACTION
    orig_get_llm = config.get_llm

    def _wrapped_get_llm(*args: Any, **kw: Any) -> Any:
        kw.setdefault("timeout", timeout_s)
        kw.setdefault("max_retries", 2)
        return orig_get_llm(*args, **kw)

    config.REASONING_EFFORT = effort
    config.REASONING_EFFORT_EXTRACTION = effort
    config.get_llm = _wrapped_get_llm  # type: ignore[assignment]
    try:
        yield
    finally:
        config.REASONING_EFFORT = old_main
        config.REASONING_EFFORT_EXTRACTION = old_ext
        config.get_llm = orig_get_llm  # type: ignore[assignment]


# ----------------------------------------------------------------- Tahap 1: Eksekusi 60 Run


def run_one_comparison(
    qitem: dict[str, Any],
    architecture: str,
    run_id: int,
    *,
    effort: str = "medium",
    log_timing: bool = True,
) -> dict[str, Any]:
    """Jalankan 1 run terkontrol untuk `(qitem, architecture, run_id)` pada `reasoning_effort` seragam."""
    qid = str(qitem["id"])
    ticker = str(qitem["ticker"]).strip().lower()
    years = [int(y) for y in qitem["years"]]
    year_arg: int | list[int] = years[0] if len(years) == 1 else years
    query = str(qitem["query"])

    with uniform_reasoning_effort(effort):
        if architecture == "multi_agent":
            from src.agents.graph import run_analysis

            res = run_analysis(
                query=query,
                ticker=ticker,
                year=year_arg,
                include_comparative_prev=True,
                parallel_market=True,
                log_timing=log_timing,
            )
            ts = res["timing_summary"]
            aud = res.get("report_audit") or {}
            ext_st = res.get("extraction_stats") or {}
            mkt_st = res.get("market_stats") or {}
            rep_st = res.get("report_stats") or {}
            report_md = str(res.get("report") or "")
            wall_s = float(ts.get("wall_seconds", 0.0))
            sum_node_s = float(ts.get("sum_node_seconds", wall_s))
            par_saved_s = float(ts.get("parallel_saved_seconds", 0.0))
            llm_calls = int(ts.get("total_llm_calls", 0))
            tool_calls = int(ext_st.get("tool_calls", 0)) + int(mkt_st.get("tavily_calls", 0))
            total_tokens = int(ts.get("total_tokens", 0))
            input_tokens = (
                int(ext_st.get("input_tokens", 0))
                + int(mkt_st.get("input_tokens", 0))
                + int(rep_st.get("input_tokens", 0))
            )
            output_tokens = (
                int(ext_st.get("output_tokens", 0))
                + int(mkt_st.get("output_tokens", 0))
                + int(rep_st.get("output_tokens", 0))
            )
            status = str(ts.get("overall_status", "unknown"))
            hit_max_steps = False
            tool_error_retries = int(ext_st.get("tool_error_retries", 0))
            internal_ratios_ok = int(aud.get("ratios_ok", 0))
            internal_ratios_total = int(aud.get("ratios_total", 0))
            unauth_urls = len(aud.get("unauthorized_urls_remaining") or [])
        elif architecture == "single_agent":
            from src.baseline.single_agent import run_single_agent

            res = run_single_agent(
                query=query,
                ticker=ticker,
                year=year_arg,
                max_steps=12,
                log_timing=log_timing,
            )
            ts = res["timing_summary"]
            report_md = str(res.get("report") or "")
            wall_s = float(ts.get("wall_seconds", 0.0))
            sum_node_s = wall_s
            par_saved_s = 0.0
            llm_calls = int(ts.get("llm_calls", 0))
            tool_calls = int(ts.get("tool_calls", 0))
            total_tokens = int(ts.get("total_tokens", 0))
            input_tokens = int(ts.get("input_tokens", 0))
            output_tokens = int(ts.get("output_tokens", 0))
            status = str(ts.get("overall_status", res.get("status", "unknown")))
            hit_max_steps = bool(res.get("hit_max_steps", False))
            tool_error_retries = int(ts.get("tool_error_retries", 0))
            ma = res.get("metrics_auto") or {}
            internal_ratios_ok = int(ma.get("ratios_reported_count", 0))
            internal_ratios_total = int(ma.get("ratios_expected_per_year", 6))
            unauth_urls = 0
        else:
            raise ValueError(f"Arsitektur tidak dikenal: {architecture}")

    uniform = extract_uniform_report_metrics(report_md, sector="bank")
    return {
        "run_key": make_run_key(qid, architecture, run_id),
        "query_id": qid,
        "ticker": ticker,
        "years": years,
        "category": str(qitem["category"]),
        "query": query,
        "architecture": architecture,
        "run_id": int(run_id),
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "provider": config.get_llm_provider(),
        "model": config.GROQ_MODEL,
        "reasoning_effort": effort,
        "wall_seconds": round(wall_s, 3),
        "sum_node_seconds": round(sum_node_s, 3),
        "parallel_saved_seconds": round(par_saved_s, 3),
        "llm_calls": llm_calls,
        "tool_calls": tool_calls,
        "total_tokens": total_tokens,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "status": status,
        "hit_max_steps": hit_max_steps,
        "tool_error_retries": tool_error_retries,
        "internal_ratios_ok": internal_ratios_ok,
        "internal_ratios_total": internal_ratios_total,
        "unauthorized_urls_count": unauth_urls,
        "uniform_metrics": uniform,
        "report_md": report_md,
    }


def execute_comparison_runs(
    queries: Sequence[dict[str, Any]],
    *,
    n_runs: int = 3,
    architectures: Sequence[str] = ARCHITECTURES,
    effort: str = "medium",
    runs_path: Path = RUNS_PATH,
    run_delay: float = 2.0,
    force: bool = False,
) -> dict[str, dict[str, Any]]:
    """Jalankan hingga 60 run (10 query x 2 arsitektur x 3 run) secara resumable."""
    raw_map = {} if force else load_runs_map(runs_path)
    runs_map = {k: v for k, v in raw_map.items() if _is_valid_run_record(v)}

    jobs = [
        (q, arch, r_id)
        for q in queries
        for r_id in range(1, n_runs + 1)
        for arch in architectures
    ]
    total_jobs = len(jobs)

    for idx, (q, arch, r_id) in enumerate(jobs, start=1):
        key = make_run_key(str(q["id"]), arch, r_id)
        if key in runs_map and not force:
            print(f"  [{idx:02d}/{total_jobs}] {key}: sudah ada di cache -- dilewati", flush=True)
            continue

        print(
            f"  [{idx:02d}/{total_jobs}] {key} ({q['ticker']}/{q['category']}, effort={effort}): menjalankan...",
            flush=True,
        )
        rec: dict[str, Any] | None = None
        last_exc: Exception | None = None
        t_job = time.perf_counter()
        for attempt in (1, 2):
            t_att = time.perf_counter()
            try:
                rec = run_one_comparison(q, arch, r_id, effort=effort)
                if _is_valid_run_record(rec):
                    break
                last_exc = RuntimeError(
                    f"{key}: run gagal/kosong (tokens={rec['total_tokens']}, chars={len(rec['report_md'])})"
                )
            except Exception as exc:
                last_exc = exc
                t_job = time.perf_counter() - t_att
            if attempt == 1:
                print(f"  [{idx:02d}/{total_jobs}] {key}: gangguan ({str(last_exc)[:140]}), ulangi 1x dalam 3 s...", flush=True)
                time.sleep(3.0)

        if rec is None or not _is_valid_run_record(rec):
            fail_status = _classify_architectural_failure(last_exc) if last_exc is not None else None
            if fail_status is not None:
                rec = _build_failure_record(
                    q,
                    arch,
                    r_id,
                    effort=effort,
                    status=fail_status,
                    error_message=str(last_exc),
                    wall_seconds=float(t_job),
                )
            else:
                raise RuntimeError(f"{key}: gagal jaringan/tak terduga setelah 2 percobaan: {last_exc}") from last_exc
        runs_map[key] = rec
        save_runs_map(runs_map, runs_path)
        um = rec["uniform_metrics"]
        if rec.get("is_recorded_failure"):
            print(
                f"  [{idx:02d}/{total_jobs}] {key}: GAGAL ARSITEKTUR TERCATAT | status={rec['status']} | "
                f"wall={rec['wall_seconds']:.2f} s | err={str(rec.get('error_message', ''))[:100]}",
                flush=True,
            )
        else:
            print(
                f"  [{idx:02d}/{total_jobs}] {key}: selesai | status={rec['status']} | "
                f"wall={rec['wall_seconds']:.2f} s | tok={rec['total_tokens']:,} | llm={rec['llm_calls']} | "
                f"rasio={um['ratios_reported_distinct']}/6 | hal={um['page_citation_count']} | url={um['unique_url_count']}",
                flush=True,
            )
        if run_delay > 0 and idx < total_jobs:
            time.sleep(run_delay)

    return runs_map


# ----------------------------------------------------------------- Tahap 2: Paket Evaluasi Blind (20.4-20.5)


def sanitize_report_for_blind(report_md: str) -> str:
    """Hilangkan jejak nama arsitektur agar penilai blind tidak bisa menebak sumber sistem."""
    cleaned = _BLIND_LEAK_RE.sub("Sistem Analisis", report_md or "")
    return cleaned.strip()


def _pick_median_run(runs: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Pilih run median dari run yang selesai menghasilkan laporan; fallback ke run tercatat bila semua gagal."""
    completed = [r for r in runs if not r.get("is_recorded_failure") and str(r.get("report_md") or "").strip()]
    pool = completed if completed else list(runs)
    ordered = sorted(pool, key=lambda r: float(r.get("wall_seconds", 0.0)))
    return ordered[len(ordered) // 2]


def _build_rubric_markdown() -> str:
    return "\n".join([
        "# Rubrik Penilaian Kualitas Laporan Analisis Keuangan (Evaluasi *Blind* — Skala 1–5)",
        "",
        "Terima kasih atas kesediaan Anda menjadi penilai independen. Anda akan membaca **10 pasangan laporan**",
        "(`Sistem A` dan `Sistem B`) yang dihasilkan untuk 10 pertanyaan keuangan emiten perbankan BEI.",
        "Identitas arsitektur di balik `Sistem A` dan `Sistem B` **diacak secara independen pada setiap pertanyaan**.",
        "",
        "## Cara Mengisi Skor",
        "1. Baca pertanyaan dan bandingkan laporan **Sistem A** dan **Sistem B** pada `paket_penilai.md`.",
        "2. Salin `lembar_skor_template.csv` menjadi `skor_penilai_<nama_atau_nomor>.csv`.",
        "3. Isi kolom `rater_id` (mis. `P1`, `P2`, `P3`) dan beri skor **bilangan bulat `1` sampai `5`** pada 4 dimensi di bawah.",
        "4. Kolom `catatan` bersifat opsional (sangat membantu jika ada temuan penting seperti angka keliru atau sitasi hilang).",
        "",
        "## Rubrik 4 Dimensi (Skala 1–5)",
        "",
        "| Skor | 1. Akurasi Faktual (`akurasi_faktual`) | 2. Kelengkapan (`kelengkapan`) | 3. Struktur & Keterbacaan (`struktur_keterbacaan`) | 4. Kedalaman Analisis (`kedalaman_analisis`) |",
        "| :---: | --- | --- | --- | --- |",
        "| **1 (Sangat Kurang)** | Banyak angka/rasio keliru, satuan kacau, atau tampak mengarang angka/URL tanpa sitasi | Melewatkan sebagian besar inti pertanyaan, rasio utama kosong, tidak ada konteks pasar | Tidak terstruktur, bagian hilang/berantakan, tabel Markdown rusak, sulit dibaca | Hanya menyalin angka mentah atau pernyataan generik tanpa makna finansial |",
        "| **2 (Kurang)** | Beberapa kesalahan angka/satuan cukup jelas atau klaim tanpa rujukan halaman/sumber | Menjawab sebagian pertanyaan saja (mis. hanya 1–3 rasio atau tanpa tren/pasar) | Hanya sebagian bagian wajib hadir; alur kurang rapi atau bahasa kaku/berulang | Interpretasi sangat dangkal; hampir tidak mengaitkan angka dengan standar OJK |",
        "| **3 (Cukup)** | Sebagian besar angka & rasio benar dan bersitasi, namun ada 1–2 ketidaktepatan minor | Menjawab pertanyaan utama dan mayoritas rasio, tetapi kurang detail pada 1 aspek | 5 bagian wajib hadir cukup jelas, tabel terbaca, bahasa Indonesia formal memadai | Menyajikan perbandingan standar OJK dasar, tetapi kurang mengulas sebab-akibat |",
        "| **4 (Baik)** | Seluruh angka & rasio akurat, satuan konsisten, sitasi halaman & URL jelas (jujur bila data tidak ada) | Menjawab seluruh sub-pertanyaan, rasio OJK relevan, tren tahunan, & konteks regulasi baik | Struktur 5 bagian sangat rapi, tabel bersih, ringkasan padat, alur logis & mudah dipindai | Analisis tajam: mengaitkan rasio ke ambang OJK, arah tren antar-tahun, & konteks pasar/regulasi |",
        "| **5 (Sangat Baik)** | Akurasi & keterlacakan sempurna: angka, satuan, sitasi `(hal. X)`, URL resmi, & transparansi data tanpa cela | Komprehensif menyeluruh: seluruh aspek pertanyaan, rasio/tren, konteks OJK/BI, & penafian lengkap | Kualitas setara laporan riset profesional: tata letak Markdown/tabel sempurna, padat, bebas redundansi | Sintesis mendalam & berimbang: menghubungkan permodalan–profitabilitas–kualitas aset–likuiditas & regulasi OJK–BI |",
        "",
    ])


def prepare_blind_eval_pack(
    runs_map: dict[str, dict[str, Any]],
    queries: Sequence[dict[str, Any]],
    *,
    blind_dir: Path = BLIND_DIR,
    seed: int = 42,
) -> dict[str, Any]:
    """Bangkitkan paket evaluasi blind A/B teracak seimbang (0 kebocoran label, 20.4-20.5)."""
    blind_dir.mkdir(parents=True, exist_ok=True)

    # Kumpulkan run valid per (query_id, arch)
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for rec in runs_map.values():
        if not _is_valid_run_record(rec):
            continue
        grouped.setdefault((str(rec["query_id"]), str(rec["architecture"])), []).append(rec)

    eligible_queries = [
        q for q in queries if (str(q["id"]), "multi_agent") in grouped and (str(q["id"]), "single_agent") in grouped
    ]
    if not eligible_queries:
        raise RuntimeError("Belum ada pasangan lengkap Multi-Agent & Single-Agent di comparison_runs.jsonl")

    # Penempatan seimbang 50/50 antara (A=multi, B=single) dan (A=single, B=multi)
    rng = random.Random(seed)
    n_q = len(eligible_queries)
    a_is_multi_flags = [True] * (n_q // 2) + [False] * (n_q - n_q // 2)
    rng.shuffle(a_is_multi_flags)

    blind_key: dict[str, Any] = {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "seed": seed,
        "selection_policy": "median_wall_seconds_per_query_arch",
        "warning": "RAHASIA PENELITI -- JANGAN DIBAGIKAN KE PENILAI BLIND!",
        "mapping": {},
    }

    pack_lines: list[str] = [
        "# Paket Penilaian *Blind* — Perbandingan Laporan Analisis Keuangan (10 Pertanyaan)",
        "",
        "Bacalah panduan dan rubrik di `rubrik_penilaian.md`, lalu isikan skor `1–5` untuk **Sistem A** dan **Sistem B**",
        "pada setiap pertanyaan ke dalam salinan `lembar_skor_template.csv`.",
        "",
        "---",
        "",
    ]

    csv_rows: list[dict[str, Any]] = []
    for idx, (q, a_is_multi) in enumerate(zip(eligible_queries, a_is_multi_flags), start=1):
        qid = str(q["id"])
        ma_pick = _pick_median_run(grouped[(qid, "multi_agent")])
        sa_pick = _pick_median_run(grouped[(qid, "single_agent")])

        if a_is_multi:
            sys_a, sys_b = ma_pick, sa_pick
            map_entry = {
                "A": {"architecture": "multi_agent", "run_key": ma_pick["run_key"]},
                "B": {"architecture": "single_agent", "run_key": sa_pick["run_key"]},
            }
        else:
            sys_a, sys_b = sa_pick, ma_pick
            map_entry = {
                "A": {"architecture": "single_agent", "run_key": sa_pick["run_key"]},
                "B": {"architecture": "multi_agent", "run_key": ma_pick["run_key"]},
            }

        blind_key["mapping"][qid] = map_entry
        yrs_str = ", ".join(str(y) for y in q["years"])
        txt_a = (
            sanitize_report_for_blind(sys_a["report_md"])
            if str(sys_a.get("report_md") or "").strip()
            else "*(Sistem gagal menghasilkan laporan untuk pertanyaan ini karena kendala eksekusi pemanggilan alat.)*"
        )
        txt_b = (
            sanitize_report_for_blind(sys_b["report_md"])
            if str(sys_b.get("report_md") or "").strip()
            else "*(Sistem gagal menghasilkan laporan untuk pertanyaan ini karena kendala eksekusi pemanggilan alat.)*"
        )
        pack_lines.extend([
            f"## Pertanyaan {idx} (`{qid}`) — {str(q['ticker']).upper()} ({yrs_str}) | Kategori: {CATEGORY_LABELS.get(q['category'], q['category'])}",
            "",
            f"> **Pertanyaan:** {q['query']}",
            "",
            f"### Laporan Sistem A (`{qid} — A`)",
            "",
            txt_a,
            "",
            f"### Laporan Sistem B (`{qid} — B`)",
            "",
            txt_b,
            "",
            "---",
            "",
        ])
        for lbl in ("A", "B"):
            csv_rows.append({
                "rater_id": "",
                "query_id": qid,
                "blind_label": lbl,
                "akurasi_faktual": "",
                "kelengkapan": "",
                "struktur_keterbacaan": "",
                "kedalaman_analisis": "",
                "catatan": "",
            })

    rubric_p = blind_dir / "rubrik_penilaian.md"
    pack_p = blind_dir / "paket_penilai.md"
    tpl_p = blind_dir / "lembar_skor_template.csv"
    key_p = blind_dir / "blind_key.json"

    rubric_p.write_text(_build_rubric_markdown(), encoding="utf-8")
    pack_text = "\n".join(pack_lines)
    pack_p.write_text(pack_text, encoding="utf-8")
    with tpl_p.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["rater_id", "query_id", "blind_label", *QUALITY_DIMS, "catatan"],
        )
        w.writeheader()
        w.writerows(csv_rows)
    key_p.write_text(json.dumps(blind_key, indent=2, ensure_ascii=False), encoding="utf-8")

    leak_matches = _BLIND_LEAK_RE.findall(pack_text)
    return {
        "n_pairs": len(eligible_queries),
        "a_multi_count": sum(1 for x in a_is_multi_flags if x),
        "b_multi_count": sum(1 for x in a_is_multi_flags if not x),
        "label_leak_count": len(leak_matches),
        "files": {
            "rubric": str(rubric_p),
            "pack": str(pack_p),
            "template_csv": str(tpl_p),
            "blind_key": str(key_p),
        },
    }


# ----------------------------------------------------------------- Kesepakatan Antar-Penilai (20.6)


def compute_weighted_kappa(
    y1: Sequence[int],
    y2: Sequence[int],
    *,
    min_rating: int = 1,
    max_rating: int = 5,
    quadratic: bool = True,
) -> float:
    """Hitung Cohen's Kappa berbobot kuadratik (standar skala ordinal 1-5) secara deterministik."""
    if len(y1) != len(y2) or not y1:
        return float("nan")
    n = len(y1)
    k = max_rating - min_rating + 1
    obs = [[0.0] * k for _ in range(k)]
    for a, b in zip(y1, y2):
        ia = max(0, min(k - 1, int(a) - min_rating))
        ib = max(0, min(k - 1, int(b) - min_rating))
        obs[ia][ib] += 1.0

    row_sums = [sum(obs[i]) for i in range(k)]
    col_sums = [sum(obs[i][j] for i in range(k)) for j in range(k)]

    num = 0.0
    den = 0.0
    for i in range(k):
        for j in range(k):
            exp = (row_sums[i] * col_sums[j]) / n
            if quadratic:
                w = ((i - j) ** 2) / ((k - 1) ** 2)
            else:
                w = 0.0 if i == j else 1.0
            num += w * obs[i][j]
            den += w * exp

    if den == 0.0:
        return 1.0 if num == 0.0 else 0.0
    return round(1.0 - (num / den), 4)


def interpret_kappa_landis_koch(kappa: float | None) -> str:
    if kappa is None or (isinstance(kappa, float) and math.isnan(kappa)):
        return "N/A"
    if kappa < 0.0:
        return "Buruk (<0,00)"
    if kappa <= 0.20:
        return "Lemah (0,00–0,20)"
    if kappa <= 0.40:
        return "Cukup (0,21–0,40)"
    if kappa <= 0.60:
        return "Moderat (0,41–0,60)"
    if kappa <= 0.80:
        return "Substansial (0,61–0,80)"
    return "Hampir Sempurna (0,81–1,00)"


def load_and_analyze_blind_scores(blind_dir: Path = BLIND_DIR) -> dict[str, Any] | None:
    """Baca `skor_penilai_*.csv` (bila >= 1 penilai) + buka `blind_key.json` + hitung Kappa (20.5-20.6)."""
    key_p = blind_dir / "blind_key.json"
    score_files = sorted(blind_dir.glob("skor_penilai_*.csv"))
    if not key_p.exists() or not score_files:
        return None

    blind_key = json.loads(key_p.read_text(encoding="utf-8"))
    mapping: dict[str, dict[str, Any]] = blind_key.get("mapping", {})

    # per_rater[rater_id][(query_id, arch)][dim] = int score
    per_rater: dict[str, dict[tuple[str, str], dict[str, int]]] = {}
    for sf in score_files:
        with sf.open("r", encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                qid = str(row.get("query_id") or "").strip()
                lbl = str(row.get("blind_label") or "").strip().upper()
                if qid not in mapping or lbl not in mapping[qid]:
                    continue
                arch = str(mapping[qid][lbl]["architecture"])
                rid = str(row.get("rater_id") or sf.stem).strip()
                dims_parsed: dict[str, int] = {}
                valid_row = True
                for d in QUALITY_DIMS:
                    raw_v = str(row.get(d) or "").strip()
                    if not raw_v:
                        valid_row = False
                        break
                    v = int(float(raw_v))
                    if not (1 <= v <= 5):
                        valid_row = False
                        break
                    dims_parsed[d] = v
                if valid_row:
                    per_rater.setdefault(rid, {})[(qid, arch)] = dims_parsed

    raters = sorted(per_rater)
    if not raters:
        return None

    # Agregasi per arsitektur & per (query_id, arch)
    by_arch: dict[str, dict[str, Any]] = {}
    by_query_arch: dict[tuple[str, str], dict[str, float]] = {}
    for arch in ARCHITECTURES:
        dim_stats: dict[str, Any] = {}
        all_dim_vals: list[float] = []
        for d in QUALITY_DIMS:
            vals = [
                per_rater[r][(qid, arch)][d]
                for r in raters
                for (qid, a) in per_rater[r]
                if a == arch
            ]
            all_dim_vals.extend(vals)
            dim_stats[d] = {
                "n": len(vals),
                "mean": round(statistics.mean(vals), 3) if vals else None,
                "std": round(statistics.stdev(vals), 3) if len(vals) >= 2 else (0.0 if vals else None),
            }
        dim_stats["overall"] = {
            "n": len(all_dim_vals),
            "mean": round(statistics.mean(all_dim_vals), 3) if all_dim_vals else None,
            "std": round(statistics.stdev(all_dim_vals), 3) if len(all_dim_vals) >= 2 else (0.0 if all_dim_vals else None),
        }
        by_arch[arch] = dim_stats

    for qid in mapping:
        for arch in ARCHITECTURES:
            row_means: dict[str, float] = {}
            for d in QUALITY_DIMS:
                vs = [per_rater[r][(qid, arch)][d] for r in raters if (qid, arch) in per_rater[r]]
                if vs:
                    row_means[d] = round(statistics.mean(vs), 3)
            if row_means:
                row_means["overall"] = round(statistics.mean(row_means.values()), 3)
                by_query_arch[(qid, arch)] = row_means

    # Kesepakatan antar-penilai (pairwise Quadratic Weighted Kappa, unweighted Kappa, exact & within-1)
    agreement: dict[str, Any] = {
        "n_raters": len(raters),
        "raters": raters,
        "by_dimension": {},
        "overall_weighted_kappa": None,
        "overall_interpretation": "Butuh >= 2 penilai",
    }
    if len(raters) >= 2:
        dim_kappas: list[float] = []
        for d in QUALITY_DIMS:
            pair_kw: list[float] = []
            pair_ku: list[float] = []
            pair_exact: list[float] = []
            pair_w1: list[float] = []
            for r1, r2 in combinations(raters, 2):
                common = sorted(set(per_rater[r1]) & set(per_rater[r2]))
                if not common:
                    continue
                s1 = [per_rater[r1][k][d] for k in common]
                s2 = [per_rater[r2][k][d] for k in common]
                pair_kw.append(compute_weighted_kappa(s1, s2, quadratic=True))
                pair_ku.append(compute_weighted_kappa(s1, s2, quadratic=False))
                pair_exact.append(100.0 * sum(1 for a, b in zip(s1, s2) if a == b) / len(common))
                pair_w1.append(100.0 * sum(1 for a, b in zip(s1, s2) if abs(a - b) <= 1) / len(common))
            kw_mean = round(statistics.mean(pair_kw), 4) if pair_kw else None
            if kw_mean is not None:
                dim_kappas.append(kw_mean)
            agreement["by_dimension"][d] = {
                "weighted_kappa_quadratic": kw_mean,
                "unweighted_kappa": round(statistics.mean(pair_ku), 4) if pair_ku else None,
                "exact_agreement_pct": round(statistics.mean(pair_exact), 1) if pair_exact else None,
                "within_1_agreement_pct": round(statistics.mean(pair_w1), 1) if pair_w1 else None,
                "interpretation": interpret_kappa_landis_koch(kw_mean),
            }
        if dim_kappas:
            ov_k = round(statistics.mean(dim_kappas), 4)
            agreement["overall_weighted_kappa"] = ov_k
            agreement["overall_interpretation"] = interpret_kappa_landis_koch(ov_k)

    n_llm = sum(1 for r in raters if r.upper().startswith("LLM_"))
    n_human = len(raters) - n_llm
    if n_llm == len(raters):
        protocol = "automated_blind_llm_judge"
    elif n_human == len(raters):
        protocol = "human_blind"
    else:
        protocol = "hybrid_human_llm"

    audit_p = blind_dir / "llm_judge_audit.json"
    llm_audit = json.loads(audit_p.read_text(encoding="utf-8")) if (n_llm > 0 and audit_p.exists()) else None

    return {
        "evaluation_protocol": protocol,
        "n_raters": len(raters),
        "n_human_raters": n_human,
        "n_llm_passes": n_llm,
        "raters": raters,
        "score_files": [p.name for p in score_files],
        "by_architecture": by_arch,
        "by_query_architecture": {f"{q}|{a}": v for (q, a), v in sorted(by_query_arch.items())},
        "agreement": agreement,
        "llm_judge_audit": llm_audit,
    }


# ----------------------------------------------------------------- Tahap 3: Agregasi, CSV, & Grafik Bab 4


def _mean_std(vals: Sequence[float]) -> tuple[float | None, float | None]:
    if not vals:
        return None, None
    m = round(statistics.mean(vals), 3)
    s = round(statistics.stdev(vals), 3) if len(vals) >= 2 else 0.0
    return m, s


def _agg_auto_group(recs: Sequence[dict[str, Any]]) -> dict[str, Any]:
    n = len(recs)
    if not n:
        return {"n_runs": 0}
    # Waktu, token, & panggilan LLM dihitung pada run yang tuntas agar run gagal 0-token tidak memalsukan efisiensi
    completed = [r for r in recs if not r.get("is_recorded_failure")]
    failed_n = n - len(completed)
    cost_pool = completed if completed else list(recs)

    walls = [float(r["wall_seconds"]) for r in cost_pool]
    pars = [float(r.get("parallel_saved_seconds", 0.0)) for r in cost_pool]
    toks = [float(r["total_tokens"]) for r in cost_pool]
    llms = [float(r["llm_calls"]) for r in cost_pool]
    tools = [float(r.get("tool_calls", 0)) for r in cost_pool]
    # Kelengkapan rasio, sitasi, URL, & 5 bagian dihitung lintas SELURUH n run (kegagalan = 0 secara jujur)
    ratios = [float(r["uniform_metrics"]["ratios_reported_distinct"]) for r in recs]
    cites = [float(r["uniform_metrics"]["page_citation_count"]) for r in recs]
    urls = [float(r["uniform_metrics"]["unique_url_count"]) for r in recs]
    chars = [float(r["uniform_metrics"]["markdown_chars"]) for r in cost_pool]

    wm, ws = _mean_std(walls)
    pm, ps = _mean_std(pars)
    tm, ts = _mean_std(toks)
    lm, ls = _mean_std(llms)
    tlm, tls = _mean_std(tools)
    rm, rs = _mean_std(ratios)
    cm, cs = _mean_std(cites)
    um, us = _mean_std(urls)
    chm, _ = _mean_std(chars)

    return {
        "n_runs": n,
        "n_completed": len(completed),
        "n_failed": failed_n,
        "wall_seconds": {"mean": wm, "std": ws, "min": round(min(walls), 2), "max": round(max(walls), 2)},
        "parallel_saved_seconds": {"mean": pm, "std": ps},
        "total_tokens": {"mean": round(tm or 0.0, 1), "std": round(ts or 0.0, 1), "sum": int(sum(toks))},
        "llm_calls": {"mean": round(lm or 0.0, 2), "std": round(ls or 0.0, 2)},
        "tool_calls": {"mean": round(tlm or 0.0, 2), "std": round(tls or 0.0, 2)},
        "ratios_reported_distinct": {"mean": round(rm or 0.0, 2), "std": round(rs or 0.0, 2)},
        "page_citation_count": {"mean": round(cm or 0.0, 2), "std": round(cs or 0.0, 2)},
        "unique_url_count": {"mean": round(um or 0.0, 2), "std": round(us or 0.0, 2)},
        "markdown_chars_mean": round(chm or 0.0, 1),
        "all_sections_rate_pct": round(100.0 * sum(1 for r in recs if r["uniform_metrics"]["all_sections_present"]) / n, 1),
        "ok_status_rate_pct": round(100.0 * sum(1 for r in recs if r.get("status") == "ok") / n, 1),
        "hit_max_steps_count": sum(1 for r in recs if r.get("hit_max_steps")),
        "tool_error_retries_total": sum(int(r.get("tool_error_retries", 0)) for r in recs),
        "unauthorized_urls_total": sum(int(r.get("unauthorized_urls_count", 0)) for r in recs),
    }


def build_comparison_summary(
    runs_map: dict[str, dict[str, Any]],
    queries: Sequence[dict[str, Any]],
    *,
    dataset_sha256: str = "",
    blind_analysis: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Bangun ringkasan agregat & baris `results/comparison.csv` (20.3, 20.6, 20.7)."""
    valid_recs = [r for r in runs_map.values() if _is_valid_run_record(r)]
    efforts = sorted({str(r.get("reasoning_effort", "medium")) for r in valid_recs})
    q_by_id = {str(q["id"]): q for q in queries}

    overall_by_arch = {
        arch: _agg_auto_group([r for r in valid_recs if r["architecture"] == arch])
        for arch in ARCHITECTURES
    }
    by_category: dict[str, dict[str, Any]] = {}
    for cat in CATEGORIES:
        cat_recs = [r for r in valid_recs if r["category"] == cat]
        if cat_recs:
            by_category[cat] = {
                arch: _agg_auto_group([r for r in cat_recs if r["architecture"] == arch])
                for arch in ARCHITECTURES
            }

    by_ticker: dict[str, dict[str, Any]] = {}
    for tk in sorted({str(r["ticker"]) for r in valid_recs}):
        tk_recs = [r for r in valid_recs if r["ticker"] == tk]
        by_ticker[tk] = {
            arch: _agg_auto_group([r for r in tk_recs if r["architecture"] == arch])
            for arch in ARCHITECTURES
        }

    # Baris `results/comparison.csv`: 1 baris per (query_id, architecture)
    blind_qa = (blind_analysis or {}).get("by_query_architecture", {})
    csv_rows: list[dict[str, Any]] = []
    for q in queries:
        qid = str(q["id"])
        for arch in ARCHITECTURES:
            sub = [r for r in valid_recs if r["query_id"] == qid and r["architecture"] == arch]
            if not sub:
                continue
            g = _agg_auto_group(sub)
            bq = blind_qa.get(f"{qid}|{arch}", {})
            csv_rows.append({
                "query_id": qid,
                "ticker": q["ticker"],
                "years": ",".join(str(y) for y in q["years"]),
                "category": q["category"],
                "architecture": arch,
                "n_runs": g["n_runs"],
                "wall_seconds_mean": g["wall_seconds"]["mean"],
                "wall_seconds_std": g["wall_seconds"]["std"],
                "parallel_saved_mean": g["parallel_saved_seconds"]["mean"],
                "total_tokens_mean": g["total_tokens"]["mean"],
                "total_tokens_std": g["total_tokens"]["std"],
                "llm_calls_mean": g["llm_calls"]["mean"],
                "tool_calls_mean": g["tool_calls"]["mean"],
                "ratios_reported_mean": g["ratios_reported_distinct"]["mean"],
                "page_citations_mean": g["page_citation_count"]["mean"],
                "unique_urls_mean": g["unique_url_count"]["mean"],
                "all_sections_rate_pct": g["all_sections_rate_pct"],
                "ok_status_rate_pct": g["ok_status_rate_pct"],
                "hit_max_steps_count": g["hit_max_steps_count"],
                "blind_akurasi_faktual": bq.get("akurasi_faktual", ""),
                "blind_kelengkapan": bq.get("kelengkapan", ""),
                "blind_struktur_keterbacaan": bq.get("struktur_keterbacaan", ""),
                "blind_kedalaman_analisis": bq.get("kedalaman_analisis", ""),
                "blind_overall_mean": bq.get("overall", ""),
            })

    # Delta ringkas Multi-Agent vs Single-Agent
    ma_ov = overall_by_arch["multi_agent"]
    sa_ov = overall_by_arch["single_agent"]
    deltas: dict[str, Any] = {}
    if ma_ov.get("n_runs") and sa_ov.get("n_runs"):
        ma_w = float(ma_ov["wall_seconds"]["mean"])
        sa_w = float(sa_ov["wall_seconds"]["mean"])
        ma_t = float(ma_ov["total_tokens"]["mean"])
        sa_t = float(sa_ov["total_tokens"]["mean"])
        deltas = {
            "wall_seconds_diff_ma_minus_sa": round(ma_w - sa_w, 2),
            "wall_seconds_pct_change": round((ma_w - sa_w) / sa_w * 100.0, 1) if sa_w else None,
            "total_tokens_diff_ma_minus_sa": round(ma_t - sa_t, 1),
            "total_tokens_pct_change": round((ma_t - sa_t) / sa_t * 100.0, 1) if sa_t else None,
            "ratios_diff_ma_minus_sa": round(
                float(ma_ov["ratios_reported_distinct"]["mean"]) - float(sa_ov["ratios_reported_distinct"]["mean"]), 2
            ),
            "page_citations_diff_ma_minus_sa": round(
                float(ma_ov["page_citation_count"]["mean"]) - float(sa_ov["page_citation_count"]["mean"]), 2
            ),
            "unique_urls_diff_ma_minus_sa": round(
                float(ma_ov["unique_url_count"]["mean"]) - float(sa_ov["unique_url_count"]["mean"]), 2
            ),
        }

    summary = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "task": "Minggu 20 Skenario 3 -- Perbandingan Multi-Agent vs Single-Agent (10 query x 3 run)",
        "dataset_sha256": dataset_sha256,
        "system_model": config.GROQ_MODEL,
        "provider": config.get_llm_provider(),
        "reasoning_efforts_observed": efforts,
        "n_queries_configured": len(q_by_id),
        "n_runs_valid_total": len(valid_recs),
        "overall": overall_by_arch,
        "deltas_ma_vs_sa": deltas,
        "by_category": by_category,
        "by_ticker": by_ticker,
        "blind_quality": blind_analysis,
    }
    return summary, csv_rows


def write_comparison_csv(rows: Sequence[dict[str, Any]], path: Path = COMPARISON_CSV_PATH) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(COMPARISON_CSV_COLUMNS))
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in COMPARISON_CSV_COLUMNS})
    return path


def render_comparison_charts(
    summary: dict[str, Any],
    *,
    auto_chart_path: Path = CHART_AUTO_PATH,
    quality_chart_path: Path = CHART_QUALITY_PATH,
) -> dict[str, str | None]:
    """Render grafik 300 DPI Bab 4.7: (1) metrik otomatis 2x2; (2) kualitas blind (jika skor masuk)."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch

    auto_chart_path.parent.mkdir(parents=True, exist_ok=True)
    c_ma, c_sa = "#1f5aa6", "#d97706"

    cats_present = [c for c in CATEGORIES if c in summary.get("by_category", {})]
    x_labels = [CATEGORY_LABELS[c] for c in cats_present] + ["Keseluruhan"]

    def _get_series(metric_key: str, scale: float = 1.0) -> tuple[list[float], list[float], list[float], list[float]]:
        ma_m, ma_s, sa_m, sa_s = [], [], [], []
        for c in cats_present:
            g_ma = summary["by_category"][c]["multi_agent"]
            g_sa = summary["by_category"][c]["single_agent"]
            ma_m.append(float((g_ma.get(metric_key) or {}).get("mean") or 0.0) / scale)
            ma_s.append(float((g_ma.get(metric_key) or {}).get("std") or 0.0) / scale)
            sa_m.append(float((g_sa.get(metric_key) or {}).get("mean") or 0.0) / scale)
            sa_s.append(float((g_sa.get(metric_key) or {}).get("std") or 0.0) / scale)
        ov_ma = summary["overall"]["multi_agent"]
        ov_sa = summary["overall"]["single_agent"]
        ma_m.append(float((ov_ma.get(metric_key) or {}).get("mean") or 0.0) / scale)
        ma_s.append(float((ov_ma.get(metric_key) or {}).get("std") or 0.0) / scale)
        sa_m.append(float((ov_sa.get(metric_key) or {}).get("mean") or 0.0) / scale)
        sa_s.append(float((ov_sa.get(metric_key) or {}).get("std") or 0.0) / scale)
        return ma_m, ma_s, sa_m, sa_s

    fig, axes = plt.subplots(2, 2, figsize=(12.6, 8.2), dpi=300)
    w = 0.36
    xs = list(range(len(x_labels)))

    def _draw_grouped(ax, ma_m, ma_s, sa_m, sa_s, title: str, ylabel: str, fmt: str = "{:.1f}") -> None:
        max_h = max([*(m + s for m, s in zip(ma_m, ma_s)), *(m + s for m, s in zip(sa_m, sa_s)), 1.0])
        for i in xs:
            for pos, val, err, col in (
                (i - w / 2 - 0.01, ma_m[i], ma_s[i], c_ma),
                (i + w / 2 + 0.01, sa_m[i], sa_s[i], c_sa),
            ):
                low = min(err, val)
                ax.bar(
                    pos,
                    val,
                    width=w * 0.92,
                    color=col,
                    edgecolor="#1e293b",
                    linewidth=0.6,
                    yerr=[[low], [err]] if err > 0 else None,
                    capsize=2.5,
                    error_kw={"elinewidth": 0.85, "ecolor": "#0f172a"},
                )
                ax.text(
                    pos,
                    val + err + max_h * 0.025,
                    fmt.format(val).replace(".", ","),
                    ha="center",
                    va="bottom",
                    fontsize=7.3,
                    fontweight="bold",
                    color="#0f172a",
                )
        ax.set_xticks(xs)
        ax.set_xticklabels(x_labels, fontsize=8.5, fontweight="bold")
        ax.set_ylim(0, max_h * 1.24)
        ax.set_ylabel(ylabel, fontsize=9)
        ax.set_title(title, fontsize=10.5, fontweight="bold", pad=8)
        ax.grid(axis="y", linestyle="--", alpha=0.35)
        ax.set_axisbelow(True)

    # Panel (0,0): Waktu eksekusi (s)
    _draw_grouped(axes[0, 0], *_get_series("wall_seconds", 1.0), "A. Waktu Eksekusi Wall-Clock (detik)", "Detik (s)", "{:.1f}")
    # Panel (0,1): Total token (ribu token, termasuk penalaran)
    _draw_grouped(axes[0, 1], *_get_series("total_tokens", 1000.0), "B. Total Token Termasuk Penalaran (×1.000)", "Ribu Token", "{:.1f}k")
    # Panel (1,0): Rasio unik berhasil dihitung (/6)
    _draw_grouped(axes[1, 0], *_get_series("ratios_reported_distinct", 1.0), "C. Rasio Keuangan Unik Dilaporkan (maks. 6)", "Jumlah Rasio", "{:.2f}")
    axes[1, 0].set_ylim(0, 7.2)
    axes[1, 0].axhline(6.0, color="#15803d", linestyle=":", linewidth=1.2)
    # Panel (1,1): Sitasi halaman PDF (hal. X)
    _draw_grouped(axes[1, 1], *_get_series("page_citation_count", 1.0), "D. Jumlah Sitasi Halaman PDF (hal. X)", "Jumlah Sitasi", "{:.1f}")

    eff_str = ", ".join(summary.get("reasoning_efforts_observed") or ["medium"])
    fig.suptitle(
        f"Perbandingan Metrik Otomatis: Multi-Agent vs Single-Agent (n = {summary['n_runs_valid_total']} run, reasoning_effort = {eff_str})",
        fontsize=12.5,
        fontweight="bold",
        y=0.98,
    )
    leg_handles = [
        Patch(facecolor=c_ma, edgecolor="#1e293b", label="Multi-Agent (LangGraph Paralel)"),
        Patch(facecolor=c_sa, edgecolor="#1e293b", label="Baseline Single-Agent (ReAct)"),
    ]
    fig.legend(handles=leg_handles, loc="upper center", bbox_to_anchor=(0.5, 0.935), ncol=2, fontsize=9.5, framealpha=0.95)
    fig.tight_layout(rect=[0.0, 0.01, 1.0, 0.90])
    fig.savefig(auto_chart_path, format="png")
    plt.close(fig)

    out_paths: dict[str, str | None] = {"auto_chart": str(auto_chart_path), "quality_chart": None}

    # Grafik 2: Kualitas blind (hanya dirender jika skor penilai sudah tersedia)
    bq = summary.get("blind_quality")
    if bq and bq.get("by_architecture"):
        quality_chart_path.parent.mkdir(parents=True, exist_ok=True)
        q_keys = [*QUALITY_DIMS, "overall"]
        q_lbls = [QUALITY_DIM_LABELS[d] for d in QUALITY_DIMS] + ["Rata-rata"]
        ma_q = bq["by_architecture"]["multi_agent"]
        sa_q = bq["by_architecture"]["single_agent"]

        fig2, ax2 = plt.subplots(figsize=(9.6, 5.2), dpi=300)
        xq = list(range(len(q_keys)))
        wq = 0.36
        for i, k in enumerate(q_keys):
            for pos, src, col in ((i - wq / 2 - 0.01, ma_q[k], c_ma), (i + wq / 2 + 0.01, sa_q[k], c_sa)):
                v = float(src.get("mean") or 0.0)
                s = float(src.get("std") or 0.0)
                low = min(s, v)
                high = min(s, max(0.0, 5.0 - v))
                ax2.bar(
                    pos,
                    v,
                    width=wq * 0.92,
                    color=col,
                    edgecolor="#1e293b",
                    linewidth=0.7,
                    yerr=[[low], [high]] if s > 0 else None,
                    capsize=3.0,
                    error_kw={"elinewidth": 0.9, "ecolor": "#0f172a"},
                )
                ax2.text(
                    pos,
                    min(v + high + 0.12, 5.15),
                    f"{v:.2f}".replace(".", ","),
                    ha="center",
                    va="bottom",
                    fontsize=8.2,
                    fontweight="bold",
                    color="#0f172a",
                )
        ax2.set_xticks(xq)
        ax2.set_xticklabels(q_lbls, fontsize=9, fontweight="bold")
        ax2.set_ylim(0, 5.65)
        ax2.set_ylabel("Skor Kualitas Rubrik (Skala 1 – 5)", fontsize=9.5)
        ax2.grid(axis="y", linestyle="--", alpha=0.35)
        ax2.set_axisbelow(True)

        ag = bq.get("agreement") or {}
        kw = ag.get("overall_weighted_kappa")
        kw_s = f"{kw:.3f}".replace(".", ",") if kw is not None else "N/A"
        proto = bq.get("evaluation_protocol", "human_blind")
        if proto == "automated_blind_llm_judge":
            audit = bq.get("llm_judge_audit") or {}
            n_models = len(audit.get("judge_models") or [])
            title_q = (
                f"Evaluasi Kualitas Blind 4 Dimensi — Blind LLM-as-a-Judge\n"
                f"({n_models} Model Google Gemini × 2 Tukar Posisi A↔B, n = {bq['n_raters']} pass)"
                if n_models >= 2
                else f"Evaluasi Kualitas Blind 4 Dimensi — Blind LLM-as-a-Judge (n = {bq['n_raters']} pass)"
            )
            foot_q = (
                f"Juri lintas keluarga (Google Gemini menilai OpenAI gpt-oss-120b) berbasis Ground Truth | "
                f"Weighted Cohen's Kappa κ_w = {kw_s} ({ag.get('overall_interpretation', '')})."
            )
        elif proto == "hybrid_human_llm":
            title_q = (
                f"Evaluasi Kualitas Blind 4 Dimensi — Hybrid\n"
                f"({bq.get('n_human_raters', 0)} Penilai Manusia + {bq.get('n_llm_passes', 0)} Pass LLM-Judge)"
            )
            foot_q = f"Kesepakatan antar-penilai rata-rata: Weighted Cohen's Kappa κ_w = {kw_s} ({ag.get('overall_interpretation', '')})."
        else:
            title_q = f"Evaluasi Kualitas Blind 4 Dimensi — Multi-Agent vs Single-Agent (n = {bq['n_raters']} penilai)"
            foot_q = f"Kesepakatan antar-penilai rata-rata: Weighted Cohen's Kappa κ_w = {kw_s} ({ag.get('overall_interpretation', '')})."
        fig2.suptitle(
            title_q,
            fontsize=11.0,
            fontweight="bold",
            y=0.975,
        )
        leg_y = 0.875 if "\n" in title_q else 0.912
        rect_top = 0.83 if "\n" in title_q else 0.86
        fig2.legend(handles=leg_handles, loc="upper center", bbox_to_anchor=(0.5, leg_y), ncol=2, fontsize=9, framealpha=0.95)
        fig2.text(
            0.5,
            0.012,
            foot_q,
            ha="center",
            fontsize=8.2,
            color="#475569",
            style="italic",
        )
        fig2.tight_layout(rect=[0.0, 0.04, 1.0, rect_top])
        fig2.savefig(quality_chart_path, format="png")
        plt.close(fig2)
        out_paths["quality_chart"] = str(quality_chart_path)

    return out_paths


def generate_comparison_report(
    *,
    queries_path: Path = QUERIES_PATH,
    runs_path: Path = RUNS_PATH,
    blind_dir: Path = BLIND_DIR,
    summary_path: Path = SUMMARY_JSON_PATH,
    csv_path: Path = COMPARISON_CSV_PATH,
    auto_chart_path: Path = CHART_AUTO_PATH,
    quality_chart_path: Path = CHART_QUALITY_PATH,
) -> dict[str, Any]:
    """Bangun `comparison_summary.json`, `comparison.csv`, dan grafik Bab 4.7 (0 token)."""
    queries, sha = load_comparison_queries(queries_path)
    runs_map = load_runs_map(runs_path)
    if not runs_map:
        raise FileNotFoundError(f"Belum ada data run di {runs_path} -- jalankan --run terlebih dulu")
    blind = load_and_analyze_blind_scores(blind_dir)
    summary, rows = build_comparison_summary(runs_map, queries, dataset_sha256=sha, blind_analysis=blind)
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    write_comparison_csv(rows, csv_path)
    charts = render_comparison_charts(
        summary,
        auto_chart_path=auto_chart_path,
        quality_chart_path=quality_chart_path,
    )
    summary["artifacts"] = {
        "summary_json": str(summary_path),
        "comparison_csv": str(csv_path),
        **charts,
    }
    return summary


# ----------------------------------------------------------------- CLI


def _print_summary_console(summary: dict[str, Any]) -> None:
    ov = summary["overall"]
    ma, sa = ov["multi_agent"], ov["single_agent"]
    print(
        f"  Total run valid : {summary['n_runs_valid_total']} "
        f"(Multi-Agent={ma.get('n_runs', 0)}, Single-Agent={sa.get('n_runs', 0)}) | "
        f"reasoning_effort={summary['reasoning_efforts_observed']}"
    )
    if ma.get("n_runs") and sa.get("n_runs"):
        print(f"  {'Metrik':<26} {'Multi-Agent':>20} {'Single-Agent':>20}")
        print(f"  {'Waktu wall-clock (s)':<26} {ma['wall_seconds']['mean']:>10.2f} ± {ma['wall_seconds']['std']:<7.2f} {sa['wall_seconds']['mean']:>10.2f} ± {sa['wall_seconds']['std']:<7.2f}")
        print(f"  {'Hemat paralel (s)':<26} {ma['parallel_saved_seconds']['mean']:>10.2f} ± {ma['parallel_saved_seconds']['std']:<7.2f} {'0.00 ± 0.00':>20}")
        print(f"  {'Total token (incl. reas)':<26} {ma['total_tokens']['mean']:>10.0f} ± {ma['total_tokens']['std']:<7.0f} {sa['total_tokens']['mean']:>10.0f} ± {sa['total_tokens']['std']:<7.0f}")
        print(f"  {'Panggilan LLM':<26} {ma['llm_calls']['mean']:>10.2f} ± {ma['llm_calls']['std']:<7.2f} {sa['llm_calls']['mean']:>10.2f} ± {sa['llm_calls']['std']:<7.2f}")
        print(f"  {'Rasio unik (/6)':<26} {ma['ratios_reported_distinct']['mean']:>10.2f} ± {ma['ratios_reported_distinct']['std']:<7.2f} {sa['ratios_reported_distinct']['mean']:>10.2f} ± {sa['ratios_reported_distinct']['std']:<7.2f}")
        print(f"  {'Sitasi halaman (hal. X)':<26} {ma['page_citation_count']['mean']:>10.2f} ± {ma['page_citation_count']['std']:<7.2f} {sa['page_citation_count']['mean']:>10.2f} ± {sa['page_citation_count']['std']:<7.2f}")
        print(f"  {'URL unik':<26} {ma['unique_url_count']['mean']:>10.2f} ± {ma['unique_url_count']['std']:<7.2f} {sa['unique_url_count']['mean']:>10.2f} ± {sa['unique_url_count']['std']:<7.2f}")
        print(f"  {'5 Bagian lengkap (%)':<26} {ma['all_sections_rate_pct']:>19.1f}% {sa['all_sections_rate_pct']:>19.1f}%")
    bq = summary.get("blind_quality")
    if bq:
        ag = bq["agreement"]
        print(f"  Blind Quality ({bq['n_raters']} penilai) | Weighted Kappa κ_w={ag['overall_weighted_kappa']} ({ag['overall_interpretation']})")
    else:
        print("  Blind Quality : belum ada file results/blind_eval/skor_penilai_*.csv (menunggu Langkah 4)")


def main(argv: list[str] | None = None) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser(description="Skenario 3 — Perbandingan Multi-Agent vs Single-Agent (Minggu 20).")
    ap.add_argument("--run", action="store_true", help="Tahap 1: jalankan N run per query & arsitektur -> comparison_runs.jsonl.")
    ap.add_argument("--prepare-blind", action="store_true", help="Tahap 2: bangkitkan paket blind A/B teracak (0 token).")
    ap.add_argument("--report", action="store_true", help="Tahap 3: bangun comparison.csv, summary JSON, & grafik Bab 4 (0 token).")
    ap.add_argument("--runs", type=int, default=3, help="Jumlah run per query per arsitektur (bawaan: 3).")
    ap.add_argument("--ids", nargs="*", help="Filter query ID tertentu (mis. cmp01 cmp02).")
    ap.add_argument("--effort", choices=("low", "medium", "high"), default="medium", help="reasoning_effort seragam kedua sistem.")
    ap.add_argument("--run-delay", type=float, default=2.0, help="Jeda detik antar run (bawaan: 2.0).")
    ap.add_argument("--seed", type=int, default=42, help="Seed pengacakan paket blind A/B (bawaan: 42).")
    ap.add_argument("--force", action="store_true", help="Abaikan cache dan jalankan ulang.")
    args = ap.parse_args(argv)

    if not (args.run or args.prepare_blind or args.report):
        ap.error("Pilih minimal satu aksi: --run, --prepare-blind, dan/atau --report")

    queries, sha = load_comparison_queries()
    if args.ids:
        wanted = set(args.ids)
        selected = [q for q in queries if q["id"] in wanted]
        if not selected:
            ap.error(f"Tidak ada query ID cocok dari: {args.ids}")
    else:
        selected = queries

    print(f"Dataset Skenario 3: {len(queries)} query (dipilih: {len(selected)}, SHA-256 {sha[:12]}...)")

    if args.run:
        print(f"\n== Tahap 1: Eksekusi Perbandingan ({len(selected)} query x 2 sistem x {args.runs} run, effort={args.effort}) ==")
        execute_comparison_runs(
            selected,
            n_runs=args.runs,
            effort=args.effort,
            run_delay=args.run_delay,
            force=args.force,
        )

    if args.prepare_blind:
        print("\n== Tahap 2: Membuat Paket Evaluasi Blind (0 token) ==")
        runs_map = load_runs_map()
        info = prepare_blind_eval_pack(runs_map, queries, seed=args.seed)
        print(
            f"  Selesai: {info['n_pairs']} pasangan (A=multi:{info['a_multi_count']}, B=multi:{info['b_multi_count']}) | "
            f"kebocoran_label={info['label_leak_count']} -> {BLIND_DIR}"
        )

    if args.report:
        print("\n== Tahap 3: Ringkasan Perbandingan, CSV, & Grafik Bab 4.7 ==")
        summary = generate_comparison_report()
        _print_summary_console(summary)
        print(f"  Tersimpan -> {COMPARISON_CSV_PATH.name}, {SUMMARY_JSON_PATH.name}, {CHART_AUTO_PATH.name}")


if __name__ == "__main__":
    main()
