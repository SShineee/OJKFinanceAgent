"""
Minggu 17-18 (tugas 17.2-17.7, Keputusan 17.A-17.D) -- Skenario 1: Evaluasi RAGAS pada
30 pasang Q&A terverifikasi (`eval/datasets/ragas_qa.jsonl`: 20 BBCA + 10 BMRI).
docs/PANDUAN_MINGGU17-18.md.

Arsitektur 3-tahap resumable (hemat kuota & tahan gangguan jaringan):
  1. `--check-judge` : verifikasi `GOOGLE_API_KEY`, `gemini-2.5-flash`, & model embedding Google;
  2. `--collect`     : jalankan Hybrid RAG + penjawab sistem (`openai/gpt-oss-120b` + `python_calculator`)
                       untuk 30 Q&A -> simpan ke `results/ragas_runs.jsonl` (resumable);
  3. `--score`       : hitung 4 metrik RAGAS (`faithfulness`, `answer_relevancy`,
                       `context_precision`, `context_recall`) dengan judge beda penyedia ->
                       simpan skor per-pertanyaan ke `results/ragas_scores.csv` (resumable);
  4. `--retry-nan`   : ulangi penilaian hanya untuk baris yang mengandung nilai `NaN`;
  5. `--report`      : hitung agregasi `results/ragas_summary.json` (keseluruhan, 4 tipe,
                       BBCA vs BMRI) + grafik Bab 4 `results/ragas_chart.png` &
                       `results/ragas_breakdown_chart.png`.

Jalankan:
  python -m eval.ragas_eval --check-judge
  python -m eval.ragas_eval --smoke 3
  python -m eval.ragas_eval --collect
  python -m eval.ragas_eval --score
  python -m eval.ragas_eval --report
"""

import argparse
import csv
import hashlib
import json
import math
import statistics
import sys
import time
import warnings
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

from src import config
from src.agents.tools import invoke_with_tool_recovery, python_calculator
from src.retrieval.hybrid import hybrid_retrieve

DATASET_PATH = config.EVAL_DATASETS / "ragas_qa.jsonl"
RUNS_PATH = config.RESULTS / "ragas_runs.jsonl"
SCORES_CSV_PATH = config.RESULTS / "ragas_scores.csv"
SUMMARY_JSON_PATH = config.RESULTS / "ragas_summary.json"
CHART_MAIN_PATH = config.RESULTS / "ragas_chart.png"
CHART_BREAKDOWN_PATH = config.RESULTS / "ragas_breakdown_chart.png"

RAGAS_TARGET = 0.80
METRIC_KEYS: tuple[str, ...] = (
    "faithfulness",
    "answer_relevancy",
    "context_precision",
    "context_recall",
)
METRIC_LABELS: dict[str, str] = {
    "faithfulness": "Faithfulness",
    "answer_relevancy": "Answer Relevancy",
    "context_precision": "Context Precision",
    "context_recall": "Context Recall",
}
SCORES_CSV_COLUMNS: tuple[str, ...] = (
    "id",
    "ticker",
    "years",
    "type",
    "question",
    "answer",
    "reference",
    "ref_page",
    "retrieved_pages",
    "ref_page_hit",
    "n_contexts",
    "faithfulness",
    "answer_relevancy",
    "context_precision",
    "context_recall",
    "system_seconds",
    "system_tokens",
    "judge_model",
    "judge_embed_model",
)

# Model LLM judge Google kandidat langsung via Google AI Studio
LLM_MODEL_CANDIDATES: tuple[str, ...] = (
    config.JUDGE_MODEL,
    "gemini-3.5-flash-lite",
    "gemini-3.6-flash",
    "gemini-3-flash-preview",
    "gemini-3.7-flash",
    "gemini-3.5-flash",
)
# Fallback resmi via OpenRouter jika seluruh endpoint gratis Google AI Studio sedang 503/404:
# tetap model keluarga Google Gemini (`google/gemini-2.5-flash`, beda keluarga & pembuat dari openai/gpt-oss-120b)
OPENROUTER_JUDGE_MODEL = "google/gemini-2.5-flash"

# Model embedding Google kandidat (urutan: config.JUDGE_EMBED_MODEL lalu fallback resmi Gemini)
EMBED_MODEL_CANDIDATES: tuple[str, ...] = (
    config.JUDGE_EMBED_MODEL,
    "models/gemini-embedding-001",
    "models/embedding-001",
)

QA_SYSTEM_PROMPT = """Kamu adalah analis keuangan Indonesia yang menjawab pertanyaan pengguna HANYA berdasarkan potongan dokumen laporan tahunan yang diberikan.

ATURAN WAJIB (FAITHFULNESS & RELEVANCY):
1. Jawab langsung, padat, dan fokus persis pada pertanyaan pengguna dalam bahasa Indonesia formal.
2. Gunakan HANYA angka, fakta, dan penjelasan yang benar-benar tertulis pada KONTEKS DOKUMEN di bawah.
   DILARANG mengarang angka, menambah informasi di luar konteks, atau menggunakan berita eksternal.
3. Pertahankan satuan angka persis seperti tertulis pada header/tabel (`juta`, `miliar`, `%`) dan sertakan nomor halaman sumber `(hal. X)`.
4. Jika pertanyaan meminta perhitungan rasio atau selisih/rata-rata, gunakan tool `python_calculator(expression=...)` — JANGAN memanggil tool bawaan `python` dan jangan menghitung pembagian di kepala.
5. Jika suatu rincian tidak ada pada konteks dokumen, nyatakan secara jujur bahwa rincian tersebut tidak tercantum pada potongan laporan yang diambil."""


