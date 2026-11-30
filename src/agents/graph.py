"""
Langkah 2 Minggu 15 (tugas 15.1-15.6, Keputusan 15.A-15.E) -- Orkestrator Multi-Agent
berbasis LangGraph (`StateGraph(AgentState)`):
  - Topologi paralel: `START` -> (`extraction` -> `analyst`) || `market` -> `reporting (defer=True)` -> `END` (15.1);
  - Conditional retry ekstraksi maks. 1x (`config.MAX_EXTRACTION_RETRIES`); jika tetap gagal,
    melewati `analyst` dan langsung ke `reporting` untuk laporan kegagalan jujur (15.2);
  - Pemulihan error `400 tool_use_failed` lewat `invoke_with_tool_recovery()` di `tools.py` (15.2b);
  - Pagar `recursion_limit = config.RECURSION_LIMIT` mencegah infinite loop (15.3);
  - Instrumentasi timestamp masuk/keluar, durasi, & token per node ke `results/timing.csv` (15.4);
  - Ekspor diagram arsitektur (`results/graph_architecture.png` & `.mmd`) untuk Bab 4 (15.5);
  - Callback progres `on_stage(node, event, detail)` siap integrasi Bot Telegram Minggu 16 (16.3a).

ATURAN DISIPLIN LINTAS EMITEN (R9 & R10):
  File ini 100% agnostik emiten -- tidak mem-hardcode nama perusahaan, kode saham, atau Catatan.
  Parameter `ticker` wajib diisi dan divalidasi di pintu masuk `run_analysis()`.

CLI:
  python -m src.agents.graph --export-diagram
  python -m src.agents.graph --ticker <kode> --year 2025 --query "Analisis rasio keuangan 2025"
"""

import argparse
import csv
import json
import sys
import time
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from langchain_core.messages import AIMessage
from langgraph.graph import END, START, StateGraph

from src import config
from src.agents.analyst import analyst_node
from src.agents.extraction import extract_metrics, extraction_node
from src.agents.market import market_node
from src.agents.reporting import reporting_node
from src.agents.state import AgentState

TIMING_CSV_COLUMNS: tuple[str, ...] = (
    "run_id",
    "architecture",
    "ticker",
    "years",
    "query_preview",
    "node",
    "attempt",
    "started_at",
    "ended_at",
    "duration_s",
    "status",
    "llm_calls",
    "total_tokens",
)

# Metrik saldo penyebut rata-rata (t-1 + t)/2 pada sektor perbankan (ROA, ROE, NIM -- tugas 11.3)
COMPARATIVE_AVG_KEYS: tuple[str, ...] = (
    "total_assets",
    "total_assets_bank",
    "tier1_capital_bank",
    "earning_assets",
)

StageCallback = Callable[[str, str, str], None]


# ----------------------------------------------------------------- Helper routing & status


def count_ok_metrics(extracted_data: dict[Any, Any] | None) -> int:
    """Hitung jumlah metrik keuangan yang lulus grounding (status == 'ok')."""
    if not isinstance(extracted_data, dict):
        return 0
    total = 0
    for year_map in extracted_data.values():
        if not isinstance(year_map, dict):
            continue
        for entry in year_map.values():
            if isinstance(entry, dict) and entry.get("status") == "ok":
                total += 1
    return total


def make_extraction_router(
    max_retries: int | None = None,
) -> Callable[[AgentState], Literal["analyst", "extraction", "reporting"]]:
    """Conditional edge sesudah `extraction` (tugas 15.2): sukses -> analyst, gagal -> retry 1x -> reporting."""
    limit = config.MAX_EXTRACTION_RETRIES if max_retries is None else max(0, int(max_retries))

    def route_after_extraction(state: AgentState) -> Literal["analyst", "extraction", "reporting"]:
        ok_count = count_ok_metrics(state.get("extracted_data"))
        if ok_count > 0:
            return "analyst"
        attempts = int(state.get("extraction_attempts", 1))
        retries_done = max(0, attempts - 1)
        if retries_done < limit:
            return "extraction"
        return "reporting"

    return route_after_extraction


