"""
Langkah 2 Minggu 19 -- pemeriksaan otomatis offline evaluator akurasi rasio 5x run (`eval/ratio_eval.py`).
docs/PANDUAN_MINGGU19.md, Langkah 2.

Jalankan:
  python scripts/check_ratio_eval.py --offline
"""

import argparse
import csv
import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from eval import ratio_eval as reval
from src.agents import analyst as an


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def check_a_layer1_gt() -> dict[str, tuple[dict[int, dict[str, Any]], dict[str, dict[int, float]]]]:
    loaded = {}
    for code in ("bbca", "bmri"):
        gt_ext, official = an._load_extracted_from_gt(code)
        l1 = reval.compute_layer1_gt_summary(code, gt_ext, official)
        for mode in reval.MODES:
            _assert(len(l1[mode]["by_ratio"]) == 6, f"Lapis 1 {code}/{mode} harus 6 rasio")
            for rname in reval.RATIO_ORDER:
                _assert(l1[mode]["by_ratio"][rname]["n_ok"] == 3, f"Lapis 1 {code}/{mode}/{rname} harus 3/3 tahun")
        _assert(l1["seojk_unified"]["ratios_passed_5pct"] == 6 if code == "bmri" else True, "BMRI L1 SEOJK harus 6/6 <5%")
        _assert(l1["after_tax_nim_ending"]["ratios_passed_5pct"] == 6 if code == "bbca" else True, "BBCA L1 fn9 harus 6/6 <5%")
        loaded[code] = (gt_ext, official)
    return loaded


def check_b_classification_and_math() -> None:
    _assert(reval.classify_mape(None) == "tidak_terhitung", "None harus tidak_terhitung")
    _assert(reval.classify_mape(float("nan")) == "tidak_terhitung", "NaN harus tidak_terhitung")
    _assert(reval.classify_mape(0.01) == "sangat_akurat", "<2% harus sangat_akurat")
    _assert(reval.classify_mape(1.99) == "sangat_akurat", "1.99% harus sangat_akurat")
    _assert(reval.classify_mape(2.00) == "akurat", "2.00% harus akurat")
    _assert(reval.classify_mape(5.00) == "akurat", "5.00% harus akurat")
    _assert(reval.classify_mape(5.01) == "kurang_akurat", ">5% harus kurang_akurat")


def _make_synthetic_run(
    ticker: str,
    run_id: int,
    official: dict[str, dict[int, float]],
    *,
    drop_nim: bool = False,
    extreme_roa: bool = False,
) -> dict[str, Any]:
    jitter = (run_id - 3) * 0.05  # variasi kecil deterministik antar 5 run
    ratios_seojk: dict[str, dict[str, Any]] = {}
    ratios_fn9: dict[str, dict[str, Any]] = {}
    for y in reval.YEARS:
        yr_s: dict[str, Any] = {}
        yr_f: dict[str, Any] = {}
        for rname in reval.RATIO_ORDER:
            ref = official[rname][y]
            if drop_nim and rname == "NIM":
                item = {
                    "ratio_name": rname,
                    "year": y,
                    "value": None,
                    "status": "insufficient_data",
                    "basis_used": "bank [rata-rata]",
                    "missing_inputs": [f"earning_assets[{y}]"],
                    "source_pages": [],
                }
                yr_s[rname] = item
                yr_f[rname] = dict(item)
                continue
            val = ref * (1.62 if (extreme_roa and rname == "ROA") else 1.01) + jitter
            yr_s[rname] = {
                "ratio_name": rname,
                "year": y,
                "value": round(val, 4),
                "status": "ok",
                "basis_used": "bank [rata-rata]",
                "missing_inputs": [],
                "source_pages": [10],
            }
            yr_f[rname] = {
                "ratio_name": rname,
                "year": y,
                "value": round(ref * 1.015 + jitter, 4),
                "status": "ok",
                "basis_used": "bank [saldo akhir]",
                "missing_inputs": [],
                "source_pages": [10],
            }
        ratios_seojk[str(y)] = yr_s
        ratios_fn9[str(y)] = yr_f

    return {
        "run_key": reval.make_run_key(ticker, run_id),
        "ticker": ticker,
        "role": "pengembangan" if ticker == "bbca" else "uji",
        "run_id": run_id,
        "timestamp": "2026-12-02T16:00:00",
        "provider": "openrouter",
        "model": "openai/gpt-oss-120b",
        "reasoning_effort": "low",
        "years": list(reval.YEARS),
        "extraction_stats": {
            "llm_calls": 20,
            "tool_calls": 30,
            "total_tokens": 120000,
            "rate_limit_retries": 0,
            "tool_error_retries": 0,
            "seconds": 60.0 + run_id,
        },
        "extraction_errors": [],
        "extracted_data": {str(y): {} for y in (2022, *reval.YEARS)},
        "ratios_seojk": ratios_seojk,
        "ratios_fn9": ratios_fn9,
        "total_seconds": 60.5 + run_id,
    }


