"""
Langkah 2 Minggu 16 -- pemeriksaan otomatis & uji negatif Baseline Single-Agent (16.1-16.2).
docs/PANDUAN_MINGGU16.md, Langkah 2.

Jalankan:
  python scripts/check_baseline.py --offline    # cepat (< 1 s), 0 token LLM, + 3 uji negatif
  python scripts/check_baseline.py --live       # offline + uji live BBCA 2025 (setara Minggu 15)
"""

import argparse
import csv
import json
import re
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from langchain_core.messages import AIMessage
from langchain_core.tools import tool

from src import config
from src.agents.tools import ALL_AGENT_TOOLS
from src.baseline import single_agent as sa


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


@tool
def search_annual_report(query: str, ticker: str, year: int, k: int = 5) -> str:
    """Mock retrieval untuk pengujian offline."""
    return f"[CHUNK 1 | id={ticker}_{year}_c1 | hal=[594] | unit=million_idr] CAR bank 29,76%."


@tool
def python_calculator(expression: str) -> str:
    """Mock kalkulator untuk pengujian offline."""
    return "29.7600"


@tool
def search_market_news(query: str, include_domains: list[str] | None = None, max_results: int = 5) -> str:
    """Mock Tavily untuk pengujian offline."""
    return "[1] Berita OJK (ojk.go.id | 2025-11-01)\nURL: https://www.ojk.go.id/surveillance-2025.pdf"


_MOCK_TOOLS = [search_annual_report, python_calculator, search_market_news]


class _ScriptedToolLLM:
    """Mock LLM dengan respons terprogram untuk uji loop ReAct, recovery 400, dan batas max_steps."""

    def __init__(self, responses: list[Any], *, fail_first_tool_use: bool = False):
        self.responses = list(responses)
        self.fail_first_tool_use = fail_first_tool_use
        self.calls = 0
        self.failed_once = False

    def bind_tools(self, tools):
        return self

    def invoke(self, messages):
        self.calls += 1
        if self.fail_first_tool_use and not self.failed_once:
            self.failed_once = True
            raise RuntimeError("Error code: 400 - {'error': {'code': 'tool_use_failed', 'failed_generation': 'cari'}}")
        idx = min(self.calls - 1 - (1 if self.failed_once else 0), len(self.responses) - 1)
        return self.responses[max(0, idx)]


def check_a_parity_and_no_leakage() -> None:
    names = [t.name for t in ALL_AGENT_TOOLS]
    _assert(
        names == ["search_annual_report", "python_calculator", "search_market_news"],
        f"Daftar ALL_AGENT_TOOLS tidak sesuai: {names}",
    )
    src_text = (ROOT / "src" / "baseline" / "single_agent.py").read_text(encoding="utf-8")
    leak_pat = re.compile(
        r"\b(bbca|bmri|bbri|tlkm|bank central asia|bank mandiri|bca\.co\.id|bankmandiri\.co\.id|catatan\s+51f?)\b",
        re.IGNORECASE,
    )
    leaks = leak_pat.findall(src_text)
    _assert(not leaks, f"Kebocoran nama emiten/Catatan di src/baseline/single_agent.py: {leaks}")