def _normalize_years_label(year: int | Sequence[int] | None) -> str:
    if year is None:
        return "all"
    if isinstance(year, int) and not isinstance(year, bool):
        return str(year)
    if isinstance(year, Sequence) and not isinstance(year, str):
        return ",".join(str(int(y)) for y in year)
    return str(year)


def _fire_stage(on_stage: StageCallback | None, node: str, event: str, detail: str) -> None:
    if on_stage is None:
        return
    try:
        on_stage(node, event, detail)
    except Exception:
        # Callback UI tidak boleh mengganggu eksekusi graph
        pass


def _extract_node_telemetry(node_name: str, out: dict[str, Any]) -> tuple[str, int, int]:
    """Ambil (status, llm_calls, total_tokens) dari keluaran masing-masing node agent."""
    if node_name == "extraction":
        st = out.get("extraction_stats") or {}
        ok_n = count_ok_metrics(out.get("extracted_data"))
        status = "ok" if ok_n > 0 else "empty_or_failed"
        return status, int(st.get("llm_calls", 0)), int(st.get("total_tokens", 0))
    if node_name == "analyst":
        ratios = out.get("ratios") or {}
        st = ratios.get("analyst_stats") or {}
        status = "ok" if int(st.get("ratios_ok", 0)) > 0 else "no_ratios"
        return status, int(st.get("llm_calls", 0)), int(st.get("total_tokens", 0))
    if node_name == "market":
        st = out.get("market_stats") or {}
        errs = out.get("market_errors") or []
        items = out.get("market_context") or []
        status = "ok" if items else ("error" if errs else "empty")
        return status, int(st.get("llm_calls", 0)), int(st.get("total_tokens", 0))
    if node_name == "reporting":
        st = out.get("report_stats") or {}
        aud = out.get("report_audit") or {}
        if aud.get("is_failure_report"):
            status = "extraction_failed"
        else:
            status = "ok" if aud.get("passed") else "audit_failed"
        return status, int(st.get("llm_calls", 0)), int(st.get("total_tokens", 0))
    return "ok", 0, 0


# ----------------------------------------------------------------- Node tahan banting + instrumentasi


def _default_resilient_extraction(state: AgentState) -> dict[str, Any]:
    """Jalankan `extraction_node` secara tangguh + opsional tarik saldo pembanding t-1 untuk rata-rata bank."""
    prev_attempts = int(state.get("extraction_attempts", 0))
    attempt = prev_attempts + 1
    retries_done = max(0, attempt - 1)
    try:
        out = extraction_node(state)
    except Exception as exc:
        err_msg = f"ekstraksi percobaan #{attempt} gagal: {exc}"
        return {
            "extracted_data": {},
            "retrieved_chunks": state.get("retrieved_chunks") or [],
            "extraction_errors": [*(state.get("extraction_errors") or []), err_msg],
            "extraction_attempts": attempt,
            "extraction_retries": retries_done,
            "extraction_stats": {
                "llm_calls": 0,
                "tool_calls": 0,
                "total_tokens": 0,
                "seconds": 0.0,
            },
            "messages": [AIMessage(content=f"Ekstraksi gagal pada percobaan #{attempt}: {exc}")],
        }

    # Opsional: ambil saldo pembanding tahun (min_year - 1) dari kolom pembanding laporan min_year
    # agar rasio rata-rata (ROA, ROE, NIM) tetap akurat meskipun hanya 1 tahun yang diminta (11.3).
    extracted = dict(out.get("extracted_data") or {})
    doc_target_years = sorted(int(y) for y in extracted)
    if state.get("year") is None and doc_target_years:
        # Kunci tahun target dokumen asli sebelum menambahkan saldo pembanding internal (t-1)
        # agar analyst_node & reporting_node tidak menampilkan tahun pembanding (mis. 2022) sebagai kolom rasio.
        out["year"] = doc_target_years
    sector = str(out.get("sector") or state.get("sector") or "general").strip().lower()
    if (
        state.get("include_comparative_prev", True)
        and sector == "bank"
        and extracted
        and count_ok_metrics(extracted) > 0
    ):
        min_year = min(int(y) for y in extracted)
        prev_year = min_year - 1
        if prev_year not in extracted:
            try:
                comp = extract_metrics(
                    ticker=state.get("ticker", ""),
                    years=prev_year,
                    source_doc_year=min_year,
                    sector=sector,
                    metric_keys=COMPARATIVE_AVG_KEYS,
                    allow_followup=False,
                )
                comp_data = comp.get("extracted_data") or {}
                if prev_year in comp_data and count_ok_metrics({prev_year: comp_data[prev_year]}) > 0:
                    extracted[prev_year] = comp_data[prev_year]
                    out["extracted_data"] = extracted
                    st = dict(out.get("extraction_stats") or {})
                    cst = comp.get("extraction_stats") or {}
                    for k in ("llm_calls", "tool_calls", "input_tokens", "output_tokens", "total_tokens"):
                        st[k] = int(st.get(k, 0)) + int(cst.get(k, 0))
                    st["seconds"] = round(float(st.get("seconds", 0.0)) + float(cst.get("seconds", 0.0)), 2)
                    out["extraction_stats"] = st
            except Exception as comp_exc:
                # Non-fatal: Financial Analyst memiliki fallback saldo akhir bila t-1 tidak tersedia
                out["extraction_errors"] = [
                    *(out.get("extraction_errors") or []),
                    f"pembanding {prev_year} (dari {min_year}) dilewati: {comp_exc}",
                ]

    out["extraction_attempts"] = attempt
    out["extraction_retries"] = retries_done
    return out