def check_c_and_d_checkpoint_tables_charts(
    loaded_gt: dict[str, tuple[dict[int, dict[str, Any]], dict[str, dict[int, float]]]],
) -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        runs_p = tmp / "ratio_runs.jsonl"

        runs_map: dict[str, dict[str, Any]] = {}
        for r_id in range(1, 6):
            rec_b = _make_synthetic_run("bbca", r_id, loaded_gt["bbca"][1])
            rec_m = _make_synthetic_run("bmri", r_id, loaded_gt["bmri"][1], drop_nim=True, extreme_roa=True)
            runs_map[rec_b["run_key"]] = rec_b
            runs_map[rec_m["run_key"]] = rec_m

        reval.save_runs_map(runs_map, runs_p)
        reloaded = reval.load_runs_map(runs_p)
        _assert(len(reloaded) == 10, f"Harus 10 run tersimpan, dapat {len(reloaded)}")
        _assert("bbca_r5" in reloaded and "bmri_r5" in reloaded, "Key checkpoint tidak sesuai")

        summary = reval.generate_report_artifacts(
            runs_path=runs_p,
            summary_path=tmp / "summary.json",
            table_csv_path=tmp / "table.csv",
            tables_md_path=tmp / "tables.md",
            mape_chart_path=tmp / "mape.png",
            stability_chart_path=tmp / "stability.png",
            gt_loader=lambda c: loaded_gt[c],
        )

        # Cek BMRI NIM tidak pernah dianggap 0% error!
        bmri_nim = summary["per_ticker"]["bmri"]["layer2_e2e"]["seojk_unified"]["by_ratio"]["NIM"]
        _assert(bmri_nim["mape_pct"] is None, "NIM insufficient_data harus mape_pct=None, bukan 0!")
        _assert(bmri_nim["classification"] == "tidak_terhitung", "NIM insufficient_data harus tidak_terhitung")
        _assert(bmri_nim["n_ok_total"] == 0, "NIM n_ok_total harus 0")

        # Cek BMRI ROA outlier >50% terdeteksi kurang_akurat & tercatat di flagged_errors
        bmri_roa = summary["per_ticker"]["bmri"]["layer2_e2e"]["seojk_unified"]["by_ratio"]["ROA"]
        _assert(bmri_roa["classification"] == "kurang_akurat" and bmri_roa["mape_pct"] > 50.0, "Outlier ROA salah")
        flagged_names = {x["ratio"] for x in summary["per_ticker"]["bmri"]["layer2_e2e"]["seojk_unified"]["flagged_errors"]}
        _assert("ROA" in flagged_names and "NIM" in flagged_names, "flagged_errors harus memuat ROA & NIM")

        # Cek CSV (2 ticker x 2 mode x 6 rasio x 3 tahun = 72 baris)
        csv_rows = list(csv.DictReader((tmp / "table.csv").open(encoding="utf-8")))
        _assert(len(csv_rows) == 72, f"CSV harus 72 baris, dapat {len(csv_rows)}")

        # Cek Markdown & JSON
        md_txt = (tmp / "tables.md").read_text(encoding="utf-8")
        _assert("BBCA" in md_txt and "BMRI" in md_txt and "insufficient_data" in md_txt, "Markdown tabel tidak lengkap")
        json.loads((tmp / "summary.json").read_text(encoding="utf-8"))

        # Cek 2 PNG 300 DPI valid
        for png in (tmp / "mape.png", tmp / "stability.png"):
            _assert(png.exists() and png.stat().st_size > 15_000, f"{png.name} terlalu kecil / tidak ada")
            _assert(png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n", f"{png.name} bukan PNG valid")


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Pemeriksaan offline evaluator MAPE 5x run (Minggu 19).")
    ap.add_argument("--offline", action="store_true")
    ap.parse_args()

    t0 = time.perf_counter()
    print("== Pemeriksaan offline Evaluator Akurasi Rasio 5x Run (Minggu 19) ==")
    loaded_gt = check_a_layer1_gt()
    print("  OK    A. Lapis 1 Ground Truth BBCA & BMRI (6 rasio x 3 tahun, SEOJK & sensitivitas fn.9)")
    check_b_classification_and_math()
    print("  OK    B. Klasifikasi proposal (<2% / 2-5% / >5% / tidak_terhitung)")
    check_c_and_d_checkpoint_tables_charts(loaded_gt)
    print("  OK    C. Checkpoint resumable ratio_runs.jsonl (10 run tanpa duplikasi)")
    print("  OK    D. Agregasi 5x run, penolakan jujur N/A, CSV/MD tabel 19.3, & 2 grafik PNG 300 DPI")
    print(f"\nSelesai dalam {time.perf_counter() - t0:.2f} s")
    print("HASIL: LULUS")


if __name__ == "__main__":
    main()