# ----------------------------------------------------------------- Dataset & Checkpoint Helpers


def load_ragas_dataset(path: Path = DATASET_PATH) -> tuple[list[dict[str, Any]], str]:
    """Muat dataset 30 Q&A RAGAS terkunci beserta SHA-256."""
    raw = path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    items = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line.strip()]
    return items, sha


def _normalize_years(raw_year: Any) -> list[int]:
    if isinstance(raw_year, int) and not isinstance(raw_year, bool):
        return [raw_year]
    if isinstance(raw_year, list):
        return sorted({int(y) for y in raw_year})
    return [int(raw_year)]


def _normalize_ref_pages(raw_ref: Any) -> list[int]:
    if isinstance(raw_ref, int) and not isinstance(raw_ref, bool):
        return [raw_ref]
    if isinstance(raw_ref, list):
        return sorted({int(p) for p in raw_ref})
    return []


def load_runs_map(path: Path = RUNS_PATH) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    out: dict[str, dict[str, Any]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        out[str(rec["id"])] = rec
    return out


def save_runs_map(runs_map: dict[str, dict[str, Any]], path: Path = RUNS_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(runs_map[k], ensure_ascii=False) for k in sorted(runs_map)]
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def _parse_float_or_nan(val: Any) -> float:
    if val is None or val == "":
        return float("nan")
    try:
        f = float(val)
        return f
    except (ValueError, TypeError):
        return float("nan")


def load_scores_map(path: Path = SCORES_CSV_PATH) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    out: dict[str, dict[str, Any]] = {}
    with path.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            rid = str(row["id"])
            for mk in METRIC_KEYS:
                row[mk] = _parse_float_or_nan(row.get(mk))
            out[rid] = row
    return out


def save_scores_map(scores_map: dict[str, dict[str, Any]], path: Path = SCORES_CSV_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(SCORES_CSV_COLUMNS))
        writer.writeheader()
        for rid in sorted(scores_map):
            rec = dict(scores_map[rid])
            clean_row: dict[str, Any] = {}
            for col in SCORES_CSV_COLUMNS:
                v = rec.get(col, "")
                if col in METRIC_KEYS:
                    fv = _parse_float_or_nan(v)
                    clean_row[col] = "" if math.isnan(fv) else f"{fv:.4f}"
                else:
                    clean_row[col] = v
            writer.writerow(clean_row)


# ----------------------------------------------------------------- Tahap 1: Retrieval & Penjawab Sistem


def retrieve_contexts_for_qa(
    question: str,
    ticker: str,
    years: Sequence[int],
    *,
    k_single: int = 5,
    k_multi_per_year: int = 3,
) -> tuple[list[str], list[int]]:
    """Ambil konteks langsung dari `hybrid_retrieve()` produksi untuk satu pertanyaan Q&A."""
    yr_list = sorted({int(y) for y in years})
    k = k_single if len(yr_list) == 1 else k_multi_per_year

    seen_ids: set[str] = set()
    contexts: list[str] = []
    pages_found: set[int] = set()

    for y in yr_list:
        hits = hybrid_retrieve(question, ticker=ticker, year=y, k=k, expand=True)
        for ch in hits:
            cid = str(ch["chunk_id"])
            if cid in seen_ids:
                continue
            seen_ids.add(cid)
            pgs = [int(p) for p in (ch.get("pages") or [])]
            pages_found.update(pgs)
            unit = ch.get("unit") or "tidak_terdeteksi"
            hdr = f"[id={cid} | ticker={ch['ticker']} | year={ch['year']} | hal={pgs} | unit={unit}]"
            title = f"Judul: {ch['headings']}\n" if ch.get("headings") else ""
            contexts.append(f"{hdr}\n{title}{ch['text']}")

    return contexts, sorted(pages_found)


def answer_question_from_contexts(
    question: str,
    ticker: str,
    years: Sequence[int],
    contexts: Sequence[str],
    *,
    llm=None,
    max_calc_steps: int = 4,
) -> tuple[str, dict[str, Any]]:
    """Hasilkan jawaban terfokus memakai model sistem (`openai/gpt-oss-120b` + `python_calculator`)."""
    t0 = time.perf_counter()
    base_llm = llm or config.get_llm(
        effort=config.REASONING_EFFORT,
        max_tokens=max(config.MAX_TOKENS, 4096),
    )
    llm_with_calc = base_llm.bind_tools([python_calculator])

    ctx_block = "\n\n---\n\n".join(f"KONTEKS {i}:\n{c}" for i, c in enumerate(contexts, start=1))
    user_text = (
        f"EMITEN: {ticker.upper()} | TAHUN: {list(years)}\n"
        f"PERTANYAAN: {question}\n\n"
        f"=== KONTEKS DOKUMEN ===\n{ctx_block}\n\n"
        "Jawab pertanyaan di atas secara tepat, ringkas, dan hanya berbasis KONTEKS DOKUMEN (sertakan `(hal. X)`)."
    )
    messages: list[Any] = [SystemMessage(QA_SYSTEM_PROMPT), HumanMessage(user_text)]

    llm_calls = 0
    calc_calls = 0
    total_tokens = 0
    calc_notes: list[str] = []
    answer = ""

    for step in range(1, max_calc_steps + 1):
        resp, n_ret = invoke_with_tool_recovery(
            llm_with_calc,
            messages,
            valid_tool_names=[python_calculator.name],
            max_retries=2,
        )
        llm_calls += 1 + n_ret
        usage = getattr(resp, "usage_metadata", None) or {}
        total_tokens += int(usage.get("input_tokens", 0)) + int(usage.get("output_tokens", 0))
        if int(usage.get("total_tokens", 0)) > 0:
            total_tokens = max(total_tokens, int(usage.get("total_tokens", 0)))

        messages.append(resp)
        tcalls = getattr(resp, "tool_calls", None) or []
        if not tcalls:
            answer = str(getattr(resp, "content", "") or "").strip()
            break

        for tc in tcalls:
            expr = str((tc.get("args") or {}).get("expression") or "")
            tc_id = str(tc.get("id") or f"calc_{step}_{calc_calls}")
            calc_calls += 1
            try:
                out_str = str(python_calculator.invoke({"expression": expr}))
            except Exception as exc:
                out_str = f"ERROR: {exc}"
            calc_notes.append(f"{expr} = {out_str}")
            messages.append(ToolMessage(content=out_str, tool_call_id=tc_id))

    # Jika jawaban kosong (quirk reasoning model saat tool terikat) atau batas step tercapai, sintesis bersih tanpa tool
    if not answer:
        calc_block = ("\nHASIL KALKULATOR PYTHON:\n" + "\n".join(f"- {n}" for n in calc_notes)) if calc_notes else ""
        clean_msgs = [
            SystemMessage(
                "Kamu adalah analis keuangan Indonesia. Jawab pertanyaan secara ringkas, langsung, "
                "dan akurat HANYA berdasarkan KONTEKS DOKUMEN berikut (cantumkan `(hal. X)`). "
                "Jangan memanggil tool apa pun."
            ),
            HumanMessage(f"{user_text}{calc_block}\n\nTulis jawaban akhir sekarang."),
        ]
        s_resp = base_llm.invoke(clean_msgs)
        llm_calls += 1
        s_usage = getattr(s_resp, "usage_metadata", None) or {}
        total_tokens += int(s_usage.get("total_tokens", 0))
        answer = str(getattr(s_resp, "content", "") or "").strip()

    return answer, {
        "seconds": round(time.perf_counter() - t0, 3),
        "llm_calls": llm_calls,
        "calc_calls": calc_calls,
        "total_tokens": total_tokens,
    }


def collect_runs(
    items: Sequence[dict[str, Any]],
    *,
    runs_path: Path = RUNS_PATH,
    force: bool = False,
) -> dict[str, dict[str, Any]]:
    """Jalankan tahap 1 (`--collect`, resumable) untuk daftar pertanyaan Q&A."""
    runs_map = {} if force else load_runs_map(runs_path)
    total = len(items)
    for idx, item in enumerate(items, start=1):
        qid = str(item["id"])
        if qid in runs_map and runs_map[qid].get("answer"):
            print(f"  [{idx:02d}/{total}] {qid} ({item['ticker']}/{item['type']}): sudah ada di cache -- dilewati")
            continue

        years = _normalize_years(item["year"])
        ref_pages = _normalize_ref_pages(item.get("ref_page"))
        contexts, ret_pages = retrieve_contexts_for_qa(item["question"], item["ticker"], years)
        ref_hit = any(p in ret_pages for p in ref_pages) if ref_pages else False

        ans, st = answer_question_from_contexts(item["question"], item["ticker"], years, contexts)
        runs_map[qid] = {
            "id": qid,
            "ticker": item["ticker"],
            "years": years,
            "type": item["type"],
            "question": item["question"],
            "reference": item["reference"],
            "ref_page": ref_pages,
            "retrieved_pages": ret_pages,
            "ref_page_hit": ref_hit,
            "contexts": contexts,
            "answer": ans,
            "system_seconds": st["seconds"],
            "system_tokens": st["total_tokens"],
            "llm_calls": st["llm_calls"],
            "calc_calls": st["calc_calls"],
        }
        save_runs_map(runs_map, runs_path)
        print(
            f"  [{idx:02d}/{total}] {qid} ({item['ticker']}/{item['type']}): "
            f"ctx={len(contexts)} | ref_hit={ref_hit} | ans={len(ans)} ch | "
            f"{st['total_tokens']} tok | {st['seconds']} s"
        )
    return runs_map


# ----------------------------------------------------------------- Tahap 2: Judge Google & Evaluasi RAGAS


def build_judge_components(
    embed_model: str | None = None,
    judge_model: str | None = None,
    judge_provider: str = "google",
) -> tuple[Any, Any, str, str]:
    """Bangun LLM Judge (keluarga Google Gemini) & Embeddings Google (beda keluarga dari model sistem, 17.4)."""
    from langchain_google_genai import ChatGoogleGenerativeAI, GoogleGenerativeAIEmbeddings

    google_key = config.get_secret("GOOGLE_API_KEY")
    if judge_provider == "openrouter":
        from langchain_openai import ChatOpenAI

        chosen_llm = judge_model or OPENROUTER_JUDGE_MODEL
        judge_llm = ChatOpenAI(
            model=chosen_llm,
            api_key=config.get_secret("OPENROUTER_API_KEY"),
            base_url=config.OPENROUTER_BASE_URL,
            temperature=0.0,
            max_tokens=4096,
            use_responses_api=False,
            default_headers={"X-Title": "OJKFinanceAgent-RAGAS-Judge"},
        )
        llm_label = f"openrouter:{chosen_llm}"
    else:
        chosen_llm = judge_model or config.JUDGE_MODEL
        judge_llm = ChatGoogleGenerativeAI(
            model=chosen_llm,
            temperature=0.0,
            google_api_key=google_key,
        )
        llm_label = chosen_llm

    chosen_embed = embed_model or config.JUDGE_EMBED_MODEL
    judge_emb = GoogleGenerativeAIEmbeddings(model=chosen_embed, google_api_key=google_key)
    return judge_llm, judge_emb, llm_label, chosen_embed


def check_judge_connectivity(judge_provider: str = "auto") -> dict[str, Any]:
    """Langkah 0: uji konektivitas LLM Judge Google Gemini (langsung atau OpenRouter) & embedding Google."""
    from google import genai
    from google.genai import types
    from langchain_google_genai import GoogleGenerativeAIEmbeddings

    api_key = config.get_secret("GOOGLE_API_KEY")
    info: dict[str, Any] = {
        "llm_provider": None,
        "llm_model": None,
        "llm_ok": False,
        "llm_reply": "",
        "llm_seconds": 0.0,
        "llm_errors": {},
        "embed_model": None,
        "embed_ok": False,
        "embed_dim": 0,
        "embed_errors": {},
    }

    # 1a. Uji Google AI Studio langsung (timeout 15 s, 1 percobaan)
    if judge_provider in ("auto", "google"):
        fast_client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                timeout=15_000,
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )
        seen_llm: set[str] = set()
        for cand in LLM_MODEL_CANDIDATES:
            if not cand or cand in seen_llm:
                continue
            seen_llm.add(cand)
            t0 = time.perf_counter()
            try:
                resp = fast_client.models.generate_content(
                    model=cand,
                    contents="Balas tepat satu kata: OK",
                )
                txt = str(getattr(resp, "text", "") or "").strip()[:80]
                if txt:
                    info["llm_provider"] = "google"
                    info["llm_model"] = cand
                    info["llm_ok"] = True
                    info["llm_reply"] = txt
                    info["llm_seconds"] = round(time.perf_counter() - t0, 2)
                    break
                info["llm_errors"][cand] = "respons teks kosong"
            except Exception as exc:
                info["llm_errors"][cand] = str(exc)[:220]

    # 1b. Jika endpoint gratis Google AI Studio 503/404, uji Google Gemini 2.5 Flash via OpenRouter
    if not info["llm_ok"] and judge_provider in ("auto", "openrouter"):
        or_key = config.get_secret("OPENROUTER_API_KEY", required=False)
        if or_key:
            from langchain_openai import ChatOpenAI

            t0 = time.perf_counter()
            try:
                or_llm = ChatOpenAI(
                    model=OPENROUTER_JUDGE_MODEL,
                    api_key=or_key,
                    base_url=config.OPENROUTER_BASE_URL,
                    temperature=0.0,
                    max_tokens=64,
                    timeout=20,
                    max_retries=1,
                    use_responses_api=False,
                    default_headers={"X-Title": "OJKFinanceAgent-RAGAS-Judge"},
                )
                resp = or_llm.invoke("Balas tepat satu kata: OK")
                txt = str(getattr(resp, "content", "") or "").strip()[:80]
                if txt:
                    info["llm_provider"] = "openrouter"
                    info["llm_model"] = OPENROUTER_JUDGE_MODEL
                    info["llm_ok"] = True
                    info["llm_reply"] = txt
                    info["llm_seconds"] = round(time.perf_counter() - t0, 2)
                else:
                    info["llm_errors"][f"openrouter:{OPENROUTER_JUDGE_MODEL}"] = "respons teks kosong"
            except Exception as exc:
                info["llm_errors"][f"openrouter:{OPENROUTER_JUDGE_MODEL}"] = str(exc)[:220]

    # 2. Uji Google Embeddings (langsung via GOOGLE_API_KEY)
    seen: set[str] = set()
    for cand in EMBED_MODEL_CANDIDATES:
        if not cand or cand in seen:
            continue
        seen.add(cand)
        try:
            emb = GoogleGenerativeAIEmbeddings(model=cand, google_api_key=api_key)
            vec = emb.embed_query("uji embedding laporan keuangan")
            if vec and len(vec) > 0:
                info["embed_model"] = cand
                info["embed_ok"] = True
                info["embed_dim"] = len(vec)
                break
        except Exception as exc:
            info["embed_errors"][cand] = str(exc)[:220]

    return info


