"""
Langkah 1 Minggu 16 (tugas 16.1-16.2, Keputusan 16.A) -- Baseline Single-Agent terkontrol
untuk perbandingan Skenario 3 (Multi-Agent vs Single-Agent, Minggu 20).
docs/PANDUAN_MINGGU16.md, Langkah 1.

PRINSIP KESETARAAN EKSPERIMEN (16.1):
  1. Model LLM SAMA PERSIS dengan Multi-Agent (`config.get_llm`, `openai/gpt-oss-120b`,
     `temperature=0.0`, `reasoning_effort` identik);
  2. Knowledge base SAMA PERSIS (ChromaDB + BM25 Hybrid RRF lewat `search_annual_report`);
  3. Daftar tool SAMA PERSIS (`ALL_AGENT_TOOLS`: `search_annual_report`, `python_calculator`,
     `search_market_news`) beserta pemulihan `400 tool_use_failed` (`invoke_with_tool_recovery`);
  4. Instrumentasi waktu & token SAMA PERSIS ke `results/timing.csv` (`architecture="single_agent"`).
  Yang dibedakan HANYA arsitekturnya: 1 agen ReAct tunggal + 1 prompt gabungan, tanpa
  pemisahan 4 agen spesialis, tanpa pagar grounding/tabel Python per agen, dan tanpa paralelisasi.

ATURAN DISIPLIN LINTAS EMITEN (R9 & R10):
  File ini 100% generik -- tidak mem-hardcode nama perusahaan, kode saham, atau Catatan.
  Parameter `ticker` wajib diisi di pintu masuk `run_single_agent()`.

CLI smoke test:
  python -m src.baseline.single_agent --ticker <kode> --year 2025 --out results/baseline_report.md
"""

import argparse
import json
import re
import sys
import time
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from src import config
from src import ratio_profiles as rp
from src.agents.graph import append_timing_csv
from src.agents.market import resolve_issuer_context
from src.agents.tools import (
    ALL_AGENT_TOOLS,
    invoke_with_tool_recovery,
    record_retrieved_chunks,
)

_PAGE_CITE_RE = re.compile(r"\bhal\.?\s*\d+", re.IGNORECASE)
_URL_RE = re.compile(r"https?://[^\s<>\]\)\"']+")

_SECTION_PATTERNS: dict[str, re.Pattern[str]] = {
    "ringkasan_eksekutif": re.compile(r"ringkasan\s+eksekutif", re.IGNORECASE),
    "rasio_interpretasi": re.compile(r"rasio.*interpretasi|rasio\s+keuangan", re.IGNORECASE),
    "tren_antar_tahun": re.compile(r"tren\s+antar\s+tahun|tren", re.IGNORECASE),
    "konteks_pasar": re.compile(r"konteks\s+pasar", re.IGNORECASE),
    "kesimpulan": re.compile(r"kesimpulan", re.IGNORECASE),
}