def _wrap_instrumented_node(
    node_name: str,
    fn: Callable[[AgentState], dict[str, Any]],
    on_stage: StageCallback | None = None,
) -> Callable[[AgentState], dict[str, Any]]:
    """Bungkus node LangGraph dengan pencatatan timestamp masuk/keluar, token, dan callback `on_stage`."""

    def _wrapped(state: AgentState) -> dict[str, Any]:
        attempt = int(state.get("extraction_attempts", 0)) + 1 if node_name == "extraction" else 1
        started_at = datetime.now().isoformat(timespec="milliseconds")
        t0 = time.perf_counter()
        _fire_stage(on_stage, node_name, "start", f"memulai tahap {node_name} (percobaan #{attempt})")

        try:
            out = dict(fn(state) or {})
        except Exception as exc:
            if node_name == "extraction":
                # Tangkap agar conditional edge retry (15.2) tetap bekerja pada custom/mock node sekalipun
                out = {
                    "extracted_data": {},
                    "extraction_errors": [*(state.get("extraction_errors") or []), f"{node_name} error: {exc}"],
                    "extraction_attempts": attempt,
                    "extraction_retries": max(0, attempt - 1),
                    "extraction_stats": {"llm_calls": 0, "total_tokens": 0, "seconds": 0.0},
                    "messages": [AIMessage(content=f"Ekstraksi gagal (percobaan #{attempt}): {exc}")],
                }
            else:
                _fire_stage(on_stage, node_name, "error", str(exc))
                raise

        if node_name == "extraction":
            out.setdefault("extraction_attempts", attempt)
            out.setdefault("extraction_retries", max(0, int(out["extraction_attempts"]) - 1))

        duration_s = round(time.perf_counter() - t0, 3)
        ended_at = datetime.now().isoformat(timespec="milliseconds")
        status, llm_calls, total_tokens = _extract_node_telemetry(node_name, out)

        timing_rec = {
            "node": node_name,
            "attempt": int(out.get("extraction_attempts", attempt)) if node_name == "extraction" else 1,
            "started_at": started_at,
            "ended_at": ended_at,
            "duration_s": duration_s,
            "status": status,
            "llm_calls": llm_calls,
            "total_tokens": total_tokens,
        }
        out["node_timings"] = [timing_rec]
        _fire_stage(on_stage, node_name, "done", f"selesai ({status}) dalam {duration_s:.2f} s")
        return out

    return _wrapped


# ----------------------------------------------------------------- Builder StateGraph (15.1-15.3)


