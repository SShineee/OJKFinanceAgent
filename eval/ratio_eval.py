"""
Minggu 19 (tugas 19.1-19.6, Keputusan 19.A-19.D) -- Skenario 2: Evaluasi Akurasi Rasio (MAPE)
6 rasio x 3 tahun (2023-2025) x 5 run independen pada BBCA (pengembangan) & BMRI (uji lintas bank).
docs/PANDUAN_MINGGU19.md.

Arsitektur 2-tahap resumable (tahan gangguan jaringan & pisahkan run LLM dari pelaporan):
  1. `--run`    : jalankan cabang inti `Extraction Agent` -> `Financial Analyst Agent` sebanyak
                  `N` run independen (`N=5`) per emiten tanpa Tavily/Reporting -> simpan tiap run
                  ke `results/ratio_runs.jsonl` (resumable per `{ticker}_r{run_id}`);
  2. `--report` : hitung statistik 0 token dari `results/ratio_runs.jsonl` + Lapis 1 GT ->
                  `results/ratio_eval_summary.json`, `results/ratio_eval_table.csv`,
                  `results/ratio_eval_tables.md`, `results/ratio_mape_chart.png`, dan
                  `results/ratio_stability_chart.png`.

Jalankan:
  python -m eval.ratio_eval --run --ticker bbca --runs 5
  python -m eval.ratio_eval --run --ticker bmri --runs 5
  python -m eval.ratio_eval --run --all --runs 5
  python -m eval.ratio_eval --report
"""

import argparse
import csv
import json
import math
import statistics
import sys
import time
from collections import Counter
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import config
from src import ratio_profiles as rp
from src.agents import analyst as an

RUNS_PATH = config.RESULTS / "ratio_runs.jsonl"
SUMMARY_JSON_PATH = config.RESULTS / "ratio_eval_summary.json"
TABLE_CSV_PATH = config.RESULTS / "ratio_eval_table.csv"
TABLES_MD_PATH = config.RESULTS / "ratio_eval_tables.md"
CHART_MAPE_PATH = config.RESULTS / "ratio_mape_chart.png"
CHART_STABILITY_PATH = config.RESULTS / "ratio_stability_chart.png"

YEARS: tuple[int, ...] = (2023, 2024, 2025)
TICKERS: tuple[str, ...] = ("bbca", "bmri")
RATIO_ORDER: tuple[str, ...] = tuple(rp.BANK_PROFILE.ratio_names)
COMPARATIVE_2022_METRICS: tuple[str, ...] = (
    "total_assets",
    "total_assets_bank",
    "tier1_capital_bank",
    "earning_assets",
)
MODES: tuple[str, ...] = ("seojk_unified", "after_tax_nim_ending")
MAPE_TARGET_PCT = 5.0
MAPE_EXCELLENT_PCT = 2.0

TABLE_CSV_COLUMNS: tuple[str, ...] = (
    "ticker",
    "role",
    "mode",
    "ratio",
    "year",
    "n_ok",
    "n_runs",
    "mean_pct",
    "std_pct",
    "system_mean_std",
    "official_pct",
    "ae_pp",
    "ape_pct",
    "ape_all_runs_pct",
    "classification",
    "passed_5pct",
    "basis_primary",
    "missing_inputs",
)

CLASS_LABELS_ID: dict[str, str] = {
    "sangat_akurat": "Sangat Akurat",
    "akurat": "Akurat",
    "kurang_akurat": "Kurang Akurat",
    "tidak_terhitung": "Tidak Terhitung",
}


# ----------------------------------------------------------------- Klasifikasi & Checkpoint


def classify_mape(mape: float | None) -> str:
    """Klasifikasi proposal (Tabel 3.2, 19.4): <2% sangat akurat, 2-5% akurat, >5% kurang akurat."""
    if mape is None or (isinstance(mape, float) and math.isnan(mape)):
        return "tidak_terhitung"
    if mape < MAPE_EXCELLENT_PCT:
        return "sangat_akurat"
    if mape <= MAPE_TARGET_PCT:
        return "akurat"
    return "kurang_akurat"


def make_run_key(ticker: str, run_id: int) -> str:
    return f"{ticker.strip().lower()}_r{int(run_id)}"