SINGLE_AGENT_SYSTEM_PROMPT = """Kamu adalah analis keuangan tunggal (single-agent) yang bertugas melakukan seluruh tahap analisis laporan keuangan emiten BEI dari awal sampai akhir menggunakan tiga tool yang tersedia:
  1. `search_annual_report(query, ticker, year, k)` — mencari tabel & teks dari laporan tahunan resmi;
  2. `python_calculator(expression)` — menghitung rasio keuangan secara eksak lewat Python;
  3. `search_market_news(query, include_domains, max_results)` — mencari berita emiten & regulasi OJK/BI terkini.

INSTRUKSI LENGKAP (EKSTRAKSI -> PERHITUNGAN -> PASAR -> LAPORAN):
1. EKSTRAKSI ANGKA:
   - Selalu gunakan `search_annual_report` dengan parameter `ticker` persis sesuai emiten target dan `year` sesuai tahun buku yang diminta.
   - Perhatikan konvensi angka Indonesia: titik (`.`) = pemisah ribuan, koma (`,`) = desimal.
   - Perhatikan satuan pada header chunk (`unit=million_idr`, `unit=billion_idr`, dll.) — samakan ke juta Rupiah sebelum membagi.
   - Jika suatu angka tidak ditemukan di laporan, nyatakan jujur sebagai tidak tersedia — DILARANG menebak angka.
2. PERHITUNGAN RASIO:
   - WAJIB gunakan tool terdaftar `python_calculator(expression=...)` untuk setiap pembagian/persentase (jangan hitung di kepala dan JANGAN memanggil tool bawaan `python` yang tidak terdaftar).
   - Ikuti daftar formula dan ambang batas yang diberikan pada konteks profil sektor.
   - Jika input tidak lengkap atau penyebut <= 0, jangan hitung rasio tersebut (nyatakan data tidak cukup).
   - Jika profil sektor berstatus `validated=False`, wajib cantumkan label **belum divalidasi** pada laporan.
3. KONTEKS PASAR & REGULASI:
   - Panggil `search_market_news` memakai daftar `include_domains` terpercaya yang diberikan.
   - Cantumkan URL dan tanggal asli dari hasil pencarian (jika kosong, nyatakan jujur tidak tersedia; DILARANG mengarang URL).
4. LAPORAN AKHIR (MARKDOWN):
   - Susun laporan bahasa Indonesia formal dalam format Markdown valid dengan 5 bagian wajib berurutan:
     `## 1. Ringkasan Eksekutif`
     `## 2. Rasio Keuangan & Interpretasi`
     `## 3. Tren Antar Tahun`
     `## 4. Konteks Pasar & Regulasi`
     `## 5. Kesimpulan`
   - Cantumkan sitasi sumber halaman `(hal. X)` untuk setiap angka laporan keuangan/rasio dan URL asli untuk setiap berita.
   - Sertakan penafian bahwa laporan bersifat informatif/akademis dan bukan rekomendasi beli/jual saham."""


def _normalize_years(year: int | Sequence[int] | None, ticker: str) -> list[int]:
    if isinstance(year, int) and not isinstance(year, bool):
        return [year]
    if isinstance(year, Sequence) and not isinstance(year, str):
        out = sorted({int(y) for y in year})
        if out:
            return out
    try:
        from src.retrieval import index

        avail = sorted(y for t, y in index.indexed() if t == ticker)
        if avail:
            return avail
    except Exception:
        pass
    return list(config.YEARS)


def _build_profile_instructions(sector: str) -> str:
    profile = rp.get_profile(sector)
    lines = [
        f"Profil sektor: {profile.label} (sector={profile.sector}, validated={profile.validated})",
    ]
    if not profile.validated and profile.warning_label:
        lines.append(f"PERINGATAN WAJIB: {profile.warning_label}")
    lines.append("Formula rasio & ambang acuan:")
    for name in profile.ratio_names:
        f = profile.formulas.get(name)
        if f:
            lines.append(f"  - {name} ({f.label}): {f.expression} | basis: {f.basis_description}")
    if profile.sector == "bank":
        lines.append(
            "Ambang OJK perbankan: CAR >= 8%, ROA > 1,5% sangat sehat, ROE > 15% sangat baik, "
            "NIM > 3% sehat (> 5% sangat kuat), NPL < 5% (< 2% sangat sehat), LDR ideal 78-92%."
        )
    return "\n".join(lines)


def _compute_auto_metrics(report_md: str, sector: str) -> dict[str, Any]:
    """Hitung metrik otomatis dasar untuk perbandingan Skenario 3 (tugas 20.3)."""
    sections = {k: bool(pat.search(report_md)) for k, pat in _SECTION_PATTERNS.items()}
    page_cites = _PAGE_CITE_RE.findall(report_md)
    urls = sorted({u.rstrip(".,;:!?") for u in _URL_RE.findall(report_md)})

    profile = rp.get_profile(sector)
    ratios_reported: list[str] = []
    for rname in profile.ratio_names:
        if re.search(rf"\b{re.escape(rname)}\b[^\n]{{0,80}}\d+[.,]\d+\s*%", report_md, re.IGNORECASE):
            ratios_reported.append(rname)

    return {
        "all_sections_present": all(sections.values()),
        "sections_present": sections,
        "page_citation_count": len(page_cites),
        "unique_url_count": len(urls),
        "ratios_reported": ratios_reported,
        "ratios_reported_count": len(ratios_reported),
        "ratios_expected_per_year": len(profile.ratio_names),
        "markdown_chars": len(report_md),
    }