def build_graph(
    *,
    extraction_fn: Callable[[AgentState], dict[str, Any]] | None = None,
    analyst_fn: Callable[[AgentState], dict[str, Any]] | None = None,
    market_fn: Callable[[AgentState], dict[str, Any]] | None = None,
    reporting_fn: Callable[[AgentState], dict[str, Any]] | None = None,
    max_extraction_retries: int | None = None,
    on_stage: StageCallback | None = None,
    parallel_market: bool = True,
):
    """Susun & kompilasi `StateGraph(AgentState)` 4 node (paralel default + conditional retry + defer fan-in)."""
    ext_node = _wrap_instrumented_node("extraction", extraction_fn or _default_resilient_extraction, on_stage)
    ana_node = _wrap_instrumented_node("analyst", analyst_fn or analyst_node, on_stage)
    mkt_node = _wrap_instrumented_node("market", market_fn or market_node, on_stage)
    rep_node = _wrap_instrumented_node("reporting", reporting_fn or reporting_node, on_stage)

    route_after_extraction = make_extraction_router(max_retries=max_extraction_retries)

    builder = StateGraph(AgentState)
    builder.add_node("extraction", ext_node)
    builder.add_node("analyst", ana_node)
    builder.add_node("market", mkt_node)
    # `defer=True` pada mode paralel memastikan `reporting` menunggu seluruh cabang hulu tuntas
    # sehingga hanya dieksekusi tepat 1 kali (Keputusan 15.A).
    builder.add_node("reporting", rep_node, defer=parallel_market)

    if parallel_market:
        builder.add_edge(START, "extraction")
        builder.add_edge(START, "market")
        builder.add_conditional_edges(
            "extraction",
            route_after_extraction,
            {
                "analyst": "analyst",
                "extraction": "extraction",
                "reporting": "reporting",
            },
        )
        builder.add_edge("analyst", "reporting")
        builder.add_edge("market", "reporting")
    else:
        builder.add_edge(START, "extraction")
        builder.add_conditional_edges(
            "extraction",
            route_after_extraction,
            {
                "analyst": "analyst",
                "extraction": "extraction",
                "reporting": "reporting",
            },
        )
        builder.add_edge("analyst", "market")
        builder.add_edge("market", "reporting")

    builder.add_edge("reporting", END)
    return builder.compile()


# ----------------------------------------------------------------- Instrumentasi CSV & Ekspor Diagram (15.4, 15.5)


def append_timing_csv(
    node_timings: Sequence[dict[str, Any]],
    *,
    run_id: str,
    architecture: str = "multi_agent",
    ticker: str,
    years: int | Sequence[int] | None,
    query: str,
    wall_started_at: str,
    wall_ended_at: str,
    wall_seconds: float,
    overall_status: str = "ok",
    csv_path: Path | None = None,
) -> Path:
    """Catat timestamp masuk/keluar tiap node + ringkasan `TOTAL_WALL` ke `results/timing.csv` (15.4, 16.2)."""
    target = Path(csv_path) if csv_path is not None else (config.RESULTS / "timing.csv")
    target.parent.mkdir(parents=True, exist_ok=True)
    need_header = not target.exists() or target.stat().st_size == 0

    years_str = _normalize_years_label(years)
    q_preview = " ".join((query or "").split())[:120]

    total_llm_calls = sum(int(r.get("llm_calls", 0)) for r in node_timings)
    total_tokens = sum(int(r.get("total_tokens", 0)) for r in node_timings)

    rows = [
        {
            "run_id": run_id,
            "architecture": architecture,
            "ticker": ticker.strip().lower(),
            "years": years_str,
            "query_preview": q_preview,
            "node": rec.get("node", ""),
            "attempt": int(rec.get("attempt", 1)),
            "started_at": rec.get("started_at", ""),
            "ended_at": rec.get("ended_at", ""),
            "duration_s": round(float(rec.get("duration_s", 0.0)), 3),
            "status": rec.get("status", ""),
            "llm_calls": int(rec.get("llm_calls", 0)),
            "total_tokens": int(rec.get("total_tokens", 0)),
        }
        for rec in node_timings
    ]
    rows.append(
        {
            "run_id": run_id,
            "architecture": architecture,
            "ticker": ticker.strip().lower(),
            "years": years_str,
            "query_preview": q_preview,
            "node": "TOTAL_WALL",
            "attempt": 1,
            "started_at": wall_started_at,
            "ended_at": wall_ended_at,
            "duration_s": round(float(wall_seconds), 3),
            "status": overall_status,
            "llm_calls": total_llm_calls,
            "total_tokens": total_tokens,
        }
    )

    with target.open("a", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(TIMING_CSV_COLUMNS))
        if need_header:
            writer.writeheader()
        writer.writerows(rows)
    return target