def load_runs_map(path: Path = RUNS_PATH) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    out: dict[str, dict[str, Any]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        key = str(rec.get("run_key") or make_run_key(rec["ticker"], int(rec["run_id"])))
        out[key] = rec
    return out


def save_runs_map(runs_map: dict[str, dict[str, Any]], path: Path = RUNS_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    ordered_keys = sorted(
        runs_map,
        key=lambda k: (str(runs_map[k].get("ticker", "")), int(runs_map[k].get("run_id", 0))),
    )
    lines = [json.dumps(runs_map[k], ensure_ascii=False) for k in ordered_keys]
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def _fmt_id(val: float | None, digits: int = 2, suffix: str = "") -> str:
    if val is None or (isinstance(val, float) and math.isnan(val)):
        return "N/A"
    return f"{val:.{digits}f}{suffix}".replace(".", ",")


def _get_year_bucket(by_year: dict[Any, Any], year: int) -> dict[str, Any]:
    return by_year.get(year) or by_year.get(str(year)) or {}


# ----------------------------------------------------------------- Tahap 1: Eksekusi Run Independen


def _normalize_extracted_for_json(extracted: dict[Any, Any]) -> dict[str, Any]:
    return {str(int(y)): v for y, v in sorted(extracted.items(), key=lambda kv: int(kv[0]))}


def _normalize_by_year_for_json(by_year: dict[Any, Any]) -> dict[str, Any]:
    return {str(int(y)): v for y, v in sorted(by_year.items(), key=lambda kv: int(kv[0]))}


def run_single_evaluation(
    ticker: str,
    run_id: int,
    *,
    delay_between_groups: float = 0.5,
) -> dict[str, Any]:
    """Jalankan 1 run independen Extraction Agent -> Financial Analyst Agent (6 rasio x 2023-2025)."""
    from src.agents import extraction as ext

    code = ticker.strip().lower()
    t0 = time.perf_counter()

    res_main = ext.extract_metrics(
        ticker=code,
        years=list(YEARS),
        gate4_only=False,
        delay_between_groups=delay_between_groups,
    )
    res_2022 = ext.extract_metrics(
        ticker=code,
        years=2022,
        source_doc_year=2023,
        metric_keys=COMPARATIVE_2022_METRICS,
        delay_between_groups=delay_between_groups,
    )

    extracted: dict[int, dict[str, Any]] = {
        2022: res_2022["extracted_data"][2022],
        **{int(y): v for y, v in res_main["extracted_data"].items()},
    }

    s1 = res_main["extraction_stats"]
    s2 = res_2022["extraction_stats"]
    ext_stats = {
        "llm_calls": int(s1["llm_calls"]) + int(s2["llm_calls"]),
        "tool_calls": int(s1["tool_calls"]) + int(s2["tool_calls"]),
        "total_tokens": int(s1["total_tokens"]) + int(s2["total_tokens"]),
        "rate_limit_retries": int(s1["rate_limit_retries"]) + int(s2["rate_limit_retries"]),
        "tool_error_retries": int(s1["tool_error_retries"]) + int(s2["tool_error_retries"]),
        "seconds": round(float(s1["seconds"]) + float(s2["seconds"]), 2),
    }
    ext_errors = [*res_2022.get("extraction_errors", []), *res_main.get("extraction_errors", [])]

    # Hitung rasio dalam mode baku SEOJK & sensitivitas fn.9 dari extracted_data yang sama (0 token)
    an_seojk = an.analyze_ratios(
        extracted,
        "bank",
        years=YEARS,
        ticker=code,
        allow_ending_fallback=True,
        roa_mode="seojk_pbt",
        nim_use_average=True,
        use_llm_summary=False,
    )
    an_fn9 = an.analyze_ratios(
        extracted,
        "bank",
        years=YEARS,
        ticker=code,
        allow_ending_fallback=True,
        roa_mode="after_tax",
        nim_use_average=False,
        use_llm_summary=False,
    )

    total_sec = round(time.perf_counter() - t0, 2)
    return {
        "run_key": make_run_key(code, run_id),
        "ticker": code,
        "role": "pengembangan" if code == config.DEV_TICKER else "uji",
        "run_id": int(run_id),
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "provider": config.get_llm_provider(),
        "model": config.GROQ_MODEL,
        "reasoning_effort": config.REASONING_EFFORT_EXTRACTION,
        "years": list(YEARS),
        "extraction_stats": ext_stats,
        "extraction_errors": ext_errors,
        "extracted_data": _normalize_extracted_for_json(extracted),
        "ratios_seojk": _normalize_by_year_for_json(an_seojk["by_year"]),
        "ratios_fn9": _normalize_by_year_for_json(an_fn9["by_year"]),
        "total_seconds": total_sec,
    }


def _is_valid_run_record(rec: dict[str, Any]) -> bool:
    """Pastikan hasil run benar-benar berasal dari panggilan LLM (bukan gagal koneksi offline 0 token)."""
    st = rec.get("extraction_stats") or {}
    if int(st.get("total_tokens", 0)) <= 0:
        return False
    ok_metrics = sum(
        1
        for ym in (rec.get("extracted_data") or {}).values()
        if isinstance(ym, dict)
        for item in ym.values()
        if isinstance(item, dict) and item.get("status") == "ok"
    )
    return ok_metrics > 0


def execute_runs(
    tickers: Sequence[str],
    *,
    n_runs: int = 5,
    runs_path: Path = RUNS_PATH,
    delay_between_groups: float = 0.5,
    run_delay: float = 2.0,
    force: bool = False,
) -> dict[str, dict[str, Any]]:
    """Jalankan `n_runs` independen per emiten secara resumable ke `results/ratio_runs.jsonl`."""
    raw_map = {} if force else load_runs_map(runs_path)
    runs_map = {k: v for k, v in raw_map.items() if _is_valid_run_record(v)}
    total_jobs = len(tickers) * n_runs
    done_counter = 0

    for ticker in tickers:
        code = ticker.strip().lower()
        for run_id in range(1, n_runs + 1):
            done_counter += 1
            key = make_run_key(code, run_id)
            if key in runs_map and not force:
                print(
                    f"  [{done_counter:02d}/{total_jobs}] {key}: sudah ada di cache -- dilewati",
                    flush=True,
                )
                continue

            print(
                f"  [{done_counter:02d}/{total_jobs}] {key}: menjalankan Extraction -> Analyst (segar)...",
                flush=True,
            )
            rec = run_single_evaluation(code, run_id, delay_between_groups=delay_between_groups)
            if not _is_valid_run_record(rec):
                raise RuntimeError(
                    f"{key}: ekstraksi gagal total (0 token / 0 metrik valid; "
                    f"errors={rec['extraction_errors'][:2]}) -- tidak disimpan ke cache"
                )
            runs_map[key] = rec
            save_runs_map(runs_map, runs_path)

            ok_ratios = sum(
                1
                for y in YEARS
                for rname in RATIO_ORDER
                if _get_year_bucket(rec["ratios_seojk"], y).get(rname, {}).get("status") == "ok"
            )
            st = rec["extraction_stats"]
            print(
                f"  [{done_counter:02d}/{total_jobs}] {key}: selesai | rasio_ok={ok_ratios}/18 | "
                f"llm={st['llm_calls']} | tok={st['total_tokens']:,} | {rec['total_seconds']} s | "
                f"err={len(rec['extraction_errors'])}",
                flush=True,
            )
            if run_delay > 0 and done_counter < total_jobs:
                time.sleep(run_delay)

    return runs_map


# ----------------------------------------------------------------- Tahap 2: Agregasi Statistik (0 Token)


def compute_layer1_gt_summary(
    ticker: str,
    gt_extracted: dict[int, dict[str, Any]],
    official: dict[str, dict[int, float]],
) -> dict[str, dict[str, Any]]:
    """Hitung Lapis 1 (Formula pada Ground Truth mentah, 0 token) untuk pemisahan error formula vs ekstraksi."""
    out: dict[str, dict[str, Any]] = {}
    configs = (
        ("seojk_unified", "seojk_pbt", True),
        ("after_tax_nim_ending", "after_tax", False),
    )
    for mode_name, roa_mode, nim_avg in configs:
        res = an.analyze_ratios(
            gt_extracted,
            "bank",
            years=YEARS,
            ticker=ticker,
            allow_ending_fallback=False,
            roa_mode=roa_mode,
            nim_use_average=nim_avg,
            use_llm_summary=False,
        )
        by_ratio: dict[str, dict[str, Any]] = {}
        for rname in RATIO_ORDER:
            aes: list[float] = []
            apes: list[float] = []
            by_yr: dict[str, Any] = {}
            for y in YEARS:
                it = _get_year_bucket(res["by_year"], y).get(rname, {})
                v = it.get("value")
                ref = official.get(rname, {}).get(y)
                ae = round(abs(v - ref), 4) if (v is not None and ref is not None) else None
                ape = round(ae / ref * 100.0, 2) if (ae is not None and ref) else None
                if it.get("status") == "ok" and ae is not None and ape is not None:
                    aes.append(ae)
                    apes.append(ape)
                by_yr[str(y)] = {
                    "value_pct": round(float(v), 4) if v is not None else None,
                    "official_pct": ref,
                    "ae_pp": ae,
                    "ape_pct": ape,
                    "basis_used": it.get("basis_used"),
                }
            mae = round(statistics.mean(aes), 4) if aes else None
            mape = round(statistics.mean(apes), 2) if apes else None
            by_ratio[rname] = {
                "n_ok": len(aes),
                "n_total": len(YEARS),
                "mae_pp": mae,
                "mape_pct": mape,
                "classification": classify_mape(mape),
                "passed_5pct": len(aes) == len(YEARS) and mape is not None and mape < MAPE_TARGET_PCT,
                "by_year": by_yr,
            }
        valid_mapes = [v["mape_pct"] for v in by_ratio.values() if v["mape_pct"] is not None]
        out[mode_name] = {
            "ratios_passed_5pct": sum(1 for v in by_ratio.values() if v["passed_5pct"]),
            "avg_mape_pct": round(statistics.mean(valid_mapes), 2) if valid_mapes else None,
            "by_ratio": by_ratio,
        }
    return out


def _aggregate_metric_diagnostics(
    ticker_runs: Sequence[dict[str, Any]],
    gt_extracted: dict[int, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Bandingkan nilai mentah `extracted_data` lintas 5 run terhadap GT untuk forensik error (19.5)."""
    diag: dict[str, dict[str, Any]] = {}
    all_keys = sorted({mk for ym in gt_extracted.values() for mk in ym})
    for mk in all_keys:
        per_year: dict[str, Any] = {}
        for y in (2022, *YEARS):
            gt_item = gt_extracted.get(y, {}).get(mk)
            gt_val = float(gt_item["value_million_idr"]) if gt_item and gt_item.get("value_million_idr") is not None else None
            vals: list[float] = []
            apes: list[float] = []
            pages_counter: Counter[int] = Counter()
            for r in ticker_runs:
                ym = r.get("extracted_data", {}).get(str(y)) or r.get("extracted_data", {}).get(y) or {}
                item = ym.get(mk) or {}
                if item.get("status") == "ok" and item.get("value_million_idr") is not None:
                    v = float(item["value_million_idr"])
                    vals.append(v)
                    if gt_val and gt_val != 0:
                        apes.append(abs(v - gt_val) / abs(gt_val) * 100.0)
                    for pg in item.get("source_pages") or []:
                        if isinstance(pg, int):
                            pages_counter[pg] += 1
            if gt_val is None and not vals:
                continue
            per_year[str(y)] = {
                "gt_million_idr": round(gt_val, 2) if gt_val is not None else None,
                "n_ok": len(vals),
                "n_runs": len(ticker_runs),
                "mean_million_idr": round(statistics.mean(vals), 2) if vals else None,
                "std_million_idr": round(statistics.stdev(vals), 2) if len(vals) >= 2 else (0.0 if len(vals) == 1 else None),
                "mean_ape_pct": round(statistics.mean(apes), 2) if apes else None,
                "max_ape_pct": round(max(apes), 2) if apes else None,
                "top_pages": [pg for pg, _ in pages_counter.most_common(3)],
            }
        if per_year:
            diag[mk] = per_year
    return diag


def aggregate_ticker_runs(
    ticker: str,
    ticker_runs: Sequence[dict[str, Any]],
    gt_extracted: dict[int, dict[str, Any]],
    official: dict[str, dict[int, float]],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Agregasi lengkap 1 emiten lintas N run (Lapis 1 GT + Lapis 2 E2E + tabel 19.3 + forensik 19.5)."""
    code = ticker.strip().lower()
    role = "pengembangan" if code == config.DEV_TICKER else "uji"
    runs_sorted = sorted(ticker_runs, key=lambda r: int(r["run_id"]))
    n_runs = len(runs_sorted)

    layer1 = compute_layer1_gt_summary(code, gt_extracted, official)
    layer2: dict[str, Any] = {}
    table_rows: list[dict[str, Any]] = []

    mode_field = {
        "seojk_unified": "ratios_seojk",
        "after_tax_nim_ending": "ratios_fn9",
    }

    for mode_name in MODES:
        rfield = mode_field[mode_name]
        by_ratio: dict[str, Any] = {}
        flagged_errors: list[dict[str, Any]] = []

        for rname in RATIO_ORDER:
            by_year_summary: dict[str, Any] = {}
            year_aes: list[float] = []
            year_apes: list[float] = []
            year_stds: list[float] = []
            all_run_aes: list[float] = []
            all_run_apes: list[float] = []
            n_ok_total = 0

            # Hitung juga MAPE tiap run individu (untuk error bar std antar-run pada grafik)
            per_run_mapes: list[float] = []
            for rec in runs_sorted:
                run_apes_this: list[float] = []
                for y in YEARS:
                    it = _get_year_bucket(rec[rfield], y).get(rname, {})
                    v = it.get("value")
                    ref = official.get(rname, {}).get(y)
                    if it.get("status") == "ok" and v is not None and ref:
                        run_apes_this.append(abs(float(v) - ref) / ref * 100.0)
                if run_apes_this:
                    per_run_mapes.append(statistics.mean(run_apes_this))

            for y in YEARS:
                ref = official.get(rname, {}).get(y)
                vals: list[float] = []
                run_aes_y: list[float] = []
                run_apes_y: list[float] = []
                basis_cnt: Counter[str] = Counter()
                miss_cnt: Counter[str] = Counter()

                for rec in runs_sorted:
                    it = _get_year_bucket(rec[rfield], y).get(rname, {})
                    if it.get("basis_used"):
                        basis_cnt[str(it["basis_used"])] += 1
                    for mi in it.get("missing_inputs") or []:
                        miss_cnt[str(mi)] += 1
                    if it.get("status") == "ok" and it.get("value") is not None:
                        fv = float(it["value"])
                        vals.append(fv)
                        if ref:
                            ae_i = abs(fv - ref)
                            ape_i = ae_i / ref * 100.0
                            run_aes_y.append(ae_i)
                            run_apes_y.append(ape_i)

                n_ok = len(vals)
                n_ok_total += n_ok
                mean_v = round(statistics.mean(vals), 4) if vals else None
                std_v = round(statistics.stdev(vals), 4) if len(vals) >= 2 else (0.0 if len(vals) == 1 else None)
                min_v = round(min(vals), 4) if vals else None
                max_v = round(max(vals), 4) if vals else None

                ae_mean_pp = round(abs(mean_v - ref), 4) if (mean_v is not None and ref is not None) else None
                ape_mean_pct = round(ae_mean_pp / ref * 100.0, 2) if (ae_mean_pp is not None and ref) else None
                # Gunakan rata-rata error absolut per run (bukan |mean - ref|) agar error + dan - antar run tidak saling meniadakan
                ae_pp = round(statistics.mean(run_aes_y), 4) if run_aes_y else None
                ape_pct = round(statistics.mean(run_apes_y), 2) if run_apes_y else None
                ape_all_y_std = (
                    round(statistics.stdev(run_apes_y), 2)
                    if len(run_apes_y) >= 2
                    else (0.0 if len(run_apes_y) == 1 else None)
                )

                if ae_pp is not None and ape_pct is not None:
                    year_aes.append(ae_pp)
                    year_apes.append(ape_pct)
                if std_v is not None:
                    year_stds.append(std_v)
                all_run_aes.extend(run_aes_y)
                all_run_apes.extend(run_apes_y)

                cls_y = classify_mape(ape_pct)
                passed_y = (n_ok > 0) and (ape_pct is not None) and (ape_pct < MAPE_TARGET_PCT)
                sys_str = (
                    f"{_fmt_id(mean_v, 2)}% ± {_fmt_id(std_v, 2)}%"
                    if mean_v is not None
                    else "N/A (insufficient_data)"
                )
                basis_primary = basis_cnt.most_common(1)[0][0] if basis_cnt else ""
                miss_str = "; ".join(f"{k} ({v}x)" for k, v in miss_cnt.most_common())

                by_year_summary[str(y)] = {
                    "n_ok": n_ok,
                    "n_runs": n_runs,
                    "mean_pct": mean_v,
                    "std_pct": std_v,
                    "min_pct": min_v,
                    "max_pct": max_v,
                    "official_pct": ref,
                    "ae_pp": ae_pp,
                    "ape_pct": ape_pct,
                    "ae_of_mean_pp": ae_mean_pp,
                    "ape_of_mean_pct": ape_mean_pct,
                    "ape_std_pct": ape_all_y_std,
                    "classification": cls_y,
                    "passed_5pct": passed_y,
                    "basis_counts": dict(basis_cnt),
                    "missing_counts": dict(miss_cnt),
                }

                table_rows.append({
                    "ticker": code,
                    "role": role,
                    "mode": mode_name,
                    "ratio": rname,
                    "year": y,
                    "n_ok": n_ok,
                    "n_runs": n_runs,
                    "mean_pct": mean_v,
                    "std_pct": std_v,
                    "system_mean_std": sys_str,
                    "official_pct": ref,
                    "ae_pp": ae_pp,
                    "ape_pct": ape_pct,
                    "ape_all_runs_pct": ape_pct,
                    "classification": cls_y,
                    "passed_5pct": passed_y,
                    "basis_primary": basis_primary,
                    "missing_inputs": miss_str,
                })

            mae_ratio = round(statistics.mean(year_aes), 4) if year_aes else None
            mape_ratio = round(statistics.mean(year_apes), 2) if year_apes else None
            mae_all_ratio = round(statistics.mean(all_run_aes), 4) if all_run_aes else None
            mape_all_ratio = round(statistics.mean(all_run_apes), 2) if all_run_apes else None
            mape_run_mean = round(statistics.mean(per_run_mapes), 2) if per_run_mapes else None
            mape_run_std = (
                round(statistics.stdev(per_run_mapes), 2)
                if len(per_run_mapes) >= 2
                else (0.0 if len(per_run_mapes) == 1 else None)
            )
            mean_inter_run_std = round(statistics.mean(year_stds), 4) if year_stds else None

            l1_mape = layer1[mode_name]["by_ratio"][rname]["mape_pct"]
            delta_ext = (
                round(mape_ratio - l1_mape, 2)
                if (mape_ratio is not None and l1_mape is not None)
                else None
            )
            cls_r = classify_mape(mape_ratio)
            passed_r = (
                len(year_apes) == len(YEARS)
                and mape_ratio is not None
                and mape_ratio < MAPE_TARGET_PCT
            )

            by_ratio[rname] = {
                "n_ok_total": n_ok_total,
                "n_possible_total": len(YEARS) * n_runs,
                "n_years_ok": len(year_apes),
                "n_years_total": len(YEARS),
                "mean_inter_run_std_pp": mean_inter_run_std,
                "mae_pp": mae_ratio,
                "mape_pct": mape_ratio,
                "mae_all_runs_pp": mae_all_ratio,
                "mape_all_runs_pct": mape_all_ratio,
                "mape_run_mean_pct": mape_run_mean,
                "mape_run_std_pct": mape_run_std,
                "layer1_gt_mape_pct": l1_mape,
                "extraction_delta_mape_pp": delta_ext,
                "classification": cls_r,
                "passed_5pct": passed_r,
                "by_year": by_year_summary,
            }

            if (mape_ratio is None) or (mape_ratio > MAPE_TARGET_PCT) or (n_ok_total < len(YEARS) * n_runs):
                flagged_errors.append({
                    "ratio": rname,
                    "n_ok_total": n_ok_total,
                    "n_possible_total": len(YEARS) * n_runs,
                    "layer1_gt_mape_pct": l1_mape,
                    "layer2_e2e_mape_pct": mape_ratio,
                    "mape_run_std_pct": mape_run_std,
                    "extraction_delta_mape_pp": delta_ext,
                    "classification": cls_r,
                })

        valid_mapes = [v["mape_pct"] for v in by_ratio.values() if v["mape_pct"] is not None]
        valid_all_mapes = [v["mape_all_runs_pct"] for v in by_ratio.values() if v["mape_all_runs_pct"] is not None]
        layer2[mode_name] = {
            "n_runs": n_runs,
            "ratios_passed_5pct": sum(1 for v in by_ratio.values() if v["passed_5pct"]),
            "ratios_computed_all_years": sum(1 for v in by_ratio.values() if v["n_years_ok"] == len(YEARS)),
            "avg_mape_pct": round(statistics.mean(valid_mapes), 2) if valid_mapes else None,
            "avg_mape_all_runs_pct": round(statistics.mean(valid_all_mapes), 2) if valid_all_mapes else None,
            "by_ratio": by_ratio,
            "flagged_errors": flagged_errors,
        }

    # Telemetri 5 run
    secs = [float(r.get("total_seconds", 0.0)) for r in runs_sorted]
    toks = [int((r.get("extraction_stats") or {}).get("total_tokens", 0)) for r in runs_sorted]
    calls = [int((r.get("extraction_stats") or {}).get("llm_calls", 0)) for r in runs_sorted]
    tcalls = [int((r.get("extraction_stats") or {}).get("tool_calls", 0)) for r in runs_sorted]
    rl_ret = sum(int((r.get("extraction_stats") or {}).get("rate_limit_retries", 0)) for r in runs_sorted)
    te_ret = sum(int((r.get("extraction_stats") or {}).get("tool_error_retries", 0)) for r in runs_sorted)

    telemetry = {
        "n_runs": n_runs,
        "total_seconds": round(sum(secs), 2),
        "mean_seconds": round(statistics.mean(secs), 2) if secs else 0.0,
        "std_seconds": round(statistics.stdev(secs), 2) if len(secs) >= 2 else 0.0,
        "total_tokens": sum(toks),
        "mean_tokens": round(statistics.mean(toks), 1) if toks else 0.0,
        "total_llm_calls": sum(calls),
        "mean_llm_calls": round(statistics.mean(calls), 1) if calls else 0.0,
        "total_tool_calls": sum(tcalls),
        "rate_limit_retries": rl_ret,
        "tool_error_retries": te_ret,
    }

    ticker_summary = {
        "ticker": code,
        "role": role,
        "years": list(YEARS),
        "n_runs": n_runs,
        "telemetry": telemetry,
        "layer1_gt": layer1,
        "layer2_e2e": layer2,
        "metric_diagnostics": _aggregate_metric_diagnostics(runs_sorted, gt_extracted),
    }
    return ticker_summary, table_rows


def build_ratio_eval_summary(
    runs_map: dict[str, dict[str, Any]],
    *,
    gt_loader=None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Bangun ringkasan gabungan terpisah BBCA (pengembangan) vs BMRI (uji) dari `ratio_runs.jsonl`."""
    loader = gt_loader or an._load_extracted_from_gt
    by_ticker_runs: dict[str, list[dict[str, Any]]] = {}
    for rec in runs_map.values():
        by_ticker_runs.setdefault(str(rec["ticker"]).lower(), []).append(rec)

    per_ticker: dict[str, Any] = {}
    all_rows: list[dict[str, Any]] = []
    for code in sorted(by_ticker_runs):
        gt_ext, official = loader(code)
        tsum, trows = aggregate_ticker_runs(code, by_ticker_runs[code], gt_ext, official)
        per_ticker[code] = tsum
        all_rows.extend(trows)

    summary = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "task": "Minggu 19 Skenario 2 -- Evaluasi Akurasi Rasio (MAPE 5x Run)",
        "system_model": config.GROQ_MODEL,
        "provider": config.get_llm_provider(),
        "mape_target_pct": MAPE_TARGET_PCT,
        "mape_excellent_pct": MAPE_EXCELLENT_PCT,
        "years": list(YEARS),
        "tickers": sorted(per_ticker),
        "per_ticker": per_ticker,
    }
    return summary, all_rows


# ----------------------------------------------------------------- Ekspor Tabel CSV & Markdown (19.3)


def write_table_csv(rows: Sequence[dict[str, Any]], path: Path = TABLE_CSV_PATH) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(TABLE_CSV_COLUMNS))
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in TABLE_CSV_COLUMNS})
    return path


def render_tables_markdown(summary: dict[str, Any], path: Path = TABLES_MD_PATH) -> Path:
    """Bangun tabel Markdown siap tempel Bab 4.6 berformat `rasio | tahun | nilai_sistem | referensi | AE | APE`."""
    lines: list[str] = [
        "# Tabel Hasil Skenario 2 — Evaluasi Akurasi Rasio (MAPE 5× Run, Tugas `19.3`–`19.4`)",
        "",
        f"- **Model sistem:** `{summary['system_model']}` (`{summary['provider']}`, `temperature=0.0`)",
        f"- **Periode:** `2023–2025` | **Ambang Akurat Proposal:** `< 2%` Sangat Akurat, `2–5%` Akurat, `> 5%` Kurang Akurat",
        "- **Prinsip Pelaporan (`19.1b`):** Hasil **BBCA (pengembangan)** dan **BMRI (uji lintas bank — klaim utama)** dilaporkan terpisah.",
        "",
    ]

    for mode_name, mode_title in (
        ("seojk_unified", "Mode Utama — Formula Baku Tunggal SEOJK (Klaim Primer Sistem Agnostik-Emiten)"),
        ("after_tax_nim_ending", "Analisis Sensitivitas — ROA Laba Setelah Pajak & NIM Saldo Akhir (Pembanding Bab 4.6)"),
    ):
        lines.append(f"## {mode_title}")
        lines.append("")
        for code in summary["tickers"]:
            td = summary["per_ticker"][code]
            role_lbl = "Pengembangan" if td["role"] == "pengembangan" else "Uji Lintas Bank — Klaim Utama"
            l1 = td["layer1_gt"][mode_name]
            l2 = td["layer2_e2e"][mode_name]
            n_runs = td["n_runs"]

            lines.append(f"### {code.upper()} ({role_lbl}, `n_runs = {n_runs}`)")
            lines.append("")
            lines.append("#### Ringkasan per Rasio (Lintas 2023–2025)")
            lines.append("")
            lines.append("| Rasio | Terhitung | Lapis 1 GT MAPE | Lapis 2 MAE (`pp`) | Lapis 2 MAPE (`%`) | Std MAPE Antar-Run | Delta Ekstraksi (`L2−L1`) | Klasifikasi |")
            lines.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |")
            for rname in RATIO_ORDER:
                br = l2["by_ratio"][rname]
                ok_s = f"{br['n_ok_total']}/{br['n_possible_total']}"
                l1_s = _fmt_id(br["layer1_gt_mape_pct"], 2, "%")
                mae_s = _fmt_id(br["mae_pp"], 3)
                mape_s = _fmt_id(br["mape_pct"], 2, "%")
                rstd_s = _fmt_id(br["mape_run_std_pct"], 2, "%")
                d_s = (
                    f"+{_fmt_id(br['extraction_delta_mape_pp'], 2)} pp"
                    if (br["extraction_delta_mape_pp"] is not None and br["extraction_delta_mape_pp"] >= 0)
                    else _fmt_id(br["extraction_delta_mape_pp"], 2, " pp")
                )
                cls_s = CLASS_LABELS_ID.get(br["classification"], br["classification"])
                lines.append(f"| **{rname}** | {ok_s} | {l1_s} | {mae_s} | **{mape_s}** | {rstd_s} | {d_s} | {cls_s} |")

            avg_l1 = _fmt_id(l1["avg_mape_pct"], 2, "%")
            avg_l2 = _fmt_id(l2["avg_mape_pct"], 2, "%")
            lines.append(
                f"| **Rata-rata / Lolos `<5%`** | {l2['ratios_computed_all_years']}/6 penuh | {avg_l1} (`{l1['ratios_passed_5pct']}/6`) | — | **{avg_l2}** (`{l2['ratios_passed_5pct']}/6`) | — | — | — |"
            )
            lines.append("")

            # Tabel rinci 19.3 hanya untuk mode utama (agar dokumen tidak bertele-tele, detail lengkap tetap di CSV)
            if mode_name == "seojk_unified":
                lines.append("#### Tabel Rinci per Rasio × Tahun (`19.3`)")
                lines.append("")
                lines.append("| Rasio | Tahun | Terhitung | Nilai Sistem (`mean ± std`) | Nilai Referensi | AE (`pp`) | APE (`%`) | Klasifikasi |")
                lines.append("| --- | :---: | :---: | ---: | ---: | ---: | ---: | --- |")
                for rname in RATIO_ORDER:
                    for y in YEARS:
                        yr = l2["by_ratio"][rname]["by_year"][str(y)]
                        if yr["mean_pct"] is not None:
                            sys_s = f"{_fmt_id(yr['mean_pct'], 2)}% ± {_fmt_id(yr['std_pct'], 2)}%"
                        else:
                            sys_s = "N/A (`insufficient_data`)"
                        ref_s = _fmt_id(yr["official_pct"], 2, "%")
                        ae_s = _fmt_id(yr["ae_pp"], 3)
                        ape_s = _fmt_id(yr["ape_pct"], 2, "%")
                        cls_s = CLASS_LABELS_ID.get(yr["classification"], yr["classification"])
                        lines.append(
                            f"| {rname} | {y} | {yr['n_ok']}/{yr['n_runs']} | {sys_s} | {ref_s} | {ae_s} | {ape_s} | {cls_s} |"
                        )
                lines.append("")

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


# ----------------------------------------------------------------- Grafik 300 DPI Bab 4 (19.6)


def _plot_capped_bar(
    ax,
    x_pos: float,
    val: float | None,
    width: float,
    color: str,
    y_cap: float,
    *,
    yerr: float | None = None,
    label: str | None = None,
    na_note: str = "N/A",
) -> None:
    """Gambar 1 batang MAPE dengan penanganan jujur `N/A` & batas tampilan rapi untuk outlier > y_cap."""
    if val is None or (isinstance(val, float) and math.isnan(val)):
        # Kotak kosong bergaris putus-putus (bukan 0%!) agar rasio tidak_terhitung tampil jujur
        ax.bar(
            x_pos,
            y_cap * 0.06,
            width=width,
            facecolor="#f1f5f9",
            edgecolor="#64748b",
            linestyle="--",
            linewidth=0.9,
            label=label,
        )
        ax.text(
            x_pos,
            y_cap * 0.085,
            na_note,
            ha="center",
            va="bottom",
            fontsize=7.8,
            fontweight="bold",
            color="#475569",
        )
        return

    capped = val > y_cap
    plot_h = y_cap if capped else val
    hatch = "///" if capped else None
    kw: dict[str, Any] = {
        "width": width,
        "color": color,
        "edgecolor": "#1e293b",
        "linewidth": 0.7,
        "hatch": hatch,
        "label": label,
    }
    if yerr is not None and not capped and yerr > 0:
        low_err = min(yerr, plot_h)
        high_err = min(yerr, max(0.0, y_cap - plot_h))
        kw["yerr"] = [[low_err], [high_err]]
        kw["capsize"] = 2.8
        kw["error_kw"] = {"elinewidth": 0.9, "ecolor": "#0f172a"}

    ax.bar(x_pos, plot_h, **kw)
    lbl = f"{val:.1f}%*".replace(".", ",") if capped else f"{val:.2f}%".replace(".", ",")
    if not capped and val >= 10.0:
        lbl = f"{val:.1f}%".replace(".", ",")
    y_txt = plot_h + (y_cap * 0.025)
    if yerr is not None and not capped and yerr > 0:
        y_txt = min(plot_h + min(yerr, max(0.0, y_cap - plot_h)) + (y_cap * 0.022), y_cap * 1.04)
    ax.text(
        x_pos,
        y_txt,
        lbl,
        ha="center",
        va="bottom",
        fontsize=7.3,
        fontweight="bold",
        color="#991b1b" if capped else "#0f172a",
    )


def render_ratio_charts(
    summary: dict[str, Any],
    *,
    mape_chart_path: Path = CHART_MAPE_PATH,
    stability_chart_path: Path = CHART_STABILITY_PATH,
    mode_name: str = "seojk_unified",
) -> tuple[Path, Path]:
    """Render 2 grafik 300 DPI siap Bab 4.6 (19.6): (1) MAPE BBCA vs BMRI + ambang 5%; (2) L1 GT vs L2 5-run."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    mape_chart_path.parent.mkdir(parents=True, exist_ok=True)
    stability_chart_path.parent.mkdir(parents=True, exist_ok=True)

    tickers = [t for t in ("bbca", "bmri") if t in summary["per_ticker"]]
    if not tickers:
        tickers = list(summary["tickers"])

    # Tentukan batas atas tampilan agar rasio <5% tetap jelas meski ada outlier >30%
    all_vals: list[float] = []
    for tk in tickers:
        l1 = summary["per_ticker"][tk]["layer1_gt"][mode_name]["by_ratio"]
        l2 = summary["per_ticker"][tk]["layer2_e2e"][mode_name]["by_ratio"]
        for rname in RATIO_ORDER:
            for src in (l1, l2):
                v = src[rname]["mape_pct"]
                if v is not None:
                    all_vals.append(float(v))
    max_raw = max(all_vals) if all_vals else 10.0
    y_cap = 30.0 if max_raw > 30.0 else max(10.0, math.ceil((max_raw + 3.0) / 5.0) * 5.0)
    has_capped_main = any(
        (summary["per_ticker"][tk]["layer2_e2e"][mode_name]["by_ratio"][r]["mape_pct"] or 0.0) > y_cap
        for tk in tickers
        for r in RATIO_ORDER
    )

    # --- Grafik 1: Bar Chart MAPE per Rasio (BBCA Dev vs BMRI Uji) + Garis Ambang 5% & 2% ---
    fig, ax = plt.subplots(figsize=(9.8, 5.5), dpi=300)
    x_idx = list(range(len(RATIO_ORDER)))
    bar_w = 0.38
    tk_colors = {"bbca": "#1f5aa6", "bmri": "#d97706"}
    tk_labels = {
        "bbca": f"BBCA — Pengembangan (n={summary['per_ticker'].get('bbca', {}).get('n_runs', 5)} run)",
        "bmri": f"BMRI — Uji Lintas Bank (n={summary['per_ticker'].get('bmri', {}).get('n_runs', 5)} run)",
    }

    for t_i, tk in enumerate(tickers):
        offset = (t_i - (len(tickers) - 1) / 2.0) * bar_w
        l2_by_r = summary["per_ticker"][tk]["layer2_e2e"][mode_name]["by_ratio"]
        for r_i, rname in enumerate(RATIO_ORDER):
            br = l2_by_r[rname]
            _plot_capped_bar(
                ax,
                x_idx[r_i] + offset,
                br["mape_pct"],
                bar_w * 0.90,
                tk_colors.get(tk, "#475569"),
                y_cap,
                yerr=br.get("mape_run_std_pct"),
                label=tk_labels.get(tk, tk.upper()) if r_i == 0 else None,
                na_note="N/A",
            )

    ax.axhline(MAPE_TARGET_PCT, color="#c62828", linestyle="--", linewidth=1.6, label="Ambang Akurat (5,0%)")
    ax.axhline(MAPE_EXCELLENT_PCT, color="#15803d", linestyle=":", linewidth=1.3, label="Sangat Akurat (2,0%)")
    ax.set_xticks(x_idx)
    ax.set_xticklabels(RATIO_ORDER, fontsize=10.5, fontweight="bold")
    ax.set_ylim(0, y_cap * 1.18)
    ax.set_ylabel("MAPE (%) — Lebih Rendah Lebih Baik", fontsize=10)
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.set_axisbelow(True)

    handles1, labels1 = ax.get_legend_handles_labels()
    fig.suptitle(
        "Hasil Evaluasi Akurasi Rasio (MAPE 5× Run — Formula Baku SEOJK)",
        fontsize=12.5,
        fontweight="bold",
        y=0.975,
    )
    fig.legend(handles1, labels1, loc="upper center", bbox_to_anchor=(0.5, 0.918), ncol=2, fontsize=8.8, framealpha=0.95)

    foot_parts: list[str] = ["N/A = rasio tidak terhitung (insufficient_data, bukan 0%)."]
    if has_capped_main:
        foot_parts.append(f"*Batang berarsir melebihi batas skala {int(y_cap)}% (nilai asli tertulis di atas batang).")
    fig.text(0.5, 0.012, " ".join(foot_parts), ha="center", fontsize=8, color="#475569", style="italic")
    fig.tight_layout(rect=[0.0, 0.04, 1.0, 0.83])
    fig.savefig(mape_chart_path, format="png")
    plt.close(fig)

    # --- Grafik 2: Dekomposisi Error Lapis 1 (Formula GT) vs Lapis 2 (E2E 5x Run ± std) ---
    n_panels = max(1, len(tickers))
    fig2, axes = plt.subplots(1, n_panels, figsize=(6.6 * n_panels, 5.4), dpi=300, sharey=True)
    if n_panels == 1:
        axes = [axes]

    has_capped_stab = False
    for p_i, tk in enumerate(tickers):
        axp = axes[p_i]
        td = summary["per_ticker"][tk]
        l1_by_r = td["layer1_gt"][mode_name]["by_ratio"]
        l2_by_r = td["layer2_e2e"][mode_name]["by_ratio"]
        w = 0.40

        for r_i, rname in enumerate(RATIO_ORDER):
            v1 = l1_by_r[rname]["mape_pct"]
            v2 = l2_by_r[rname]["mape_pct"]
            s2 = l2_by_r[rname].get("mape_run_std_pct")
            if (v1 is not None and v1 > y_cap) or (v2 is not None and v2 > y_cap):
                has_capped_stab = True

            _plot_capped_bar(
                axp,
                x_idx[r_i] - w / 2 - 0.015,
                v1,
                w * 0.88,
                "#0f766e",
                y_cap,
                label="Lapis 1: Formula GT (0 token)" if (p_i == 0 and r_i == 0) else None,
            )
            _plot_capped_bar(
                axp,
                x_idx[r_i] + w / 2 + 0.015,
                v2,
                w * 0.88,
                "#2563eb" if tk == "bbca" else "#d97706",
                y_cap,
                yerr=s2,
                label="Lapis 2: E2E 5× Run (± std)" if (p_i == 0 and r_i == 0) else None,
                na_note="N/A",
            )

        axp.axhline(MAPE_TARGET_PCT, color="#c62828", linestyle="--", linewidth=1.4, label="Ambang 5,0%" if p_i == 0 else None)
        axp.set_xticks(x_idx)
        axp.set_xticklabels(RATIO_ORDER, fontsize=9.5, fontweight="bold")
        axp.set_ylim(0, y_cap * 1.18)
        role_s = "Pengembangan" if td["role"] == "pengembangan" else "Uji Lintas Bank"
        axp.set_title(f"{tk.upper()} ({role_s}, n={td['n_runs']} run)", fontsize=11, fontweight="bold", pad=8)
        axp.grid(axis="y", linestyle="--", alpha=0.35)
        axp.set_axisbelow(True)
        if p_i == 0:
            axp.set_ylabel("MAPE (%)", fontsize=10)

    # Legenda bersama rapi di atas
    from matplotlib.patches import Patch
    from matplotlib.lines import Line2D

    leg_handles = [
        Patch(facecolor="#0f766e", edgecolor="#1e293b", label="Lapis 1: Formula GT (0 token)"),
        Patch(facecolor="#2563eb", edgecolor="#1e293b", label="Lapis 2 E2E — BBCA (± std)"),
        Patch(facecolor="#d97706", edgecolor="#1e293b", label="Lapis 2 E2E — BMRI (± std)"),
        Line2D([0], [0], color="#c62828", linestyle="--", linewidth=1.5, label="Ambang Akurat (5,0%)"),
    ]
    fig2.legend(handles=leg_handles, loc="upper center", bbox_to_anchor=(0.5, 0.99), ncol=4, fontsize=8.6, framealpha=0.95)
    foot2 = "Selisih Lapis 2 − Lapis 1 mengisolasi error ekstraksi LLM dari error definisi formula."
    if has_capped_stab:
        foot2 += f" *Batang berarsir melebihi skala {int(y_cap)}%."
    fig2.text(0.5, 0.01, foot2, ha="center", fontsize=8, color="#475569", style="italic")
    fig2.tight_layout(rect=[0.0, 0.04, 1.0, 0.90])
    fig2.savefig(stability_chart_path, format="png")
    plt.close(fig2)

    return mape_chart_path, stability_chart_path


def generate_report_artifacts(
    *,
    runs_path: Path = RUNS_PATH,
    summary_path: Path = SUMMARY_JSON_PATH,
    table_csv_path: Path = TABLE_CSV_PATH,
    tables_md_path: Path = TABLES_MD_PATH,
    mape_chart_path: Path = CHART_MAPE_PATH,
    stability_chart_path: Path = CHART_STABILITY_PATH,
    gt_loader=None,
) -> dict[str, Any]:
    """Bangun seluruh artefak Bab 4.6 (JSON, CSV, MD, & 2 PNG 300 DPI) dari `ratio_runs.jsonl` (0 token)."""
    runs_map = load_runs_map(runs_path)
    if not runs_map:
        raise FileNotFoundError(f"Belum ada data run di {runs_path} -- jalankan --run terlebih dulu")
    summary, rows = build_ratio_eval_summary(runs_map, gt_loader=gt_loader)
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    write_table_csv(rows, table_csv_path)
    render_tables_markdown(summary, tables_md_path)
    p1, p2 = render_ratio_charts(
        summary,
        mape_chart_path=mape_chart_path,
        stability_chart_path=stability_chart_path,
    )
    summary["artifacts"] = {
        "summary_json": str(summary_path),
        "table_csv": str(table_csv_path),
        "tables_md": str(tables_md_path),
        "mape_chart": str(p1),
        "stability_chart": str(p2),
    }
    return summary


# ----------------------------------------------------------------- CLI


def _print_report_console(summary: dict[str, Any]) -> None:
    for code in summary["tickers"]:
        td = summary["per_ticker"][code]
        tel = td["telemetry"]
        l1 = td["layer1_gt"]["seojk_unified"]
        l2 = td["layer2_e2e"]["seojk_unified"]
        l2_fn9 = td["layer2_e2e"]["after_tax_nim_ending"]
        print(
            f"\n== {code.upper()} ({td['role']}) | n_runs={td['n_runs']} | "
            f"mean_time={tel['mean_seconds']} s | mean_tok={tel['mean_tokens']:,.0f} =="
        )
        print(f"  {'Rasio':<6} {'OK':>6} {'L1 GT':>8} {'L2 MAE':>9} {'L2 MAPE':>9} {'RunStd':>8}  Klasifikasi")
        for rname in RATIO_ORDER:
            br = l2["by_ratio"][rname]
            ok_s = f"{br['n_ok_total']}/{br['n_possible_total']}"
            l1_s = f"{br['layer1_gt_mape_pct']:.2f}%" if br["layer1_gt_mape_pct"] is not None else "N/A"
            mae_s = f"{br['mae_pp']:.3f}" if br["mae_pp"] is not None else "N/A"
            mape_s = f"{br['mape_pct']:.2f}%" if br["mape_pct"] is not None else "N/A"
            std_s = f"{br['mape_run_std_pct']:.2f}%" if br["mape_run_std_pct"] is not None else "N/A"
            print(f"  {rname:<6} {ok_s:>6} {l1_s:>8} {mae_s:>9} {mape_s:>9} {std_s:>8}  {br['classification']}")
        print(
            f"  Mode SEOJK Baku  : avg_MAPE={l2['avg_mape_pct']}% (L1={l1['avg_mape_pct']}%) | "
            f"Lolos <5%: {l2['ratios_passed_5pct']}/6"
        )
        print(
            f"  Sensitivitas fn9 : avg_MAPE={l2_fn9['avg_mape_pct']}% | "
            f"Lolos <5%: {l2_fn9['ratios_passed_5pct']}/6"
        )


def main(argv: list[str] | None = None) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser(description="Skenario 2 — Evaluasi Akurasi Rasio MAPE 5x Run (Minggu 19).")
    ap.add_argument("--run", action="store_true", help="Tahap 1: jalankan N run independen Extraction -> Analyst.")
    ap.add_argument("--report", action="store_true", help="Tahap 2: hitung ringkasan, tabel Bab 4, & 2 grafik PNG (0 token).")
    ap.add_argument("--ticker", choices=TICKERS, help="Emiten tunggal (`bbca` atau `bmri`).")
    ap.add_argument("--all", action="store_true", help="Jalankan kedua emiten (`bbca` lalu `bmri`).")
    ap.add_argument("--runs", type=int, default=5, help="Jumlah run independen per emiten (bawaan: 5).")
    ap.add_argument("--delay", type=float, default=0.5, help="Jeda detik antar kelompok ekstraksi (bawaan: 0.5).")
    ap.add_argument("--run-delay", type=float, default=2.0, help="Jeda detik antar run (bawaan: 2.0).")
    ap.add_argument("--force", action="store_true", help="Abaikan cache dan jalankan ulang seluruh run.")
    args = ap.parse_args(argv)

    if not args.run and not args.report:
        ap.error("Pilih minimal satu aksi: --run dan/atau --report")

    if args.run:
        if args.all:
            target_tickers = list(TICKERS)
        elif args.ticker:
            target_tickers = [args.ticker]
        else:
            ap.error("Saat memakai --run, tentukan --ticker bbca|bmri atau --all")
        print(f"== Tahap 1: Evaluasi Rasio Multi-Run ({', '.join(t.upper() for t in target_tickers)} x {args.runs} run) ==")
        execute_runs(
            target_tickers,
            n_runs=args.runs,
            delay_between_groups=args.delay,
            run_delay=args.run_delay,
            force=args.force,
        )

    if args.report:
        print("\n== Tahap 2: Ringkasan Statistik, Tabel Bab 4, & Grafik 300 DPI ==")
        summary = generate_report_artifacts()
        _print_report_console(summary)
        print(
            f"\nTersimpan -> {SUMMARY_JSON_PATH.name}, {TABLE_CSV_PATH.name}, "
            f"{TABLES_MD_PATH.name}, {CHART_MAPE_PATH.name}, {CHART_STABILITY_PATH.name}"
        )


if __name__ == "__main__":
    main()