def _synthesize_clean_markdown(
    base_llm: Any,
    user_prompt: str,
    tool_outputs: Sequence[tuple[str, str]],
    reason_note: str,
) -> tuple[str, dict[str, int]]:
    """Sintesis laporan Markdown akhir tanpa riwayat `ToolMessage` agar gpt-oss tidak memicu `tool_choice=none` error."""
    obs_lines = []
    for idx, (label, out_text) in enumerate(tool_outputs, start=1):
        obs_lines.append(f"--- HASIL TOOL #{idx} ({label}) ---\n{out_text[:4500]}")
    obs_block = "\n\n".join(obs_lines) if obs_lines else "(Belum ada hasil tool yang terkumpul.)"

    sys_msg = SystemMessage(
        "Kamu adalah analis keuangan Indonesia. Susun laporan analisis keuangan akhir dalam format "
        "Markdown valid dengan 5 bagian wajib berurutan:\n"
        "## 1. Ringkasan Eksekutif\n"
        "## 2. Rasio Keuangan & Interpretasi\n"
        "## 3. Tren Antar Tahun\n"
        "## 4. Konteks Pasar & Regulasi\n"
        "## 5. Kesimpulan\n\n"
        "ATURAN: Gunakan HANYA angka, halaman (`hal. X`), dan URL yang tercantum pada hasil tool "
        "di bawah. Jangan memanggil tool apa pun. Jika suatu data tidak ada, nyatakan jujur tidak tersedia. "
        "Sertakan penafian bukan rekomendasi beli/jual saham."
    )
    hum_msg = HumanMessage(
        f"{user_prompt}\n\n"
        f"CATATAN: {reason_note}\n\n"
        f"=== DATA HASIL TOOL YANG TERKUMPUL ===\n{obs_block}\n\n"
        "Tulis sekarang laporan lengkap Markdown 5 bagian tanpa memanggil tool."
    )
    resp = base_llm.invoke([sys_msg, hum_msg])
    usage = getattr(resp, "usage_metadata", None) or {}
    return str(getattr(resp, "content", "") or "").strip(), {
        "input_tokens": int(usage.get("input_tokens", 0)),
        "output_tokens": int(usage.get("output_tokens", 0)),
        "total_tokens": int(usage.get("total_tokens", 0)),
    }