def export_graph_diagram(
    compiled_graph=None,
    *,
    png_path: Path | None = None,
    mmd_path: Path | None = None,
    render_png: bool = True,
) -> dict[str, Any]:
    """Ekspor arsitektur LangGraph ke `.mmd` (offline) dan `.png` (`draw_mermaid_png()`, tugas 15.5)."""
    graph = compiled_graph or build_graph()
    drawable = graph.get_graph()

    mmd_target = Path(mmd_path) if mmd_path is not None else (config.RESULTS / "graph_architecture.mmd")
    png_target = Path(png_path) if png_path is not None else (config.RESULTS / "graph_architecture.png")
    mmd_target.parent.mkdir(parents=True, exist_ok=True)
    png_target.parent.mkdir(parents=True, exist_ok=True)

    mermaid_src = drawable.draw_mermaid()
    mmd_target.write_text(mermaid_src, encoding="utf-8")

    png_ok = False
    png_bytes = 0
    err: str | None = None
    if render_png:
        try:
            raw = drawable.draw_mermaid_png(output_file_path=str(png_target))
            png_bytes = len(raw) if raw else (png_target.stat().st_size if png_target.exists() else 0)
            png_ok = png_bytes > 0 and png_target.exists()
        except Exception as exc:
            err = str(exc)

    return {
        "mmd_path": str(mmd_target),
        "png_path": str(png_target),
        "mermaid_chars": len(mermaid_src),
        "png_ok": png_ok,
        "png_bytes": png_bytes,
        "error": err,
    }


# ----------------------------------------------------------------- API Entri Utama (15.6 & 16.3a)


def run_analysis(
    query: str,
    ticker: str,
    year: int | Sequence[int] | None = None,
    *,
    sector: str | None = None,
    recursion_limit: int | None = None,
    log_timing: bool = True,
    timing_csv: Path | None = None,
    include_comparative_prev: bool = True,
    parallel_market: bool = True,
    max_extraction_retries: int | None = None,
    on_stage: StageCallback | None = None,
    compiled_graph=None,
) -> dict[str, Any]:
    """Jalankan alur lengkap Multi-Agent LangGraph dari `START` sampai laporan Markdown selesai."""
    code = (ticker or "").strip().lower()
    if not code:
        raise ValueError("Parameter `ticker` wajib diisi (pagar isolasi antar emiten, R9)")

    run_id = f"ma_{time.strftime('%Y%m%d_%H%M%S')}_{uuid4().hex[:6]}"
    eff_limit = config.RECURSION_LIMIT if recursion_limit is None else int(recursion_limit)
    graph = compiled_graph or build_graph(
        max_extraction_retries=max_extraction_retries,
        on_stage=on_stage,
        parallel_market=parallel_market,
    )

    initial_state: AgentState = {
        "run_id": run_id,
        "query": (query or "").strip(),
        "ticker": code,
        "year": list(year) if isinstance(year, Sequence) and not isinstance(year, str) else year,
        "include_comparative_prev": include_comparative_prev,
        "extraction_attempts": 0,
        "extraction_retries": 0,
        "node_timings": [],
        "messages": [],
    }
    if sector:
        initial_state["sector"] = sector.strip().lower()

    wall_started = datetime.now().isoformat(timespec="milliseconds")
    t0 = time.perf_counter()
    final_state = graph.invoke(initial_state, config={"recursion_limit": eff_limit})
    wall_seconds = round(time.perf_counter() - t0, 3)
    wall_ended = datetime.now().isoformat(timespec="milliseconds")

    timings = list(final_state.get("node_timings") or [])
    sum_node_seconds = round(sum(float(r.get("duration_s", 0.0)) for r in timings), 3)
    total_llm_calls = sum(int(r.get("llm_calls", 0)) for r in timings)
    total_tokens = sum(int(r.get("total_tokens", 0)) for r in timings)
    aud = final_state.get("report_audit") or {}
    overall_status = (
        "extraction_failed"
        if aud.get("is_failure_report")
        else ("ok" if aud.get("passed") else "audit_failed")
    )

    csv_written: str | None = None
    if log_timing:
        p = append_timing_csv(
            timings,
            run_id=run_id,
            architecture="multi_agent",
            ticker=code,
            years=year,
            query=query,
            wall_started_at=wall_started,
            wall_ended_at=wall_ended,
            wall_seconds=wall_seconds,
            overall_status=overall_status,
            csv_path=timing_csv,
        )
        csv_written = str(p)

    return {
        **final_state,
        "run_id": run_id,
        "timing_summary": {
            "run_id": run_id,
            "architecture": "multi_agent",
            "parallel_market": parallel_market,
            "wall_started_at": wall_started,
            "wall_ended_at": wall_ended,
            "wall_seconds": wall_seconds,
            "sum_node_seconds": sum_node_seconds,
            "parallel_saved_seconds": round(max(0.0, sum_node_seconds - wall_seconds), 3),
            "total_llm_calls": total_llm_calls,
            "total_tokens": total_tokens,
            "overall_status": overall_status,
            "timing_csv": csv_written,
            "nodes": timings,
        },
    }


