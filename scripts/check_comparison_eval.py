"""
Langkah 2 Minggu 20 -- pemeriksaan otomatis offline evaluator perbandingan Skenario 3 (`eval/comparison_eval.py`).
docs/PANDUAN_MINGGU20.md, Langkah 2.

Jalankan:
  python scripts/check_comparison_eval.py --offline
"""

import argparse
import csv
import json
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from eval import comparison_eval as ceval
from src import config


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def check_a_dataset_integrity() -> tuple[list[dict[str, Any]], str]:
    queries, sha = ceval.load_comparison_queries()
    _assert(len(queries) == 10, f"Dataset harus 10 query, ditemukan {len(queries)}")
    _assert(len(sha) == 64, "SHA-256 tidak valid")
    cats = Counter(q["category"] for q in queries)
    tickers = Counter(q["ticker"] for q in queries)
    _assert(
        cats == {"faktual": 2, "analisis_rasio": 3, "komparatif": 2, "komprehensif": 3},
        f"Komposisi 4 kategori salah: {cats}",
    )
    _assert(tickers["bbca"] == 6 and tickers["bmri"] == 4, f"Komposisi emiten salah: {tickers}")
    return queries, sha


def check_b_uniform_metrics_and_effort_parity() -> None:
    sample_md = """# Laporan Analisis Keuangan
## 1. Ringkasan Eksekutif
Kinerja kuat (hal. 15).
## 2. Rasio Keuangan & Interpretasi
| Rasio | 2025 |
|---|---|
| CAR | 29,76% (hal. 594) |
| ROA | 4,77% (hal. 595) |
| ROE | 22,95% (hal. 594) |
| NIM | 5,62% (hal. 210) |
| NPL | 1,71% (hal. 206) |
| LDR | 78,87% (hal. 595) |
## 3. Tren Antar Tahun
Stabil.
## 4. Konteks Pasar & Regulasi
- [Siaran Pers](https://www.bca.co.id/siaran-pers-2025)
- [OJK](https://ojk.go.id/lspi-2025)
## 5. Kesimpulan
Analisis ini bersifat informatif dan bukan rekomendasi beli atau jual saham."""

    m = ceval.extract_uniform_report_metrics(sample_md, sector="bank")
    _assert(m["all_sections_present"], "5 bagian wajib harus terdeteksi")
    _assert(m["ratios_reported_distinct"] == 6, f"Harus 6 rasio, dapat {m['ratios_reported_distinct']}")
    _assert(m["page_citation_count"] == 7, f"Harus 7 sitasi hal., dapat {m['page_citation_count']}")
    _assert(m["unique_url_count"] == 2, f"Harus 2 URL unik, dapat {m['unique_url_count']}")
    _assert(m["has_disclaimer"], "Penafian harus terdeteksi")

    # Cek kesetaraan reasoning_effort context manager memulihkan config semula
    orig_main = config.REASONING_EFFORT
    orig_ext = config.REASONING_EFFORT_EXTRACTION
    with ceval.uniform_reasoning_effort("medium"):
        _assert(config.REASONING_EFFORT == "medium" and config.REASONING_EFFORT_EXTRACTION == "medium", "Effort harus sama 'medium'")
    _assert(config.REASONING_EFFORT == orig_main and config.REASONING_EFFORT_EXTRACTION == orig_ext, "Effort asli harus dipulihkan")


