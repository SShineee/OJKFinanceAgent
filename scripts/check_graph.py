"""
Langkah 3 Minggu 15 -- pemeriksaan otomatis & uji negatif Orkestrator LangGraph (tugas 15.1-15.6).
docs/PANDUAN_MINGGU15.md, Langkah 3.

Jalankan:
  python scripts/check_graph.py --offline    # cepat (< 2 s), 0 token LLM, 0 kuota Tavily, + 5 uji negatif
  python scripts/check_graph.py --live       # offline + ekspor diagram PNG + uji E2E penuh BBCA 2025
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
from langgraph.errors import GraphRecursionError

from src import config
from src.agents import graph as ag
from src.agents.analyst import analyze_ratios
from src.agents.reporting import generate_report
from src.agents.state import AgentState
from src.agents.tools import ALL_AGENT_TOOLS, invoke_with_tool_recovery, is_tool_use_failed_error


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def _mock_extracted_ok() -> dict[int, dict[str, Any]]:
    return {
        2024: {
            "total_assets": {"status": "ok", "value_million_idr": 1_000_000_000.0, "basis": "consolidated", "source_pages": [14]},
            "total_assets_bank": {"status": "ok", "value_million_idr": 960_000_000.0, "basis": "bank_only", "source_pages": [410]},
            "tier1_capital_bank": {"status": "ok", "value_million_idr": 210_000_000.0, "basis": "bank_only", "source_pages": [510]},
            "earning_assets": {"status": "ok", "value_million_idr": 850_000_000.0, "basis": "consolidated", "source_pages": [14]},
        },
        2025: {
            "total_assets": {"status": "ok", "value_million_idr": 1_100_000_000.0, "basis": "consolidated", "source_pages": [16]},
            "total_assets_bank": {"status": "ok", "value_million_idr": 1_050_000_000.0, "basis": "bank_only", "source_pages": [420]},
            "net_interest_income": {"status": "ok", "value_million_idr": 60_000_000.0, "basis": "consolidated", "source_pages": [17]},
            "net_interest_income_bank": {"status": "ok", "value_million_idr": 55_000_000.0, "basis": "bank_only", "source_pages": [422]},
            "net_income": {"status": "ok", "value_million_idr": 42_000_000.0, "basis": "consolidated", "source_pages": [17]},
            "profit_before_tax_bank": {"status": "ok", "value_million_idr": 50_000_000.0, "basis": "bank_only", "source_pages": [422]},
            "net_income_bank": {"status": "ok", "value_million_idr": 40_000_000.0, "basis": "bank_only", "source_pages": [422]},
            "tier1_capital_bank": {"status": "ok", "value_million_idr": 230_000_000.0, "basis": "bank_only", "source_pages": [520]},
            "total_capital_bank": {"status": "ok", "value_million_idr": 240_000_000.0, "basis": "bank_only", "source_pages": [520]},
            "rwa_bank": {"status": "ok", "value_million_idr": 900_000_000.0, "basis": "bank_only", "source_pages": [520]},
            "gross_loans_bank": {"status": "ok", "value_million_idr": 720_000_000.0, "basis": "bank_only", "source_pages": [420]},
            "deposits_bank": {"status": "ok", "value_million_idr": 880_000_000.0, "basis": "bank_only", "source_pages": [421]},
            "npl_amount_bank": {"status": "ok", "value_million_idr": 12_000_000.0, "basis": "bank_only", "source_pages": [518]},
            "earning_assets": {"status": "ok", "value_million_idr": 920_000_000.0, "basis": "consolidated", "source_pages": [16]},
        },
    }


def _mock_market_items() -> list[dict[str, Any]]:
    return [
        {
            "title": "Pertumbuhan Kredit Perbankan Nasional Terjaga",
            "url": "https://www.kontan.co.id/news/kredit-perbankan-2025",
            "source_domain": "kontan.co.id",
            "published_date": "2025-11-20",
            "category": "kinerja_emiten",
            "sentiment": "positif",
            "summary": "Kredit tumbuh sehat dengan rasio NPL terjaga rendah.",
            "relevance_score": 0.82,
        }
    ]


def _make_offline_nodes(
    *,
    ext_delay: float = 0.0,
    mkt_delay: float = 0.0,
    fail_attempts: int = 0,
    counters: dict[str, int],
):
    def _ext(state: AgentState) -> dict[str, Any]:
        counters["extraction"] = counters.get("extraction", 0) + 1
        if ext_delay > 0:
            time.sleep(ext_delay)
        if counters["extraction"] <= fail_attempts:
            return {
                "sector": "bank",
                "extracted_data": {},
                "retrieved_chunks": [],
                "extraction_errors": [f"simulasi gagal percobaan #{counters['extraction']}"],
                "extraction_stats": {"llm_calls": 1, "total_tokens": 100, "seconds": ext_delay},
                "messages": [AIMessage(content="Simulasi ekstraksi gagal")],
            }
        return {
            "sector": "bank",
            "extracted_data": _mock_extracted_ok(),
            "retrieved_chunks": [{"chunk_id": "demo_c1", "pages": [16], "text": "Laba bersih meningkat."}],
            "extraction_errors": [],
            "extraction_stats": {"llm_calls": 2, "total_tokens": 900, "seconds": ext_delay},
            "messages": [AIMessage(content="Simulasi ekstraksi sukses")],
        }

    def _ana(state: AgentState) -> dict[str, Any]:
        counters["analyst"] = counters.get("analyst", 0) + 1
        res = analyze_ratios(
            extracted_data=state["extracted_data"],
            sector=state.get("sector", "bank"),
            years=[2025],
            ticker=state.get("ticker", "demo"),
            use_llm_summary=False,
        )
        return {"ratios": res, "messages": [AIMessage(content="Simulasi analisis rasio selesai")]}

    def _mkt(state: AgentState) -> dict[str, Any]:
        counters["market"] = counters.get("market", 0) + 1
        if mkt_delay > 0:
            time.sleep(mkt_delay)
        return {
            "market_context": _mock_market_items(),
            "market_errors": [],
            "market_stats": {"llm_calls": 1, "total_tokens": 350, "seconds": mkt_delay},
            "messages": [AIMessage(content="Simulasi observasi pasar selesai")],
        }

    def _rep(state: AgentState) -> dict[str, Any]:
        counters["reporting"] = counters.get("reporting", 0) + 1
        res = generate_report(
            ticker=state.get("ticker", "demo"),
            sector=state.get("sector", "bank"),
            company="PT Bank Contoh Tbk",
            query=state.get("query", ""),
            years=state.get("year") or [2025],
            extracted_data=state.get("extracted_data"),
            ratios=state.get("ratios"),
            market_context=state.get("market_context"),
            market_errors=state.get("market_errors"),
            extraction_errors=state.get("extraction_errors"),
            retrieved_chunks=state.get("retrieved_chunks"),
            use_llm=False,
        )
        return {
            "report": res["report"],
            "telegram_summary": res["telegram_summary"],
            "report_audit": res["report_audit"],
            "report_stats": res["report_stats"],
            "messages": [AIMessage(content="Simulasi laporan selesai")],
        }

    return _ext, _ana, _mkt, _rep


def check_a_parallel_and_single_fanin() -> None:
    counters: dict[str, int] = {}
    ext, ana, mkt, rep = _make_offline_nodes(ext_delay=0.18, mkt_delay=0.18, counters=counters)
    g = ag.build_graph(
        extraction_fn=ext,
        analyst_fn=ana,
        market_fn=mkt,
        reporting_fn=rep,
        parallel_market=True,
    )
    res = ag.run_analysis(
        query="Analisis rasio 2025",
        ticker="demo",
        year=2025,
        log_timing=False,
        compiled_graph=g,
    )
    ts = res["timing_summary"]
    _assert(counters.get("extraction") == 1, f"extraction harus 1x, dapat {counters}")
    _assert(counters.get("analyst") == 1, f"analyst harus 1x, dapat {counters}")
    _assert(counters.get("market") == 1, f"market harus 1x, dapat {counters}")
    _assert(counters.get("reporting") == 1, f"reporting (defer=True) harus tepat 1x, dapat {counters}")
    _assert(ts["wall_seconds"] < 0.34, f"Eksekusi tidak paralel! wall={ts['wall_seconds']} s (sum={ts['sum_node_seconds']} s)")
    _assert(ts["parallel_saved_seconds"] >= 0.08, f"Penghematan paralel terlalu kecil: {ts}")
    _assert(res["report_audit"]["passed"], f"Audit laporan paralel gagal: {res['report_audit']}")
    _assert(bool(res.get("telegram_summary")), "telegram_summary kosong")


def check_b_timing_csv_and_stage_callback() -> None:
    counters: dict[str, int] = {}
    stages: list[tuple[str, str]] = []
    ext, ana, mkt, rep = _make_offline_nodes(counters=counters)

    def _on_stage(node: str, event: str, detail: str) -> None:
        stages.append((node, event))

    g = ag.build_graph(
        extraction_fn=ext,
        analyst_fn=ana,
        market_fn=mkt,
        reporting_fn=rep,
        on_stage=_on_stage,
        parallel_market=True,
    )
    with tempfile.TemporaryDirectory() as tmpdir:
        csv_p = Path(tmpdir) / "timing.csv"
        res = ag.run_analysis(
            query="Cek timing CSV dan callback",
            ticker="demo",
            year=2025,
            log_timing=True,
            timing_csv=csv_p,
            compiled_graph=g,
        )
        _assert(csv_p.exists(), "timing.csv tidak terbentuk")
        with csv_p.open("r", encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        nodes_logged = {r["node"] for r in rows}
        expected = {"extraction", "analyst", "market", "reporting", "TOTAL_WALL"}
        _assert(expected.issubset(nodes_logged), f"Node kurang di timing.csv: {nodes_logged}")
        _assert(all(r["architecture"] == "multi_agent" for r in rows), "Kolom architecture salah")
        _assert(all(r["run_id"] == res["run_id"] for r in rows), "run_id tidak konsisten di CSV")
        total_row = [r for r in rows if r["node"] == "TOTAL_WALL"][0]
        _assert(int(total_row["total_tokens"]) == 1250, f"Total token salah: {total_row['total_tokens']}")

    done_nodes = {n for n, ev in stages if ev == "done"}
    _assert(done_nodes == {"extraction", "analyst", "market", "reporting"}, f"Callback on_stage tidak lengkap: {stages}")


def check_c_mermaid_and_no_leakage() -> None:
    g = ag.build_graph()
    with tempfile.TemporaryDirectory() as tmpdir:
        info = ag.export_graph_diagram(
            g,
            mmd_path=Path(tmpdir) / "graph.mmd",
            png_path=Path(tmpdir) / "graph.png",
            render_png=False,
        )
        mmd_txt = Path(info["mmd_path"]).read_text(encoding="utf-8")
        for node in ("extraction", "analyst", "market", "reporting"):
            _assert(node in mmd_txt, f"Node '{node}' tidak ditemukan pada Mermaid graph")
        _assert("__start__" in mmd_txt and "__end__" in mmd_txt, "Node START/END hilang dari Mermaid")

    # Audit bebas kebocoran nama emiten / Catatan di src/agents/graph.py (R10)
    src_text = (ROOT / "src" / "agents" / "graph.py").read_text(encoding="utf-8")
    leak_pat = re.compile(
        r"\b(bbca|bmri|bbri|tlkm|bank central asia|bank mandiri|bca\.co\.id|bankmandiri\.co\.id|catatan\s+51f?)\b",
        re.IGNORECASE,
    )
    leaks = leak_pat.findall(src_text)
    _assert(not leaks, f"Kebocoran nama emiten/Catatan di src/agents/graph.py: {leaks}")


def check_d_negative_tests() -> None:
    # Negatif 1: Ekstraksi gagal 1x lalu berhasil pada retry (15.2)
    c1: dict[str, int] = {}
    ext1, ana1, mkt1, rep1 = _make_offline_nodes(fail_attempts=1, counters=c1)
    g1 = ag.build_graph(
        extraction_fn=ext1, analyst_fn=ana1, market_fn=mkt1, reporting_fn=rep1, max_extraction_retries=1
    )
    r1 = ag.run_analysis(query="Uji retry berhasil", ticker="demo", year=2025, log_timing=False, compiled_graph=g1)
    _assert(c1["extraction"] == 2 and c1["analyst"] == 1 and c1["reporting"] == 1, f"Negatif 1 salah hitung: {c1}")
    _assert(r1["extraction_retries"] == 1 and r1["report_audit"]["passed"], "Negatif 1 gagal status akhir")
    print("  OK    negatif 1: ekstraksi gagal 1x -> retry 1x sukses -> analyst & reporting tetap jalan")

    # Negatif 2: Ekstraksi gagal permanen -> retry 1x lalu skip analyst & lapor jujur (15.2)
    c2: dict[str, int] = {}
    ext2, ana2, mkt2, rep2 = _make_offline_nodes(fail_attempts=5, counters=c2)
    g2 = ag.build_graph(
        extraction_fn=ext2, analyst_fn=ana2, market_fn=mkt2, reporting_fn=rep2, max_extraction_retries=1
    )
    r2 = ag.run_analysis(query="Uji gagal permanen", ticker="demo", year=2025, log_timing=False, compiled_graph=g2)
    _assert(c2["extraction"] == 2, f"Negatif 2: extraction harus 2x (1 + 1 retry), dapat {c2}")
    _assert(c2.get("analyst", 0) == 0, f"Negatif 2: analyst HARUS dilewati (0x), dapat {c2}")
    _assert(c2["reporting"] == 1, f"Negatif 2: reporting harus tetap 1x, dapat {c2}")
    _assert(r2["report_audit"]["is_failure_report"] is True and r2["report_audit"]["passed"], "Negatif 2: laporan kegagalan tidak valid")
    print("  OK    negatif 2: ekstraksi gagal permanen -> retry 1x, analyst dilewati (0x), laporan jujur")

    # Negatif 3: Simulasi error Groq 400 tool_use_failed -> pesan korektif menyebut nama tool Inggris (15.2b)
    seen_calls: list[list[Any]] = []

    class _FakeToolLLM:
        def invoke(self, msgs):
            seen_calls.append(list(msgs))
            if len(seen_calls) == 1:
                raise RuntimeError("Error code: 400 - {'error': {'code': 'tool_use_failed', 'failed_generation': 'hitungan'}}")
            return AIMessage(content="Berhasil memanggil python_calculator")

    _assert(is_tool_use_failed_error(RuntimeError("400 tool_use_failed")), "Detektor tool_use_failed meleset")
    resp, n_ret = invoke_with_tool_recovery(
        _FakeToolLLM(),
        [AIMessage(content="awal")],
        valid_tool_names=[t.name for t in ALL_AGENT_TOOLS],
        max_retries=1,
    )
    _assert(n_ret == 1 and "Berhasil" in resp.content, f"Negatif 3 gagal pulih: n_ret={n_ret}")
    corr_text = str(seen_calls[1][-1].content)
    for tname in ("search_annual_report", "python_calculator", "search_market_news"):
        _assert(tname in corr_text, f"Pesan korektif tidak menyebut tool '{tname}'")
    print("  OK    negatif 3: error 400 tool_use_failed -> retry dengan pesan korektif nama tool Inggris")

    # Negatif 4: Pagar recursion_limit menghentikan loop (15.3)
    c4: dict[str, int] = {}
    ext4, ana4, mkt4, rep4 = _make_offline_nodes(fail_attempts=10, counters=c4)
    g4 = ag.build_graph(
        extraction_fn=ext4, analyst_fn=ana4, market_fn=mkt4, reporting_fn=rep4, max_extraction_retries=5
    )
    hit_limit = False
    try:
        ag.run_analysis(
            query="Uji recursion limit",
            ticker="demo",
            year=2025,
            recursion_limit=2,
            log_timing=False,
            compiled_graph=g4,
        )
    except GraphRecursionError:
        hit_limit = True
    _assert(hit_limit, "Negatif 4: recursion_limit=2 seharusnya melempar GraphRecursionError")
    print("  OK    negatif 4: recursion_limit=2 -> melempar GraphRecursionError (anti infinite loop)")

    # Negatif 5: ticker kosong ditolak (pagar isolasi R9)
    rejected = False
    try:
        ag.run_analysis(query="Tes tanpa ticker", ticker="", year=2025, log_timing=False)
    except ValueError:
        rejected = True
    _assert(rejected, "Negatif 5: ticker kosong seharusnya ditolak ValueError")
    print("  OK    negatif 5: ticker kosong -> ditolak ValueError (pagar isolasi R9)")


def run_live(ticker: str = "bbca", year: int = 2025) -> dict[str, Any]:
    print(f"\n== E. Ekspor diagram PNG (15.5) & uji live E2E penuh ({ticker.upper()} {year}, 15.6) ==")
    diagram = ag.export_graph_diagram(render_png=True)
    _assert(diagram["png_ok"], f"Ekspor PNG gagal: {diagram['error']}")
    print(
        f"  OK    Diagram graph ter-ekspor -> {Path(diagram['png_path']).name} "
        f"({diagram['png_bytes']:,} B) & {Path(diagram['mmd_path']).name}"
    )

    q = (
        f"Analisis kinerja keuangan, 6 rasio prudensial OJK, serta konteks pasar dan regulasi "
        f"terkini untuk {ticker.upper()} tahun {year}."
    )
    stage_log: list[str] = []

    def _stage_cb(node: str, event: str, detail: str) -> None:
        line = f"{node}:{event} ({detail})"
        stage_log.append(line)
        if event == "done":
            print(f"    -> [{node:<10}] {detail}")

    res = ag.run_analysis(
        query=q,
        ticker=ticker,
        year=year,
        include_comparative_prev=True,
        parallel_market=True,
        log_timing=True,
        on_stage=_stage_cb,
    )

    out_md = config.RESULTS / f"e2e_report_{ticker}_{year}.md"
    out_md.write_text(res.get("report", ""), encoding="utf-8")

    ts = res["timing_summary"]
    aud = res.get("report_audit") or {}
    _assert(aud.get("passed"), f"Audit laporan E2E gagal: {aud}")
    _assert(aud.get("ratios_ok", 0) >= 5, f"Rasio E2E terlalu sedikit: {aud}")
    _assert(len(res.get("telegram_summary", "")) <= config.TELEGRAM_MAX_MESSAGE_CHARS, "Telegram summary > 4096")

    summary = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "provider": config.get_llm_provider(),
        "model": config.GROQ_MODEL,
        "ticker": ticker,
        "year": year,
        "diagram": {
            "png_path": str(Path(diagram["png_path"]).relative_to(ROOT)).replace("\\", "/"),
            "mmd_path": str(Path(diagram["mmd_path"]).relative_to(ROOT)).replace("\\", "/"),
            "png_bytes": diagram["png_bytes"],
        },
        "e2e_report_path": str(out_md.relative_to(ROOT)).replace("\\", "/"),
        "report_audit": aud,
        "telegram_summary_chars": len(res.get("telegram_summary", "")),
        "timing_summary": ts,
    }
    out_json = config.RESULTS / "check_graph.json"
    out_json.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    print(
        f"  OK    E2E {ticker.upper()} {year}: status={ts['overall_status']} | "
        f"wall={ts['wall_seconds']} s (sum_nodes={ts['sum_node_seconds']} s, "
        f"hemat_paralel={ts['parallel_saved_seconds']} s) | "
        f"rasio={aud['ratios_ok']}/{aud['ratios_total']} | "
        f"sitasi_hal={aud['page_citation_count']} | url={aud['verified_url_count']} | "
        f"tokens={ts['total_tokens']} -> {out_md.name}"
    )
    print(f"  Tersimpan -> {out_json.relative_to(ROOT)} & results\\timing.csv")
    return summary


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser(description="Pemeriksaan otomatis Orkestrator LangGraph (Minggu 15).")
    ap.add_argument("--offline", action="store_true", help="Jalankan pemeriksaan offline + 5 uji negatif.")
    ap.add_argument("--live", action="store_true", help="Jalankan offline + ekspor PNG + uji E2E penuh.")
    ap.add_argument("--ticker", default="bbca", help="Ticker untuk uji live (bawaan: bbca).")
    ap.add_argument("--year", type=int, default=2025, help="Tahun untuk uji live (bawaan: 2025).")
    args = ap.parse_args()
    if not args.offline and not args.live:
        args.offline = True

    t0 = time.perf_counter()
    print("== Pemeriksaan offline Orkestrator LangGraph ==")
    check_a_parallel_and_single_fanin()
    print("  OK    A. Topologi paralel (extraction->analyst || market) & fan-in tunggal defer=True (15.1)")
    check_b_timing_csv_and_stage_callback()
    print("  OK    B. Logging results/timing.csv & callback on_stage siap Telegram (15.4, 16.3a)")
    check_c_mermaid_and_no_leakage()
    print("  OK    C. Ekspor Mermaid teks (15.5) & audit bebas emiten (R10)")

    print("\n== D. Uji negatif (5 kasus — HARUS tepat) ==")
    check_d_negative_tests()

    if args.live:
        run_live(ticker=args.ticker, year=args.year)

    print(f"\nSelesai dalam {time.perf_counter() - t0:.2f} s")
    print("HASIL: LULUS")


if __name__ == "__main__":
    main()