def _has_nan_score(row: dict[str, Any]) -> bool:
    return any(math.isnan(_parse_float_or_nan(row.get(mk))) for mk in METRIC_KEYS)


def score_runs_with_ragas(
    runs: Sequence[dict[str, Any]],
    *,
    scores_csv: Path = SCORES_CSV_PATH,
    embed_model: str | None = None,
    judge_model: str | None = None,
    judge_provider: str = "auto",
    retry_nan_only: bool = False,
    force: bool = False,
    delay_between_items: float = 2.0,
) -> dict[str, dict[str, Any]]:
    """Nilai setiap sampel memakai `ragas==0.4.3` + Judge Google Gemini (resumable per pertanyaan, 17.3-17.5)."""
    warnings.filterwarnings("ignore", category=DeprecationWarning, module="ragas")
    from ragas import EvaluationDataset, RunConfig, SingleTurnSample, evaluate
    from ragas.embeddings import LangchainEmbeddingsWrapper
    from ragas.llms import LangchainLLMWrapper
    from ragas.metrics import (
        Faithfulness,
        LLMContextPrecisionWithReference,
        LLMContextRecall,
        ResponseRelevancy,
    )

    # Deteksi otomatis model LLM & embedding Google aktif bila belum ditentukan
    active_provider = judge_provider if judge_provider in ("google", "openrouter") else None
    active_llm = judge_model
    active_embed = embed_model
    if not active_embed or not active_llm or not active_provider:
        chk = check_judge_connectivity(judge_provider=judge_provider)
        if not chk["llm_ok"] or not chk["llm_model"] or not chk["llm_provider"]:
            raise RuntimeError(f"Judge LLM gagal di semua kandidat: {chk['llm_errors']}")
        if not chk["embed_ok"] or not chk["embed_model"]:
            raise RuntimeError(f"Judge Embeddings gagal di semua kandidat: {chk['embed_errors']}")
        active_provider = active_provider or chk["llm_provider"]
        active_llm = active_llm or chk["llm_model"]
        active_embed = active_embed or chk["embed_model"]

    judge_llm, judge_emb, llm_name, emb_name = build_judge_components(
        embed_model=active_embed,
        judge_model=active_llm,
        judge_provider=active_provider,
    )
    print(f"  Judge aktif: LLM={llm_name} | Embeddings={emb_name}")
    wrapped_llm = LangchainLLMWrapper(judge_llm)
    wrapped_emb = LangchainEmbeddingsWrapper(judge_emb)

    # `strictness=1` pada ResponseRelevancy mencegah error parameter `n>1` pada Gemini & menghemat RPM 3x
    metrics = [
        Faithfulness(llm=wrapped_llm),
        ResponseRelevancy(llm=wrapped_llm, embeddings=wrapped_emb, strictness=1),
        LLMContextPrecisionWithReference(llm=wrapped_llm),
        LLMContextRecall(llm=wrapped_llm),
    ]
    run_cfg = RunConfig(timeout=180, max_retries=4, max_wait=60, max_workers=2)

    scores_map = {} if force else load_scores_map(scores_csv)
    total = len(runs)

    for idx, rec in enumerate(runs, start=1):
        qid = str(rec["id"])
        existing = scores_map.get(qid)
        if existing and not force:
            if retry_nan_only:
                if not _has_nan_score(existing):
                    continue
            elif not _has_nan_score(existing):
                print(f"  [{idx:02d}/{total}] {qid}: skor lengkap di cache -- dilewati")
                continue

        sample = SingleTurnSample(
            user_input=rec["question"],
            response=rec["answer"],
            retrieved_contexts=list(rec["contexts"]),
            reference=rec["reference"],
        )
        ds = EvaluationDataset(samples=[sample])
        t0 = time.perf_counter()
        result = evaluate(
            dataset=ds,
            metrics=metrics,
            llm=wrapped_llm,
            embeddings=wrapped_emb,
            run_config=run_cfg,
            raise_exceptions=False,
            show_progress=False,
        )
        df = result.to_pandas()
        r0 = df.iloc[0].to_dict() if len(df) > 0 else {}

        # Peta nama kolom ragas 0.4.3 -> 4 nama standar proyek
        vals = {
            "faithfulness": _parse_float_or_nan(r0.get("faithfulness")),
            "answer_relevancy": _parse_float_or_nan(r0.get("answer_relevancy")),
            "context_precision": _parse_float_or_nan(
                r0.get("llm_context_precision_with_reference", r0.get("context_precision"))
            ),
            "context_recall": _parse_float_or_nan(r0.get("context_recall")),
        }

        # Jika retry_nan_only, pertahankan skor lama yang sudah valid dan isi ulang hanya yang NaN
        if retry_nan_only and existing:
            for mk in METRIC_KEYS:
                old_v = _parse_float_or_nan(existing.get(mk))
                if not math.isnan(old_v) and math.isnan(vals[mk]):
                    vals[mk] = old_v

        scores_map[qid] = {
            "id": qid,
            "ticker": rec["ticker"],
            "years": ",".join(str(y) for y in rec["years"]),
            "type": rec["type"],
            "question": rec["question"],
            "answer": rec["answer"],
            "reference": rec["reference"],
            "ref_page": ",".join(str(p) for p in rec.get("ref_page", [])),
            "retrieved_pages": ",".join(str(p) for p in rec.get("retrieved_pages", [])),
            "ref_page_hit": str(bool(rec.get("ref_page_hit", False))),
            "n_contexts": len(rec.get("contexts", [])),
            **vals,
            "system_seconds": rec.get("system_seconds", 0.0),
            "system_tokens": rec.get("system_tokens", 0),
            "judge_model": llm_name,
            "judge_embed_model": emb_name,
        }
        save_scores_map(scores_map, scores_csv)

        fmt = lambda v: "NaN" if math.isnan(v) else f"{v:.3f}"
        print(
            f"  [{idx:02d}/{total}] {qid} ({rec['ticker']}/{rec['type']}): "
            f"faith={fmt(vals['faithfulness'])} | rel={fmt(vals['answer_relevancy'])} | "
            f"prec={fmt(vals['context_precision'])} | rec={fmt(vals['context_recall'])} "
            f"({time.perf_counter() - t0:.1f} s)"
        )
        if delay_between_items > 0 and idx < total:
            time.sleep(delay_between_items)

    return scores_map


