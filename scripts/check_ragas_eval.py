"""
Langkah 2 Minggu 17-18 -- pemeriksaan otomatis offline skrip evaluasi RAGAS (`eval/ragas_eval.py`).
docs/PANDUAN_MINGGU17-18.md, Langkah 2.

Jalankan:
  python scripts/check_ragas_eval.py --offline
"""

import argparse
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from eval import ragas_eval as reval


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def check_a_dataset_integrity() -> list[dict]:
    items, sha = reval.load_ragas_dataset()
    _assert(len(items) == 30, f"Dataset harus 30 pasang, ditemukan {len(items)}")
    tickers = Counter(it["ticker"] for it in items)
    types = Counter(it["type"] for it in items)
    _assert(tickers["bbca"] == 20 and tickers["bmri"] == 10, f"Komposisi bank salah: {tickers}")
    _assert(
        types == {"faktual": 12, "multi_hop": 8, "komparatif": 6, "kontekstual": 4},
        f"Komposisi tipe pertanyaan salah: {types}",
    )
    _assert(len(sha) == 64, "SHA-256 tidak valid")
    return items


def check_b_retrieval_isolation(items: list[dict]) -> None:
    bbca_q = next(it for it in items if it["ticker"] == "bbca" and it["type"] == "faktual")
    bmri_q = next(it for it in items if it["ticker"] == "bmri" and it["type"] == "faktual")

    c1, p1 = reval.retrieve_contexts_for_qa(bbca_q["question"], "bbca", [int(bbca_q["year"])])
    c2, p2 = reval.retrieve_contexts_for_qa(bmri_q["question"], "bmri", [int(bmri_q["year"])])

    _assert(len(c1) >= 3 and len(c2) >= 3, "Retrieval konteks terlalu sedikit")
    _assert(all("ticker=bbca" in c for c in c1), "Kontaminasi bank lain pada query BBCA!")
    _assert(all("ticker=bmri" in c for c in c2), "Kontaminasi bank lain pada query BMRI!")
    _assert(len(p1) > 0 and len(p2) > 0, "Nomor halaman tidak terekam pada contexts")


def check_c_checkpoint_resume() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        runs_p = Path(tmpdir) / "runs.jsonl"
        scores_p = Path(tmpdir) / "scores.csv"

        reval.save_runs_map({"qa01": {"id": "qa01", "answer": "Rp 54.851 miliar"}}, runs_p)
        loaded_runs = reval.load_runs_map(runs_p)
        _assert("qa01" in loaded_runs and loaded_runs["qa01"]["answer"] == "Rp 54.851 miliar", "Resume runs.jsonl gagal")

        reval.save_scores_map(
            {
                "qa01": {
                    "id": "qa01",
                    "ticker": "bbca",
                    "years": "2024",
                    "type": "faktual",
                    "question": "q1",
                    "answer": "a1",
                    "reference": "r1",
                    "ref_page": "20",
                    "retrieved_pages": "20",
                    "ref_page_hit": "True",
                    "n_contexts": 5,
                    "faithfulness": 0.95,
                    "answer_relevancy": float("nan"),
                    "context_precision": 0.85,
                    "context_recall": 0.90,
                    "system_seconds": 3.2,
                    "system_tokens": 2100,
                    "judge_model": "gemini-2.5-flash",
                    "judge_embed_model": "models/gemini-embedding-001",
                }
            },
            scores_p,
        )
        loaded_scores = reval.load_scores_map(scores_p)
        _assert(reval._has_nan_score(loaded_scores["qa01"]), "Detektor NaN gagal mendeteksi NaN pada CSV")


def check_d_summary_and_charts() -> None:
    synth_rows = [
        {
            "id": "qa01", "ticker": "bbca", "type": "faktual", "question": "q1", "ref_page_hit": "True",
            "faithfulness": 0.92, "answer_relevancy": 0.88, "context_precision": 0.85, "context_recall": 0.90,
            "judge_model": "gemini-2.5-flash", "judge_embed_model": "models/gemini-embedding-001",
        },
        {
            "id": "qa02", "ticker": "bbca", "type": "multi_hop", "question": "q2", "ref_page_hit": "True",
            "faithfulness": 0.86, "answer_relevancy": 0.84, "context_precision": 0.80, "context_recall": 0.85,
            "judge_model": "gemini-2.5-flash", "judge_embed_model": "models/gemini-embedding-001",
        },
        {
            "id": "qa03", "ticker": "bmri", "type": "komparatif", "question": "q3", "ref_page_hit": "True",
            "faithfulness": 0.88, "answer_relevancy": 0.82, "context_precision": 0.78, "context_recall": 0.84,
            "judge_model": "gemini-2.5-flash", "judge_embed_model": "models/gemini-embedding-001",
        },
        {
            "id": "qa04", "ticker": "bmri", "type": "kontekstual", "question": "q4", "ref_page_hit": "False",
            "faithfulness": 0.75, "answer_relevancy": 0.79, "context_precision": 0.72, "context_recall": 0.70,
            "judge_model": "gemini-2.5-flash", "judge_embed_model": "models/gemini-embedding-001",
        },
    ]
    summary = reval.build_ragas_summary(synth_rows, dataset_sha256="demo_sha")
    _assert(summary["n_questions"] == 4, "Jumlah sampel ringkasan salah")
    _assert("bbca" in summary["by_ticker"] and "bmri" in summary["by_ticker"], "Breakdown ticker hilang")
    _assert(len(summary["by_type"]) == 4, "Breakdown 4 tipe pertanyaan hilang")
    _assert(summary["lowest_scoring"][0]["id"] == "qa04", "Urutan lowest_scoring salah")

    with tempfile.TemporaryDirectory() as tmpdir:
        p1, p2 = reval.render_ragas_charts(
            summary,
            main_chart_path=Path(tmpdir) / "main.png",
            breakdown_chart_path=Path(tmpdir) / "breakdown.png",
        )
        for p in (p1, p2):
            _assert(p.exists() and p.stat().st_size > 10_000, f"Grafik {p.name} tidak valid")
            _assert(p.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n", f"{p.name} bukan PNG valid")


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Pemeriksaan offline evaluator RAGAS (Minggu 17-18).")
    ap.add_argument("--offline", action="store_true")
    ap.parse_args()

    t0 = time.perf_counter()
    print("== Pemeriksaan offline Evaluator RAGAS (Minggu 17-18) ==")
    items = check_a_dataset_integrity()
    print("  OK    A. Integritas dataset 30 Q&A (20 BBCA + 10 BMRI; 12/8/6/4)")
    check_b_retrieval_isolation(items)
    print("  OK    B. Hybrid retrieval nyata & isolasi bank 0 kontaminasi")
    check_c_checkpoint_resume()
    print("  OK    C. Checkpoint resumable (ragas_runs.jsonl & ragas_scores.csv + detektor NaN)")
    check_d_summary_and_charts()
    print("  OK    D. Agregasi summary JSON & 2 grafik PNG 300 DPI siap Bab 4")
    print(f"\nSelesai dalam {time.perf_counter() - t0:.2f} s")
    print("HASIL: LULUS")


if __name__ == "__main__":
    main()