def main(argv: list[str] | None = None) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser(description="Orkestrator Multi-Agent LangGraph (Minggu 15).")
    ap.add_argument("--export-diagram", action="store_true", help="Ekspor diagram graph ke results/graph_architecture.png & .mmd.")
    ap.add_argument("--ticker", default="", help="Kode saham (wajib untuk analisis E2E).")
    ap.add_argument("--year", type=int, nargs="*", help="Tahun target (mis. 2025 atau 2023 2024 2025).")
    ap.add_argument("--query", default="", help="Pertanyaan analisis keuangan.")
    ap.add_argument("--serial", action="store_true", help="Jalankan Market Observer secara serial (untuk perbandingan).")
    ap.add_argument("--no-prev", action="store_true", help="Matikan ekstraksi saldo pembanding t-1.")
    ap.add_argument("--out", default="", help="Path opsional untuk menyimpan laporan Markdown hasil E2E.")
    args = ap.parse_args(argv)

    if args.export_diagram:
        info = export_graph_diagram()
        print(json.dumps(info, indent=2, ensure_ascii=False))
        if not args.ticker:
            return

    if not args.ticker:
        ap.error("Isi --ticker atau --export-diagram")

    year_arg = None if not args.year else (args.year[0] if len(args.year) == 1 else args.year)
    q = args.query or f"Analisis kondisi keuangan, rasio prudensial, dan konteks pasar {args.ticker.upper()}."

    def _print_stage(node: str, event: str, detail: str) -> None:
        print(f"  [{node:<10}] {event:<5} | {detail}")

    print(f"Menjalankan Multi-Agent LangGraph untuk {args.ticker.upper()} (year={year_arg}, parallel={not args.serial})...")
    res = run_analysis(
        query=q,
        ticker=args.ticker,
        year=year_arg,
        include_comparative_prev=not args.no_prev,
        parallel_market=not args.serial,
        on_stage=_print_stage,
    )

    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(res.get("report", ""), encoding="utf-8")
        print(f"Laporan tersimpan -> {out_p}")

    ts = res["timing_summary"]
    aud = res.get("report_audit") or {}
    print(
        f"\nSelesai: status={ts['overall_status']} | wall={ts['wall_seconds']} s "
        f"(sum_nodes={ts['sum_node_seconds']} s, hemat_paralel={ts['parallel_saved_seconds']} s) | "
        f"llm_calls={ts['total_llm_calls']} | tokens={ts['total_tokens']} | "
        f"rasio={aud.get('ratios_ok', 0)}/{aud.get('ratios_total', 0)} | "
        f"sitasi_hal={aud.get('page_citation_count', 0)} | url={aud.get('verified_url_count', 0)}"
    )


if __name__ == "__main__":
    main()