def run_single_agent(
    query: str,
    ticker: str,
    year: int | Sequence[int] | None = None,
    *,
    sector: str | None = None,
    company: str | None = None,
    max_steps: int = 12,
    log_timing: bool = True,
    timing_csv: Path | None = None,
    llm=None,
    tools: Sequence[Any] | None = None,
) -> dict[str, Any]:
    """Jalankan Baseline Single-Agent ReAct dengan LLM, tool, dan instrumentasi yang setara Multi-Agent."""
    code = (ticker or "").strip().lower()
    if not code:
        raise ValueError("Parameter `ticker` wajib diisi (pagar isolasi antar emiten, R9)")

    target_years = _normalize_years(year, code)
    ctx = resolve_issuer_context(code, target_years, sector=sector, company=company)
    resolved_sector = ctx["sector"]
    resolved_company = ctx["company"]
    domains = ctx["domains"]

    active_tools = list(tools) if tools is not None else list(ALL_AGENT_TOOLS)
    tool_map = {t.name: t for t in active_tools}
    tool_names = list(tool_map.keys())

    base_llm = llm or config.get_llm(
        effort=config.REASONING_EFFORT,
        max_tokens=max(config.MAX_TOKENS, 8192),
    )
    llm_with_tools = base_llm.bind_tools(active_tools)

    user_prompt = (
        f"EMITEN TARGET: {resolved_company} (ticker='{code}', sektor='{resolved_sector}')\n"
        f"TAHUN TARGET: {target_years}\n"
        f"DOMAIN TERPERCAYA UNTUK `search_market_news`: {domains}\n\n"
        f"{_build_profile_instructions(resolved_sector)}\n\n"
        f"PERTANYAAN PENGGUNA:\n{(query or '').strip() or f'Analisis kondisi keuangan dan rasio {code.upper()} tahun {target_years}.'}"
    )
    messages: list[Any] = [SystemMessage(SINGLE_AGENT_SYSTEM_PROMPT), HumanMessage(user_prompt)]

    run_id = f"sa_{time.strftime('%Y%m%d_%H%M%S')}_{uuid4().hex[:6]}"
    wall_started = datetime.now().isoformat(timespec="milliseconds")
    t0 = time.perf_counter()

    llm_calls = 0
    tool_calls_count = 0
    tool_error_retries = 0
    input_tokens = 0
    output_tokens = 0
    total_tokens = 0
    hit_max_steps = False
    tool_trace: list[dict[str, Any]] = []
    tool_outputs: list[tuple[str, str]] = []
    final_report = ""

    with record_retrieved_chunks() as recorder:
        for step in range(1, max(1, int(max_steps)) + 1):
            resp, n_ret = invoke_with_tool_recovery(
                llm_with_tools,
                messages,
                valid_tool_names=tool_names,
                max_retries=2,
            )
            llm_calls += 1 + n_ret
            tool_error_retries += n_ret
            usage = getattr(resp, "usage_metadata", None) or {}
            input_tokens += int(usage.get("input_tokens", 0))
            output_tokens += int(usage.get("output_tokens", 0))
            total_tokens += int(usage.get("total_tokens", 0))

            messages.append(resp)
            tcalls = getattr(resp, "tool_calls", None) or []
            if not tcalls:
                final_report = str(getattr(resp, "content", "") or "").strip()
                if not final_report:
                    # gpt-oss kadang mengosongkan `content` saat tools masih terikat; sintesis ulang
                    # dari teks hasil tool rata (tanpa role ToolMessage) agar tidak memicu error tool_choice=none.
                    final_report, su = _synthesize_clean_markdown(
                        base_llm,
                        user_prompt,
                        tool_outputs,
                        "Seluruh pencarian tool selesai; susun laporan Markdown akhir sekarang.",
                    )
                    llm_calls += 1
                    input_tokens += su["input_tokens"]
                    output_tokens += su["output_tokens"]
                    total_tokens += su["total_tokens"]
                break

            for tc in tcalls:
                tname = str(tc.get("name") or "")
                tc_id = str(tc.get("id") or f"call_{step}_{tool_calls_count}")
                targs = dict(tc.get("args") or {})
                tool_calls_count += 1

                if tname not in tool_map:
                    out_str = f"ERROR: tool '{tname}' tidak terdaftar. Gunakan hanya: {', '.join(tool_names)}."
                    status_tc = "invalid_tool"
                else:
                    # Pagar R9: kunci parameter `ticker` pada retrieval agar tidak kontaminasi lintas emiten
                    if tname == "search_annual_report":
                        targs["ticker"] = code
                    try:
                        raw_out = tool_map[tname].invoke(targs)
                        out_str = str(raw_out)
                        if len(out_str) > 8000:
                            out_str = out_str[:8000] + "\n...[dipotong karena batas konteks]"
                        status_tc = "ok"
                    except Exception as exc:
                        out_str = f"ERROR eksekusi {tname}: {exc}"
                        status_tc = "error"

                tool_trace.append({
                    "step": step,
                    "tool": tname,
                    "args": targs,
                    "status": status_tc,
                    "output_chars": len(out_str),
                })
                tool_outputs.append((f"{tname}({targs})", out_str))
                messages.append(ToolMessage(content=out_str, tool_call_id=tc_id))
        else:
            hit_max_steps = True
            # Sintesis penutup tanpa role ToolMessage jika langkah tool mencapai batas `max_steps`
            final_report, su = _synthesize_clean_markdown(
                base_llm,
                user_prompt,
                tool_outputs,
                "Batas maksimum langkah pemanggilan tool telah tercapai.",
            )
            llm_calls += 1
            input_tokens += su["input_tokens"]
            output_tokens += su["output_tokens"]
            total_tokens += su["total_tokens"]

        retrieved_chunks = list(recorder.values())

    wall_seconds = round(time.perf_counter() - t0, 3)
    wall_ended = datetime.now().isoformat(timespec="milliseconds")

    status = "ok" if final_report and not hit_max_steps else ("max_steps_reached" if final_report else "empty")
    auto_metrics = _compute_auto_metrics(final_report, resolved_sector)

    node_timings = [
        {
            "node": "single_agent",
            "attempt": 1,
            "started_at": wall_started,
            "ended_at": wall_ended,
            "duration_s": wall_seconds,
            "status": status,
            "llm_calls": llm_calls,
            "total_tokens": total_tokens,
        }
    ]
    csv_written: str | None = None
    if log_timing:
        p = append_timing_csv(
            node_timings,
            run_id=run_id,
            architecture="single_agent",
            ticker=code,
            years=target_years,
            query=query,
            wall_started_at=wall_started,
            wall_ended_at=wall_ended,
            wall_seconds=wall_seconds,
            overall_status=status,
            csv_path=timing_csv,
        )
        csv_written = str(p)

    return {
        "run_id": run_id,
        "architecture": "single_agent",
        "status": status,
        "ticker": code,
        "company": resolved_company,
        "sector": resolved_sector,
        "years": target_years,
        "query": query,
        "report": final_report,
        "retrieved_chunks": retrieved_chunks,
        "tool_trace": tool_trace,
        "hit_max_steps": hit_max_steps,
        "metrics_auto": auto_metrics,
        "timing_summary": {
            "run_id": run_id,
            "architecture": "single_agent",
            "wall_started_at": wall_started,
            "wall_ended_at": wall_ended,
            "wall_seconds": wall_seconds,
            "llm_calls": llm_calls,
            "tool_calls": tool_calls_count,
            "tool_error_retries": tool_error_retries,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": total_tokens,
            "overall_status": status,
            "timing_csv": csv_written,
            "nodes": node_timings,
        },
    }


