"""
Langkah 3 Minggu 16 (tugas 16.3d) -- Pembangkit grafik rasio keuangan berbasis matplotlib (headless Agg)
untuk dikirim sebagai gambar PNG oleh Bot Telegram (dan dapat dipakai ulang di Bab 4).
docs/PANDUAN_MINGGU16.md, Langkah 3.

100% agnostik emiten (R10):
  - Sektor `bank`: menampilkan hingga 6 rasio (CAR, ROA, ROE, NIM, NPL, LDR) beserta garis/anotasi
    ambang batas prudensial OJK;
  - Sektor non-bank (`general`): menampilkan ROA & ROE disertai penanda jelas "BELUM DIVALIDASI" (R17).
"""

from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")  # wajib sebelum pyplot agar aman di worker thread tanpa GUI
import matplotlib.pyplot as plt

from src import ratio_profiles as rp

# Ambang acuan visual untuk garis referensi per rasio perbankan (sesuai ratio_profiles.py)
_BANK_BENCHMARKS: dict[str, tuple[float, str, str]] = {
    "CAR": (8.0, "Min OJK 8%", "#2e7d32"),
    "ROA": (1.5, "Sangat Sehat >1,5%", "#2e7d32"),
    "ROE": (15.0, "Sangat Baik >15%", "#2e7d32"),
    "NIM": (3.0, "Sehat >3%", "#1565c0"),
    "NPL": (5.0, "Maks OJK 5%", "#c62828"),
    "LDR": (92.0, "Ideal 78–92%", "#ef6c00"),
}

_PALETTE = ("#1f5aa6", "#2e8b57", "#d97706", "#7c3aed", "#0891b2")


def _status_color(item: dict[str, Any]) -> str:
    meets = item.get("meets_ojk")
    if meets is True:
        return "#1f7a4c"
    if meets is False:
        return "#c62828"
    return "#3b82f6"


def render_ratio_chart(
    ratios: dict[str, Any] | None,
    *,
    company: str = "",
    ticker: str = "",
    out_path: str | Path,
) -> Path | None:
    """Render grafik PNG rasio keuangan (1 tahun atau multi-tahun) beserta ambang OJK.

    Mengembalikan `Path` PNG jika minimal 1 rasio berhasil dihitung; mengembalikan `None` secara
    aman jika seluruh rasio kosong / tidak cukup data.
    """
    if not ratios or not ratios.get("by_year"):
        return None

    by_year = {int(y): v for y, v in ratios["by_year"].items()}
    years = sorted(by_year)
    sector = str(ratios.get("sector") or "general").strip().lower()
    validated = bool(ratios.get("profile_validated", sector == "bank"))
    profile = rp.get_profile(sector)

    ratio_names = [
        r for r in profile.ratio_names
        if any(
            isinstance(by_year[y].get(r), dict)
            and by_year[y][r].get("status") == "ok"
            and by_year[y][r].get("value") is not None
            for y in years
        )
    ]
    if not ratio_names:
        return None

    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)

    title_name = f"{company} ({ticker.upper()})" if company and ticker else (company or ticker.upper() or "Emiten")
    period_txt = f"{years[0]}–{years[-1]}" if len(years) > 1 else str(years[0])
    subtitle = (
        "Profil Perbankan Konvensional — Acuan Prudensial OJK/SEOJK"
        if validated
        else "PERINGATAN: Profil Umum Non-Bank — BELUM DIVALIDASI"
    )

    n = len(ratio_names)
    ncols = 3 if n > 2 else n
    nrows = (n + ncols - 1) // ncols
    fig, axes = plt.subplots(nrows, ncols, figsize=(4.2 * ncols, 3.6 * nrows), dpi=150)
    if nrows == 1 and ncols == 1:
        axes_flat = [axes]
    elif hasattr(axes, "flat"):
        axes_flat = list(axes.flat)
    else:
        axes_flat = list(axes)

    for idx, rname in enumerate(ratio_names):
        ax = axes_flat[idx]
        vals: list[float] = []
        bar_labels: list[str] = []
        bar_colors: list[str] = []

        for y_idx, y in enumerate(years):
            item = by_year[y].get(rname) or {}
            bar_labels.append(str(y))
            if item.get("status") == "ok" and item.get("value") is not None:
                vals.append(float(item["value"]))
                bar_colors.append(_status_color(item) if len(years) == 1 else _PALETTE[y_idx % len(_PALETTE)])
            else:
                vals.append(0.0)
                bar_colors.append("#cbd5e1")

        x = list(range(len(years)))
        bars = ax.bar(x, vals, width=0.52, color=bar_colors, edgecolor="#1e293b", linewidth=0.6)
        ax.set_xticks(x)
        ax.set_xticklabels(bar_labels, fontsize=9)
        ax.set_title(rname, fontsize=11, fontweight="bold", pad=8)
        ax.set_ylabel("Persen (%)", fontsize=8.5)
        ax.grid(axis="y", linestyle="--", alpha=0.35)
        ax.set_axisbelow(True)

        # Garis ambang OJK khusus profil bank
        ref_max = max(vals) if vals else 1.0
        if sector == "bank" and rname in _BANK_BENCHMARKS:
            thresh, lbl, col = _BANK_BENCHMARKS[rname]
            if rname == "LDR":
                ax.axhspan(78.0, 92.0, color="#2e7d32", alpha=0.10, label="Ideal 78–92%")
                ax.axhline(78.0, color="#2e7d32", linestyle=":", linewidth=1.1)
                ax.axhline(92.0, color="#ef6c00", linestyle="--", linewidth=1.1)
                ref_max = max(ref_max, 95.0)
            else:
                ax.axhline(thresh, color=col, linestyle="--", linewidth=1.2, label=lbl)
                ref_max = max(ref_max, thresh)
            ax.legend(loc="upper right", fontsize=7.5, framealpha=0.85)

        ymax = max(ref_max * 1.25, 2.0)
        ax.set_ylim(0, ymax)

        for y_idx, bar in enumerate(bars):
            y = years[y_idx]
            item = by_year[y].get(rname) or {}
            if item.get("status") == "ok" and item.get("value") is not None:
                v = float(item["value"])
                ax.text(
                    bar.get_x() + bar.get_width() / 2.0,
                    v + ymax * 0.025,
                    f"{v:.2f}%".replace(".", ","),
                    ha="center",
                    va="bottom",
                    fontsize=8.5,
                    fontweight="bold",
                    color="#0f172a",
                )
            else:
                ax.text(
                    bar.get_x() + bar.get_width() / 2.0,
                    ymax * 0.05,
                    "N/A",
                    ha="center",
                    va="bottom",
                    fontsize=8,
                    color="#64748b",
                )

    for j in range(n, len(axes_flat)):
        axes_flat[j].axis("off")

    fig.suptitle(f"Rasio Keuangan {title_name} ({period_txt})", fontsize=13, fontweight="bold", y=0.985)
    fig.text(
        0.5,
        0.915 if nrows == 1 else 0.932,
        subtitle,
        ha="center",
        fontsize=9.5,
        color="#b91c1c" if not validated else "#334155",
        fontweight="bold" if not validated else "normal",
    )
    fig.tight_layout(rect=(0, 0.02, 1, 0.88 if nrows == 1 else 0.90))
    fig.savefig(target, format="png")
    plt.close(fig)
    return target