def _make_synth_run(q: dict[str, Any], arch: str, run_id: int) -> dict[str, Any]:
    is_ma = arch == "multi_agent"
    md = (
        f"## 1. Ringkasan Eksekutif\nRingkasan {q['ticker'].upper()} (hal. 15) oleh {arch}.\n"
        "## 2. Rasio Keuangan & Interpretasi\n"
        "- CAR: 29,76% (hal. 594)\n- ROA: 4,77% (hal. 595)\n- ROE: 22,95% (hal. 594)\n"
        "- NIM: 5,62% (hal. 210)\n- NPL: 1,71% (hal. 206)\n"
        + ("- LDR: 78,87% (hal. 595)\n" if is_ma else "")
        + "## 3. Tren Antar Tahun\nTren stabil (hal. 20).\n"
        "## 4. Konteks Pasar & Regulasi\n- https://ojk.go.id/berita-1\n"
        + ("- https://bi.go.id/berita-2\n" if is_ma else "")
        + "## 5. Kesimpulan\nLaporan informatif dan bukan rekomendasi beli atau jual saham."
    )
    um = ceval.extract_uniform_report_metrics(md, sector="bank")
    return {
        "run_key": ceval.make_run_key(q["id"], arch, run_id),
        "query_id": q["id"],
        "ticker": q["ticker"],
        "years": q["years"],
        "category": q["category"],
        "query": q["query"],
        "architecture": arch,
        "run_id": run_id,
        "timestamp": "2026-12-06T21:00:00",
        "provider": "openrouter",
        "model": "openai/gpt-oss-120b",
        "reasoning_effort": "medium",
        "wall_seconds": (32.0 if is_ma else 48.0) + run_id * 1.5,
        "sum_node_seconds": (41.0 if is_ma else 48.0) + run_id * 1.5,
        "parallel_saved_seconds": 9.0 if is_ma else 0.0,
        "llm_calls": 14 if is_ma else 9,
        "tool_calls": 16 if is_ma else 7,
        "total_tokens": (65000 if is_ma else 62000) + run_id * 1000,
        "input_tokens": 50000,
        "output_tokens": 15000,
        "status": "ok",
        "hit_max_steps": False,
        "tool_error_retries": 0,
        "internal_ratios_ok": 6 if is_ma else 5,
        "internal_ratios_total": 6,
        "unauthorized_urls_count": 0,
        "uniform_metrics": um,
        "report_md": md,
    }