def main(argv: list[str] | None = None) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser(description="Baseline Single-Agent (Minggu 16, tugas 16.1-16.2).")
    ap.add_argument("--ticker", required=True, help="Kode saham (wajib, huruf kecil).")
    ap.add_argument("--year", type=int, nargs="*", help="Tahun target (mis. 2025).")
    ap.add_argument("--query", default="", help="Pertanyaan analisis keuangan.")
    ap.add_argument("--max-steps", type=int, default=12, help="Batas langkah ReAct tool calling.")
    ap.add_argument("--out", default="", help="Path opsional untuk menyimpan laporan Markdown.")
    args = ap.parse_args(argv)

    year_arg = None if not args.year else (args.year[0] if len(args.year) == 1 else args.year)
    q = args.query or (
        f"Analisis kinerja keuangan, 6 rasio prudensial OJK, serta konteks pasar dan regulasi "
        f"terkini untuk {args.ticker.upper()} tahun {year_arg or 'tersedia'}."
    )
    res = run_single_agent(query=q, ticker=args.ticker, year=year_arg, max_steps=args.max_steps)

    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(res["report"], encoding="utf-8")
        print(f"Tersimpan -> {out_p}")
    else:
        print(res["report"])

    ts = res["timing_summary"]
    am = res["metrics_auto"]
    print(
        f"\n[Single-Agent] status={ts['overall_status']} | wall={ts['wall_seconds']} s | "
        f"llm={ts['llm_calls']} | tools={ts['tool_calls']} | tokens={ts['total_tokens']} | "
        f"5_bagian={am['all_sections_present']} | rasio={am['ratios_reported_count']} | "
        f"sitasi_hal={am['page_citation_count']} | url={am['unique_url_count']} | md={am['markdown_chars']} ch"
    )


if __name__ == "__main__":
    main()