def check_b_loop_and_timing_csv() -> None:
    final_md = (
        "## 1. Ringkasan Eksekutif\nCAR sangat kuat 29,76% (hal. 594).\n\n"
        "## 2. Rasio Keuangan & Interpretasi\nCAR sebesar 29,76% (hal. 594) di atas batas OJK 8%.\n\n"
        "## 3. Tren Antar Tahun\nData hanya 1 tahun.\n\n"
        "## 4. Konteks Pasar & Regulasi\n[OJK](https://www.ojk.go.id/surveillance-2025.pdf).\n\n"
        "## 5. Kesimpulan\nBukan rekomendasi beli atau jual saham."
    )
    llm = _ScriptedToolLLM(
        [
            AIMessage(
                content="",
                tool_calls=[
                    {"name": "search_annual_report", "args": {"query": "KPMM", "ticker": "salah", "year": 2025}, "id": "tc1"},
                    {"name": "python_calculator", "args": {"expression": "(268244808/901270630)*100"}, "id": "tc2"},
                ],
                usage_metadata={"input_tokens": 300, "output_tokens": 80, "total_tokens": 380},
            ),
            AIMessage(
                content=final_md,
                usage_metadata={"input_tokens": 450, "output_tokens": 150, "total_tokens": 600},
            ),
        ]
    )
    with tempfile.TemporaryDirectory() as tmpdir:
        csv_p = Path(tmpdir) / "timing.csv"
        res = sa.run_single_agent(
            query="Analisis CAR 2025",
            ticker="demo",
            year=2025,
            sector="bank",
            company="PT Bank Contoh Tbk",
            log_timing=True,
            timing_csv=csv_p,
            llm=llm,
            tools=_MOCK_TOOLS,
        )
        _assert(res["status"] == "ok", f"Status salah: {res['status']}")
        _assert(res["tool_trace"][0]["args"]["ticker"] == "demo", "Pagar ticker R9 tidak mengunci ticker tool!")
        _assert(res["timing_summary"]["llm_calls"] == 2 and res["timing_summary"]["tool_calls"] == 2, f"Stats salah: {res['timing_summary']}")
        _assert(res["timing_summary"]["total_tokens"] == 980, f"Total token salah: {res['timing_summary']}")
        _assert(res["metrics_auto"]["all_sections_present"], f"5 bagian tidak terdeteksi: {res['metrics_auto']}")
        _assert(res["metrics_auto"]["page_citation_count"] >= 2, "Sitasi hal. tidak terhitung")
        _assert(res["metrics_auto"]["unique_url_count"] == 1, "URL tidak terhitung")

        with csv_p.open("r", encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        _assert(len(rows) == 2, f"Harusnya 2 baris (single_agent + TOTAL_WALL), dapat {len(rows)}")
        _assert(all(r["architecture"] == "single_agent" for r in rows), "Kolom architecture harus 'single_agent'")
        _assert({r["node"] for r in rows} == {"single_agent", "TOTAL_WALL"}, "Nama node CSV salah")


def check_c_negative_tests() -> None:
    # Negatif 1: ticker kosong ditolak (R9)
    rejected = False
    try:
        sa.run_single_agent(query="Tes", ticker="", year=2025, log_timing=False)
    except ValueError:
        rejected = True
    _assert(rejected, "Negatif 1: ticker kosong harus ditolak ValueError")
    print("  OK    negatif 1: ticker kosong -> ditolak ValueError (pagar R9)")

    # Negatif 2: simulasi error 400 tool_use_failed -> pulih lewat invoke_with_tool_recovery (15.2b)
    llm_rec = _ScriptedToolLLM(
        [AIMessage(content="## 1. Ringkasan Eksekutif\nPulih setelah koreksi (hal. 16).", usage_metadata={"input_tokens": 100, "output_tokens": 50, "total_tokens": 150})],
        fail_first_tool_use=True,
    )
    r2 = sa.run_single_agent(
        query="Uji recovery tool_use_failed",
        ticker="demo",
        year=2025,
        sector="bank",
        log_timing=False,
        llm=llm_rec,
        tools=_MOCK_TOOLS,
    )
    _assert(r2["timing_summary"]["tool_error_retries"] == 1 and "Pulih" in r2["report"], f"Negatif 2 gagal pulih: {r2}")
    print("  OK    negatif 2: error 400 tool_use_failed -> pulih lewat pesan korektif (15.2b)")

    # Negatif 3: loop tool tak henti berhenti bersih di max_steps lalu menyusun laporan penutup
    loop_call = AIMessage(
        content="",
        tool_calls=[{"name": "python_calculator", "args": {"expression": "1+1"}, "id": "loop_tc"}],
        usage_metadata={"input_tokens": 50, "output_tokens": 20, "total_tokens": 70},
    )
    wrap_ans = AIMessage(
        content="## 1. Ringkasan Eksekutif\nBatas langkah tercapai.",
        usage_metadata={"input_tokens": 60, "output_tokens": 30, "total_tokens": 90},
    )
    llm_loop = _ScriptedToolLLM([loop_call, loop_call, wrap_ans])
    r3 = sa.run_single_agent(
        query="Uji max_steps",
        ticker="demo",
        year=2025,
        sector="bank",
        max_steps=2,
        log_timing=False,
        llm=llm_loop,
        tools=_MOCK_TOOLS,
    )
    _assert(r3["hit_max_steps"] is True and r3["status"] == "max_steps_reached", f"Negatif 3 salah status: {r3}")
    _assert(bool(r3["report"]), "Negatif 3 harus tetap menghasilkan laporan penutup")
    print("  OK    negatif 3: loop tool tak henti -> berhenti aman di max_steps dengan laporan penutup")


def run_live(ticker: str = "bbca", year: int = 2025) -> dict[str, Any]:
    print(f"\n== D. Uji live Baseline Single-Agent ({ticker.upper()} {year} — query identik Minggu 15) ==")
    q = (
        f"Analisis kinerja keuangan, 6 rasio prudensial OJK, serta konteks pasar dan regulasi "
        f"terkini untuk {ticker.upper()} tahun {year}."
    )
    res = sa.run_single_agent(
        query=q,
        ticker=ticker,
        year=year,
        max_steps=12,
        log_timing=True,
    )
    out_md = config.RESULTS / f"baseline_report_{ticker}_{year}.md"
    out_md.write_text(res["report"], encoding="utf-8")

    ts = res["timing_summary"]
    am = res["metrics_auto"]
    _assert(bool(res["report"]) and len(res["report"]) >= 500, "Laporan live baseline terlalu pendek/kosong")
    _assert(ts["tool_calls"] >= 1, "Baseline seharusnya memanggil minimal 1 tool")

    summary = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "provider": config.get_llm_provider(),
        "model": config.GROQ_MODEL,
        "reasoning_effort": config.REASONING_EFFORT,
        "ticker": ticker,
        "year": year,
        "baseline_report_path": str(out_md.relative_to(ROOT)).replace("\\", "/"),
        "hit_max_steps": res["hit_max_steps"],
        "retrieved_chunks_count": len(res["retrieved_chunks"]),
        "tool_trace": res["tool_trace"],
        "metrics_auto": am,
        "timing_summary": ts,
    }
    out_json = config.RESULTS / "check_baseline.json"
    out_json.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    print(
        f"  OK    Single-Agent {ticker.upper()} {year}: status={ts['overall_status']} | "
        f"wall={ts['wall_seconds']} s | llm={ts['llm_calls']} | tools={ts['tool_calls']} | "
        f"tokens={ts['total_tokens']} | 5_bagian={am['all_sections_present']} | "
        f"rasio={am['ratios_reported_count']}/{am['ratios_expected_per_year']} | "
        f"sitasi_hal={am['page_citation_count']} | url={am['unique_url_count']} -> {out_md.name}"
    )
    print(f"  Tersimpan -> {out_json.relative_to(ROOT)} & results\\timing.csv")
    return summary


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser(description="Pemeriksaan otomatis Baseline Single-Agent (Minggu 16).")
    ap.add_argument("--offline", action="store_true", help="Jalankan pemeriksaan offline + 3 uji negatif.")
    ap.add_argument("--live", action="store_true", help="Jalankan offline + uji live BBCA 2025.")
    ap.add_argument("--ticker", default="bbca", help="Ticker untuk uji live (bawaan: bbca).")
    ap.add_argument("--year", type=int, default=2025, help="Tahun untuk uji live (bawaan: 2025).")
    args = ap.parse_args()
    if not args.offline and not args.live:
        args.offline = True

    t0 = time.perf_counter()
    print("== Pemeriksaan offline Baseline Single-Agent ==")
    check_a_parity_and_no_leakage()
    print("  OK    A. Kesetaraan 3 tool (ALL_AGENT_TOOLS) & audit bebas emiten (16.1, R10)")
    check_b_loop_and_timing_csv()
    print("  OK    B. Loop ReAct, pagar ticker R9, & logging timing.csv architecture='single_agent' (16.2)")

    print("\n== C. Uji negatif (3 kasus — HARUS tepat) ==")
    check_c_negative_tests()

    if args.live:
        run_live(ticker=args.ticker, year=args.year)

    print(f"\nSelesai dalam {time.perf_counter() - t0:.2f} s")
    print("HASIL: LULUS")


if __name__ == "__main__":
    main()