# ----------------------------------------------------------------- Tahap 3: Agregasi & Grafik Bab 4 (17.5-17.7)


def _agg_metric_group(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {"n": len(rows)}
    for mk in METRIC_KEYS:
        valid = [_parse_float_or_nan(r.get(mk)) for r in rows]
        valid = [v for v in valid if not math.isnan(v)]
        if valid:
            mean_v = statistics.mean(valid)
            std_v = statistics.stdev(valid) if len(valid) > 1 else 0.0
            out[mk] = {
                "n_valid": len(valid),
                "n_nan": len(rows) - len(valid),
                "mean": round(mean_v, 4),
                "std": round(std_v, 4),
                "min": round(min(valid), 4),
                "max": round(max(valid), 4),
                "pct_ge_target": round(100.0 * sum(1 for v in valid if v >= RAGAS_TARGET) / len(valid), 1),
                "passed_target": mean_v >= RAGAS_TARGET,
            }
        else:
            out[mk] = {
                "n_valid": 0,
                "n_nan": len(rows),
                "mean": None,
                "std": None,
                "min": None,
                "max": None,
                "pct_ge_target": 0.0,
                "passed_target": False,
            }
    return out


def build_ragas_summary(
    scores_rows: Sequence[dict[str, Any]],
    *,
    dataset_sha256: str = "",
) -> dict[str, Any]:
    """Hitung ringkasan agregat RAGAS (keseluruhan, per tipe, BBCA vs BMRI, & daftar error terendah)."""
    rows = list(scores_rows)
    by_type: dict[str, list[dict[str, Any]]] = {}
    by_ticker: dict[str, list[dict[str, Any]]] = {}
    scored_with_avg: list[tuple[float, dict[str, Any]]] = []

    for r in rows:
        by_type.setdefault(str(r.get("type", "lainnya")), []).append(r)
        by_ticker.setdefault(str(r.get("ticker", "unknown")), []).append(r)
        vals = [_parse_float_or_nan(r.get(mk)) for mk in METRIC_KEYS]
        valid = [v for v in vals if not math.isnan(v)]
        avg_v = statistics.mean(valid) if valid else -1.0
        scored_with_avg.append((avg_v, r))

    scored_with_avg.sort(key=lambda x: x[0])
    lowest = []
    for avg_v, r in scored_with_avg[:8]:
        lowest.append({
            "id": r.get("id"),
            "ticker": r.get("ticker"),
            "type": r.get("type"),
            "question": r.get("question"),
            "ref_page_hit": str(r.get("ref_page_hit", "")),
            "avg_4metrics": round(avg_v, 4) if avg_v >= 0 else None,
            **{
                mk: (None if math.isnan(_parse_float_or_nan(r.get(mk))) else round(_parse_float_or_nan(r.get(mk)), 4))
                for mk in METRIC_KEYS
            },
        })

    ref_hits = sum(1 for r in rows if str(r.get("ref_page_hit", "")).lower() == "true")
    judge_models = sorted({str(r.get("judge_model") or "") for r in rows if r.get("judge_model")})
    embed_models = sorted({str(r.get("judge_embed_model") or "") for r in rows if r.get("judge_embed_model")})

    return {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "dataset_sha256": dataset_sha256,
        "system_model": config.GROQ_MODEL,
        "system_embed_model": config.EMBED_MODEL,
        "judge_models": judge_models,
        "judge_embed_models": embed_models,
        "target_threshold": RAGAS_TARGET,
        "n_questions": len(rows),
        "ref_page_hit_count": ref_hits,
        "ref_page_hit_rate": round(ref_hits / len(rows), 4) if rows else 0.0,
        "overall": _agg_metric_group(rows),
        "by_type": {k: _agg_metric_group(v) for k, v in sorted(by_type.items())},
        "by_ticker": {k: _agg_metric_group(v) for k, v in sorted(by_ticker.items())},
        "lowest_scoring": lowest,
    }


def render_ragas_charts(
    summary: dict[str, Any],
    *,
    main_chart_path: Path = CHART_MAIN_PATH,
    breakdown_chart_path: Path = CHART_BREAKDOWN_PATH,
) -> tuple[Path, Path]:
    """Render 2 grafik 300 DPI siap Bab 4: (1) 4 metrik + garis 0,80; (2) breakdown tipe & BBCA vs BMRI (17.7)."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    main_chart_path.parent.mkdir(parents=True, exist_ok=True)
    breakdown_chart_path.parent.mkdir(parents=True, exist_ok=True)

    # --- Grafik 1: Bar Chart 4 Metrik RAGAS + Garis Target 0,80 ---
    overall = summary["overall"]
    labels = [METRIC_LABELS[mk] for mk in METRIC_KEYS]
    means = [float(overall[mk]["mean"] or 0.0) for mk in METRIC_KEYS]
    stds = [float(overall[mk]["std"] or 0.0) for mk in METRIC_KEYS]
    colors = ["#1f7a4c" if m >= RAGAS_TARGET else "#d97706" for m in means]

    fig, ax = plt.subplots(figsize=(8.4, 5.0), dpi=300)
    x = list(range(len(METRIC_KEYS)))
    bars = ax.bar(x, means, width=0.52, color=colors, edgecolor="#1e293b", linewidth=0.8)
    target_str = f"{RAGAS_TARGET:.2f}".replace(".", ",")
    ax.axhline(RAGAS_TARGET, color="#c62828", linestyle="--", linewidth=1.6, label=f"Target Proposal ({target_str})")
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=10, fontweight="bold")
    ax.set_ylim(0, 1.18)
    ax.set_ylabel("Skor RAGAS (0,00 – 1,00)", fontsize=10)
    ax.set_title(
        f"Hasil Evaluasi RAGAS — Skenario 1 (n = {summary['n_questions']} Q&A)",
        fontsize=12.5,
        fontweight="bold",
        pad=12,
    )
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.set_axisbelow(True)
    ax.legend(loc="upper right", fontsize=9.5, framealpha=0.95)

    for idx, bar in enumerate(bars):
        v = means[idx]
        s = stds[idx]
        txt = f"{v:.3f}\n(±{s:.2f})".replace(".", ",")
        if 0.62 <= v < RAGAS_TARGET:
            # Tempatkan di bagian dalam atas batang agar tidak menabrak garis putus-putus target 0,80
            ax.text(
                bar.get_x() + bar.get_width() / 2.0,
                v - 0.03,
                txt,
                ha="center",
                va="top",
                fontsize=9,
                fontweight="bold",
                color="#ffffff",
            )
        else:
            ax.text(
                bar.get_x() + bar.get_width() / 2.0,
                min(v + 0.025, 1.05),
                txt,
                ha="center",
                va="bottom",
                fontsize=9,
                fontweight="bold",
                color="#0f172a",
            )

    fig.tight_layout()
    fig.savefig(main_chart_path, format="png")
    plt.close(fig)

    # --- Grafik 2: Breakdown per Tipe Pertanyaan & per Emiten (BBCA vs BMRI) ---
    fig2, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.4, 5.2), dpi=300)
    palette = ("#1f5aa6", "#2e8b57", "#d97706", "#7c3aed")

    # Panel kiri: per tipe pertanyaan
    type_order = [t for t in ("faktual", "multi_hop", "komparatif", "kontekstual") if t in summary["by_type"]]
    type_labels = {
        "faktual": "Faktual",
        "multi_hop": "Multi-Hop",
        "komparatif": "Komparatif",
        "kontekstual": "Kontekstual",
    }
    w = 0.19
    for m_idx, mk in enumerate(METRIC_KEYS):
        xs = [i + (m_idx - 1.5) * w for i in range(len(type_order))]
        ys = [float((summary["by_type"][t][mk]["mean"]) or 0.0) for t in type_order]
        ax1.bar(xs, ys, width=w, color=palette[m_idx], label=METRIC_LABELS[mk], edgecolor="#1e293b", linewidth=0.4)
    ax1.axhline(RAGAS_TARGET, color="#c62828", linestyle="--", linewidth=1.3, label=f"Target {target_str}")
    ax1.set_xticks(range(len(type_order)))
    ax1.set_xticklabels([f"{type_labels.get(t, t)}\n(n={summary['by_type'][t]['n']})" for t in type_order], fontsize=9)
    ax1.set_ylim(0, 1.08)
    ax1.set_ylabel("Skor Rata-Rata RAGAS", fontsize=9.5)
    ax1.set_title("Skor RAGAS per Tipe Pertanyaan", fontsize=11, fontweight="bold", pad=8)
    ax1.grid(axis="y", linestyle="--", alpha=0.35)
    ax1.set_axisbelow(True)

    # Panel kanan: per emiten (BBCA dev vs BMRI uji)
    tickers = sorted(summary["by_ticker"])
    w2 = 0.19
    for m_idx, mk in enumerate(METRIC_KEYS):
        xs = [i + (m_idx - 1.5) * w2 for i in range(len(tickers))]
        ys = [float((summary["by_ticker"][tk][mk]["mean"]) or 0.0) for tk in tickers]
        ax2.bar(xs, ys, width=w2, color=palette[m_idx], label=METRIC_LABELS[mk], edgecolor="#1e293b", linewidth=0.4)
    ax2.axhline(RAGAS_TARGET, color="#c62828", linestyle="--", linewidth=1.3, label=f"Target {target_str}")
    ax2.set_xticks(range(len(tickers)))
    ax2.set_xticklabels([f"{tk.upper()}\n(n={summary['by_ticker'][tk]['n']})" for tk in tickers], fontsize=9.5)
    ax2.set_ylim(0, 1.08)
    ax2.set_ylabel("Skor Rata-Rata RAGAS", fontsize=9.5)
    ax2.set_title("Generalisasi Lintas Bank (Dev vs Uji)", fontsize=11, fontweight="bold", pad=8)
    ax2.grid(axis="y", linestyle="--", alpha=0.35)
    ax2.set_axisbelow(True)

    handles, leg_labels = ax1.get_legend_handles_labels()
    fig2.legend(
        handles,
        leg_labels,
        loc="upper center",
        bbox_to_anchor=(0.5, 0.99),
        ncol=5,
        fontsize=9,
        framealpha=0.95,
    )
    fig2.tight_layout(rect=[0.0, 0.0, 1.0, 0.90])
    fig2.savefig(breakdown_chart_path, format="png")
    plt.close(fig2)
    return main_chart_path, breakdown_chart_path


def generate_report_artifacts(
    *,
    scores_csv: Path = SCORES_CSV_PATH,
    summary_path: Path = SUMMARY_JSON_PATH,
    main_chart_path: Path = CHART_MAIN_PATH,
    breakdown_chart_path: Path = CHART_BREAKDOWN_PATH,
) -> dict[str, Any]:
    """Bangun `ragas_summary.json` dan 2 grafik PNG Bab 4 dari `ragas_scores.csv`."""
    _, sha = load_ragas_dataset()
    scores_map = load_scores_map(scores_csv)
    if not scores_map:
        raise FileNotFoundError(f"Skor RAGAS belum tersedia di {scores_csv} -- jalankan --score lebih dulu")
    rows = [scores_map[k] for k in sorted(scores_map)]
    summary = build_ragas_summary(rows, dataset_sha256=sha)
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    p1, p2 = render_ragas_charts(summary, main_chart_path=main_chart_path, breakdown_chart_path=breakdown_chart_path)
    summary["charts"] = {"main": str(p1), "breakdown": str(p2)}
    return summary


# ----------------------------------------------------------------- CLI


def main(argv: list[str] | None = None) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser(description="Skenario 1 — Evaluasi RAGAS 30 Q&A (Minggu 17-18).")
    ap.add_argument("--check-judge", action="store_true", help="Uji GOOGLE_API_KEY, gemini-2.5-flash, & embedding Google.")
    ap.add_argument("--smoke", type=int, default=0, metavar="N", help="Uji end-to-end N pertanyaan pertama (collect+score).")
    ap.add_argument("--collect", action="store_true", help="Tahap 1: kumpulkan jawaban & konteks 30 Q&A -> ragas_runs.jsonl.")
    ap.add_argument("--score", action="store_true", help="Tahap 2: nilai ragas_runs.jsonl dengan judge Gemini -> ragas_scores.csv.")
    ap.add_argument("--retry-nan", action="store_true", help="Ulangi scoring hanya untuk baris yang mengandung NaN.")
    ap.add_argument("--report", action="store_true", help="Tahap 3: bangun ragas_summary.json & 2 grafik PNG Bab 4.")
    ap.add_argument("--embed-model", default="", help="Override nama model embedding Google (opsional).")
    ap.add_argument("--judge-model", default="", help="Override nama model LLM judge (opsional).")
    ap.add_argument("--judge-provider", choices=("auto", "google", "openrouter"), default="auto", help="Penyedia LLM judge Gemini (bawaan: auto).")
    ap.add_argument("--delay", type=float, default=2.0, help="Jeda detik antar pertanyaan saat scoring (bawaan: 2.0).")
    ap.add_argument("--force", action="store_true", help="Abaikan cache dan jalankan ulang.")
    args = ap.parse_args(argv)

    if args.check_judge:
        info = check_judge_connectivity(judge_provider=args.judge_provider)
        print(json.dumps(info, indent=2, ensure_ascii=False))
        if not (info["llm_ok"] and info["embed_ok"]):
            sys.exit(1)
        return

    items, sha = load_ragas_dataset()
    print(f"Dataset RAGAS: {len(items)} Q&A (SHA-256 {sha[:12]}...)")

    if args.smoke > 0:
        subset = items[: args.smoke]
        print(f"\n== Smoke Test ({len(subset)} Q&A): Tahap 1 Collect ==")
        runs_map = collect_runs(subset, force=args.force)
        runs_list = [runs_map[str(it["id"])] for it in subset]
        print(f"\n== Smoke Test ({len(subset)} Q&A): Tahap 2 Score (Judge Gemini) ==")
        score_runs_with_ragas(
            runs_list,
            embed_model=args.embed_model or None,
            judge_model=args.judge_model or None,
            judge_provider=args.judge_provider,
            force=args.force,
            delay_between_items=args.delay,
        )
        return

    if args.collect:
        print("\n== Tahap 1: Collect 30 Q&A (Hybrid RAG + openai/gpt-oss-120b) ==")
        collect_runs(items, force=args.force)

    if args.score or args.retry_nan:
        runs_map = load_runs_map()
        if not runs_map:
            raise FileNotFoundError(f"{RUNS_PATH} belum ada -- jalankan --collect dulu")
        runs_list = [runs_map[k] for k in sorted(runs_map)]
        mode = "Retry-NaN" if args.retry_nan else "Score Penuh"
        print(f"\n== Tahap 2: {mode} ({len(runs_list)} Q&A, Judge Gemini) ==")
        score_runs_with_ragas(
            runs_list,
            embed_model=args.embed_model or None,
            judge_model=args.judge_model or None,
            judge_provider=args.judge_provider,
            retry_nan_only=args.retry_nan,
            force=args.force,
            delay_between_items=args.delay,
        )

    if args.report:
        print("\n== Tahap 3: Ringkasan Agregat & Grafik Bab 4 ==")
        summary = generate_report_artifacts()
        ov = summary["overall"]
        print(f"  n={summary['n_questions']} | ref_page_hit={summary['ref_page_hit_count']}/{summary['n_questions']} ({summary['ref_page_hit_rate']*100:.1f}%)")
        for mk in METRIC_KEYS:
            m = ov[mk]
            status = "LOLOS >=0,80" if m["passed_target"] else "DI BAWAH 0,80"
            print(f"  - {METRIC_LABELS[mk]:<18}: mean={m['mean']} ± {m['std']} | NaN={m['n_nan']} | {status}")
        print(f"  Tersimpan -> {SUMMARY_JSON_PATH}, {CHART_MAIN_PATH}, {CHART_BREAKDOWN_PATH}")


if __name__ == "__main__":
    main()