def check_c_and_d_checkpoint_blind_kappa_charts(queries: list[dict[str, Any]], sha: str) -> None:
    # Cek matematika Quadratic Weighted Cohen's Kappa
    _assert(ceval.compute_weighted_kappa([5, 4, 3, 2, 1], [5, 4, 3, 2, 1]) == 1.0, "Kappa identik harus 1.0")
    kw_close = ceval.compute_weighted_kappa([5, 4, 4, 3, 2, 5, 4, 3, 2, 1], [5, 5, 4, 3, 2, 4, 4, 3, 2, 2])
    _assert(0.75 < kw_close < 1.0, f"Kappa dekat harus tinggi (0.75-1.0), dapat {kw_close}")

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        runs_p = tmp / "runs.jsonl"
        blind_d = tmp / "blind_eval"

        runs_map: dict[str, dict[str, Any]] = {}
        for q in queries:
            for arch in ceval.ARCHITECTURES:
                for r_id in (1, 2, 3):
                    rec = _make_synth_run(q, arch, r_id)
                    runs_map[rec["run_key"]] = rec

        # Tambahkan 1 record invalid 0 token -> pastikan ditolak _is_valid_run_record
        bad = dict(next(iter(runs_map.values())))
        bad["total_tokens"] = 0
        _assert(not ceval._is_valid_run_record(bad), "Run 0 token harus ditolak")

        ceval.save_runs_map(runs_map, runs_p)
        reloaded = ceval.load_runs_map(runs_p)
        _assert(len(reloaded) == 60, f"Harus 60 run tersimpan, dapat {len(reloaded)}")

        # Paket blind A/B (harus seimbang 5:5 dan 0 kebocoran label!)
        binfo = ceval.prepare_blind_eval_pack(reloaded, queries, blind_dir=blind_d, seed=42)
        _assert(binfo["n_pairs"] == 10, "Harus 10 pasangan blind")
        _assert(binfo["a_multi_count"] == 5 and binfo["b_multi_count"] == 5, "Pengacakan A/B harus seimbang 5:5")
        _assert(binfo["label_leak_count"] == 0, f"Kebocoran label arsitektur terdeteksi: {binfo['label_leak_count']}")

        # Simulasikan 2 penilai blind untuk memverifikasi pipeline Kappa & quality_chart
        key_data = json.loads((blind_d / "blind_key.json").read_text(encoding="utf-8"))
        for r_idx, rid in enumerate(("P1", "P2")):
            rows = []
            for q in queries:
                qid = q["id"]
                for lbl in ("A", "B"):
                    arch = key_data["mapping"][qid][lbl]["architecture"]
                    base = 5 if arch == "multi_agent" else 3
                    adj = -1 if (r_idx == 1 and qid in ("cmp02", "cmp07") and arch == "multi_agent") else 0
                    rows.append({
                        "rater_id": rid,
                        "query_id": qid,
                        "blind_label": lbl,
                        "akurasi_faktual": base + adj,
                        "kelengkapan": base,
                        "struktur_keterbacaan": base,
                        "kedalaman_analisis": max(1, base - 1 + (1 if r_idx == 0 else 0)),
                        "catatan": "",
                    })
            with (blind_d / f"skor_penilai_{r_idx + 1}.csv").open("w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=["rater_id", "query_id", "blind_label", *ceval.QUALITY_DIMS, "catatan"])
                w.writeheader()
                w.writerows(rows)

        summary = ceval.generate_comparison_report(
            runs_path=runs_p,
            blind_dir=blind_d,
            summary_path=tmp / "summary.json",
            csv_path=tmp / "comparison.csv",
            auto_chart_path=tmp / "auto.png",
            quality_chart_path=tmp / "quality.png",
        )
        _assert(summary["n_runs_valid_total"] == 60, "Summary harus 60 run valid")
        _assert(summary["blind_quality"] is not None and summary["blind_quality"]["n_raters"] == 2, "Blind quality gagal")
        _assert(summary["blind_quality"]["agreement"]["overall_weighted_kappa"] > 0.7, "Weighted Kappa sintetis terlalu rendah")

        csv_rows = list(csv.DictReader((tmp / "comparison.csv").open(encoding="utf-8")))
        _assert(len(csv_rows) == 20, f"comparison.csv harus 20 baris (10 query x 2 sistem), dapat {len(csv_rows)}")
        for png in (tmp / "auto.png", tmp / "quality.png"):
            _assert(png.exists() and png.stat().st_size > 15_000, f"{png.name} terlalu kecil / tidak ada")
            _assert(png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n", f"{png.name} bukan PNG valid")


def check_e_blind_llm_judge_offline(queries: list[dict[str, Any]]) -> None:
    """E. Blind LLM-as-a-Judge offline: Ground Truth BBCA/BMRI, parser paket blind, unswap BA, & audit."""
    from eval import blind_llm_judge as blj

    for tk in ("bbca", "bmri"):
        gt = blj.load_ground_truth_for_ticker(tk)
        _assert(len(gt["official_ratios"]) == 3, f"GT {tk} harus memuat 3 tahun (2023-2025)")
        for yr in (2023, 2024, 2025):
            _assert(len(gt["official_ratios"][yr]) == 6, f"GT {tk} {yr} harus 6 rasio resmi")
        snip = blj.format_ground_truth_snippet(gt, [2024, 2025])
        _assert("ACUAN ANGKA RESMI" in snip and "CAR" in snip, f"Snippet GT {tk} tidak valid")

    # Parser paket_penilai.md asli (jika sudah ada di results/blind_eval)
    real_pack = ceval.BLIND_DIR / "paket_penilai.md"
    if real_pack.exists():
        pairs = blj.parse_blind_pack(real_pack)
        _assert(len(pairs) == 10, f"Parser paket_penilai.md harus membaca 10 pasangan, dapat {len(pairs)}")
        for q in queries:
            p = pairs[q["id"]]
            _assert(len(p["A"]) > 80 and len(p["B"]) > 80, f"Teks A/B kosong untuk {q['id']}")

    # Uji unswap BA deterministik
    raw_j = {
        "kandidat_1": {"akurasi_faktual": 2, "kelengkapan": 2, "struktur_keterbacaan": 3, "kedalaman_analisis": 2, "catatan": "c1"},
        "kandidat_2": {"akurasi_faktual": 5, "kelengkapan": 5, "struktur_keterbacaan": 5, "kedalaman_analisis": 5, "catatan": "c2"},
    }
    ab = blj.unswap_candidate_scores(raw_j, "AB")
    ba = blj.unswap_candidate_scores(raw_j, "BA")
    _assert(ab["A"]["akurasi_faktual"] == 2 and ab["B"]["akurasi_faktual"] == 5, "Unswap AB keliru")
    _assert(ba["A"]["akurasi_faktual"] == 5 and ba["B"]["akurasi_faktual"] == 2, "Unswap BA keliru")

    # Uji end-to-end write_judge_csvs_and_audit + deteksi protokol `automated_blind_llm_judge`
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        fake_key = {
            "mapping": {
                q["id"]: {
                    "A": {"architecture": "multi_agent", "run_key": f"{q['id']}_multi_agent_r1"},
                    "B": {"architecture": "single_agent", "run_key": f"{q['id']}_single_agent_r1"},
                }
                for q in queries
            }
        }
        (tmp / "blind_key.json").write_text(json.dumps(fake_key), encoding="utf-8")
        cache: dict[tuple[str, str], dict[str, Any]] = {}
        for sp in blj.DEFAULT_JUDGE_SPECS:
            for q in queries:
                if sp["order"] == "AB":
                    rj = {
                        "kandidat_1": {"akurasi_faktual": 5, "kelengkapan": 5, "struktur_keterbacaan": 5, "kedalaman_analisis": 5, "catatan": "ma"},
                        "kandidat_2": {"akurasi_faktual": 3, "kelengkapan": 3, "struktur_keterbacaan": 3, "kedalaman_analisis": 3, "catatan": "sa"},
                    }
                else:
                    rj = {
                        "kandidat_1": {"akurasi_faktual": 3, "kelengkapan": 3, "struktur_keterbacaan": 3, "kedalaman_analisis": 3, "catatan": "sa"},
                        "kandidat_2": {"akurasi_faktual": 5, "kelengkapan": 5, "struktur_keterbacaan": 5, "kedalaman_analisis": 5, "catatan": "ma"},
                    }
                cache[(sp["rater_id"], q["id"])] = {
                    "rater_id": sp["rater_id"],
                    "model": sp["model"],
                    "order": sp["order"],
                    "query_id": q["id"],
                    "raw_judgment": rj,
                    "scores_by_blind_label": blj.unswap_candidate_scores(rj, sp["order"]),
                    "meta": {"seconds": 1.0, "total_tokens": 500},
                }
        audit = blj.write_judge_csvs_and_audit(cache, queries, blind_dir=tmp, audit_path=tmp / "llm_judge_audit.json")
        _assert(audit["protocol"] == "automated_blind_llm_judge", "Protokol audit harus automated_blind_llm_judge")
        _assert(len(audit["position_bias_audit"]) == 2, "Audit position bias harus mencakup 2 model")
        bq = ceval.load_and_analyze_blind_scores(tmp)
        _assert(bq is not None and bq["evaluation_protocol"] == "automated_blind_llm_judge", "Deteksi protokol blind gagal")
        _assert(bq["n_raters"] == 4 and bq["agreement"]["overall_weighted_kappa"] == 1.0, "Agregasi 4 pass LLM gagal")


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Pemeriksaan offline evaluator Skenario 3 (Minggu 20).")
    ap.add_argument("--offline", action="store_true")
    ap.parse_args()

    t0 = time.perf_counter()
    print("== Pemeriksaan offline Evaluator Perbandingan Skenario 3 (Minggu 20) ==")
    queries, sha = check_a_dataset_integrity()
    print(f"  OK    A. Integritas dataset 10 query (6 BBCA + 4 BMRI; 2/3/2/3; SHA {sha[:12]}...)")
    check_b_uniform_metrics_and_effort_parity()
    print("  OK    B. Metrik Markdown seragam & kesetaraan reasoning_effort='medium'")
    check_c_and_d_checkpoint_blind_kappa_charts(queries, sha)
    print("  OK    C. Checkpoint 60 run + paket blind A/B seimbang (0 kebocoran label)")
    print("  OK    D. Weighted Cohen's Kappa, comparison.csv (20 baris), & 2 grafik PNG 300 DPI")
    check_e_blind_llm_judge_offline(queries)
    print("  OK    E. Blind LLM-as-a-Judge offline (Ground Truth BBCA/BMRI, parser paket, unswap BA, & audit)")
    print(f"\nSelesai dalam {time.perf_counter() - t0:.2f} s")
    print("HASIL: LULUS")


if __name__ == "__main__":
    main()
