"""Cross-engine metric comparison, curated summary CSV/JSON, and 1-plot-per-SVG overlays.

Backward-compatible helpers (``compare_engines``, ``format_compare_table``,
``active_engines``, ``spectre_in_fallback_mode``) are preserved alongside the
Wave 0-aligned three-engine runner (``python -m switch_model.compare``).
"""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, Literal

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from switch_model.config import SwitchConfig, SwitchType
from switch_model.io import package_root
from switch_model.model import (
    NoiseSimulationResult,
    ParasiticSimulationResult,
    RonSimulationResult,
    simulate_noise,
    simulate_parasitics,
    simulate_ron_sweep,
)
from switch_model.ngspice_engine import (
    simulate_noise_ngspice,
    simulate_parasitics_ngspice,
    simulate_ron_ngspice,
)
from switch_model.spectre_engine import (
    simulate_noise_spectre,
    simulate_parasitics_spectre,
    simulate_ron_spectre,
)

EngineName = Literal["python", "ngspice", "spectre"]

DEFAULT_ENGINES: tuple[str, ...] = ("python", "ngspice", "spectre")
SWITCH_TYPES: tuple[str, ...] = (
    "nmos",
    "pmos",
    "cmos",
    "nmos_dummy",
    "pmos_dummy",
    "cmos_dummy",
    "bs",
    "bs_dummy",
)

TOLERANCE: dict[str, float] = {
    "ron_at_vcm_ohm": 0.02,
    "linearity_error_pct": 0.02,
    "flicker_corner_hz": 0.02,
    "noise_at_1hz_v_per_sqrt_hz": 0.02,
}

ENGINE_STYLES: dict[EngineName, dict[str, Any]] = {
    "python": {
        "label": "Python",
        "color": "#1f77b4",
        "linestyle": "-",
        "marker": "o",
        "linewidth": 2.2,
        "markersize": 5.0,
    },
    "ngspice": {
        "label": "ngspice",
        "color": "#d62728",
        "linestyle": "--",
        "marker": "s",
        "linewidth": 1.8,
        "markersize": 4.6,
    },
    "spectre": {
        "label": "Spectre VA",
        "color": "#2ca02c",
        "linestyle": ":",
        "marker": "^",
        "linewidth": 2.0,
        "markersize": 5.0,
    },
}

SUMMARY_COLUMNS: tuple[str, ...] = (
    "variant",
    "nmos_ron_vcm_ohm",
    "pmos_ron_vcm_ohm",
    "cmos_ron_vcm_ohm",
    "bs_ron_vcm_ohm",
    "cmos_lin_err_pct",
    "nmos_en_1hz_nv_rthz",
    "nmos_fc_hz",
    "cmos_fc_hz",
    "bs_fc_hz",
    "nmos_v_inj_mv",
    "nmos_dummy_v_inj_mv",
    "nmos_v_cf_mv",
    "max_rel_err_pct",
)


@dataclass(frozen=True)
class CompareResult:
    """Engine comparison outcome."""

    rows: list[dict[str, Any]]
    passed: bool
    engines_compared: tuple[str, ...]
    spectre_fallback: bool


@dataclass(frozen=True)
class TopologyBenchBundle:
    """Complete Ron, noise, and parasitics results for one engine and topology."""

    ron: RonSimulationResult
    noise: NoiseSimulationResult
    parasitics: ParasiticSimulationResult


def _load_metrics(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _metric_value(metrics: dict[str, Any], key: str) -> float | None:
    parts = key.split(".")
    node: Any = metrics
    for part in parts:
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    if node is None or (isinstance(node, float) and node != node):
        return None
    return float(node)


def spectre_in_fallback_mode(output_root: Path) -> bool:
    """Return True when every Spectre switch run fell back to Python."""
    spectre_dir = output_root / "spectre"
    if not spectre_dir.is_dir():
        return True
    for stype in SWITCH_TYPES:
        fallback = spectre_dir / stype / "logs" / "spectre_ron_fallback.log"
        if not fallback.is_file():
            return False
    return True


def active_engines(
    output_root: Path,
    engines: tuple[str, ...] = DEFAULT_ENGINES,
) -> tuple[str, ...]:
    """Return engines to include in pass/fail comparison."""
    if "spectre" in engines and spectre_in_fallback_mode(output_root):
        return tuple(e for e in engines if e != "spectre")
    return engines


def compare_engines(
    output_root: Path,
    *,
    engines: tuple[str, ...] = DEFAULT_ENGINES,
    switch_types: tuple[str, ...] = SWITCH_TYPES,
) -> CompareResult:
    """Compare per-switch metrics across simulation engines."""
    compare_engines_list = active_engines(output_root, engines)
    spectre_fb = spectre_in_fallback_mode(output_root)
    rows: list[dict[str, Any]] = []
    passed = True

    for stype in switch_types:
        metric_keys = (
            "ron.ron_at_vcm_ohm",
            "ron.linearity_error_pct",
            "noise.flicker_corner_hz",
            "noise.noise_at_1hz_v_per_sqrt_hz",
        )
        for metric_key in metric_keys:
            values: dict[str, float] = {}
            for engine in compare_engines_list:
                metrics_path = output_root / engine / stype / "switch_metrics.json"
                val = _metric_value(_load_metrics(metrics_path), metric_key)
                if val is not None:
                    values[engine] = val
            if len(values) < 2:
                continue
            vmin = min(values.values())
            vmax = max(values.values())
            span = vmax - vmin
            metric_tail = metric_key.split(".")[-1]
            negligible = 1.0e-3 if metric_tail == "linearity_error_pct" else 1.0e-9
            if span <= negligible or vmax <= negligible:
                spread = 0.0
            elif vmax > 0.0:
                spread = span / vmax
            else:
                spread = 0.0
            tol = TOLERANCE.get(metric_tail, 0.02)
            ok = spread <= tol
            passed = passed and ok
            rows.append(
                {
                    "switch_type": stype,
                    "metric": metric_key,
                    "values": values,
                    "spread_pct": 100.0 * spread,
                    "tolerance_pct": 100.0 * tol,
                    "passed": ok,
                }
            )
    return CompareResult(
        rows=rows,
        passed=passed,
        engines_compared=compare_engines_list,
        spectre_fallback=spectre_fb,
    )


def format_compare_table(result: CompareResult) -> str:
    """Render comparison rows as a text table."""
    engine_label = " / ".join(result.engines_compared)
    lines = [
        f"Engine comparison ({engine_label})",
        "",
    ]
    if result.spectre_fallback:
        lines.append(
            "Note: spectre excluded — all runs fell back to Python (license/PSF)."
        )
        lines.append("")
    lines.extend(
        [
            f"{'Switch':<12} {'Metric':<28} {'Spread %':>10} {'Tol %':>8} {'OK':>4}",
            "-" * 70,
        ]
    )
    for row in result.rows:
        lines.append(
            f"{row['switch_type']:<12} {row['metric']:<28} "
            f"{row['spread_pct']:10.2f} {row['tolerance_pct']:8.1f} "
            f"{'yes' if row['passed'] else 'NO':>4}"
        )
        for engine, val in row["values"].items():
            lines.append(f"    {engine}: {val:.6g}")
    lines.append("")
    lines.append("PASS" if result.passed else "FAIL (spread exceeds tolerance)")
    return "\n".join(lines)


def _run_engine_for_topology(
    engine: EngineName,
    cfg: SwitchConfig,
    scratch_dir: Path,
) -> TopologyBenchBundle:
    """Execute Ron, noise, and parasitics benches for one engine and switch topology."""
    if engine == "python":
        return TopologyBenchBundle(
            ron=simulate_ron_sweep(cfg),
            noise=simulate_noise(cfg),
            parasitics=simulate_parasitics(cfg),
        )
    sub = scratch_dir / engine / cfg.switch_type.value
    if engine == "ngspice":
        return TopologyBenchBundle(
            ron=simulate_ron_ngspice(cfg, sub),
            noise=simulate_noise_ngspice(cfg, sub),
            parasitics=simulate_parasitics_ngspice(cfg, sub),
        )
    if engine == "spectre":
        return TopologyBenchBundle(
            ron=simulate_ron_spectre(cfg, sub),
            noise=simulate_noise_spectre(cfg, sub),
            parasitics=simulate_parasitics_spectre(cfg, sub),
        )
    raise ValueError(f"Unsupported engine: {engine}")


def _rel_err_pct(val: float, ref: float, *, zero_tol: float = 1.0e-12) -> float:
    if abs(ref) <= zero_tol:
        return 0.0 if abs(val - ref) <= zero_tol else 100.0
    return abs(val - ref) / abs(ref) * 100.0


def _curve_rel_err_pct(
    bundle: TopologyBenchBundle,
    ref: TopologyBenchBundle,
    cfg: SwitchConfig,
) -> dict[str, float]:
    """Compute scalar and full-curve relative errors (%) vs Python reference."""
    mask = ref.ron["ron_ohm"] < cfg.roff_ohm * 0.5
    ron_curve_err = float(
        np.max(
            np.abs(bundle.ron["ron_ohm"][mask] - ref.ron["ron_ohm"][mask])
            / ref.ron["ron_ohm"][mask]
        )
        * 100.0
    )
    noise_interp = np.interp(
        ref.noise["frequency_hz"],
        bundle.noise["frequency_hz"],
        bundle.noise["noise_v_per_sqrt_hz"],
    )
    noise_curve_err = float(
        np.max(
            np.abs(noise_interp - ref.noise["noise_v_per_sqrt_hz"])
            / np.maximum(ref.noise["noise_v_per_sqrt_hz"], 1.0e-30)
        )
        * 100.0
    )
    return {
        "ron_min_ohm": _rel_err_pct(
            bundle.ron["metrics"].ron_min_ohm, ref.ron["metrics"].ron_min_ohm
        ),
        "ron_max_ohm": _rel_err_pct(
            bundle.ron["metrics"].ron_max_ohm, ref.ron["metrics"].ron_max_ohm
        ),
        "ron_at_vcm_ohm": _rel_err_pct(
            bundle.ron["metrics"].ron_at_vcm_ohm, ref.ron["metrics"].ron_at_vcm_ohm
        ),
        "linearity_error_pct": _rel_err_pct(
            bundle.ron["metrics"].linearity_error_pct,
            ref.ron["metrics"].linearity_error_pct,
            zero_tol=1.0e-6,
        ),
        "ron_curve_max": ron_curve_err,
        "noise_at_1hz": _rel_err_pct(
            float(bundle.noise["noise_v_per_sqrt_hz"][0]),
            float(ref.noise["noise_v_per_sqrt_hz"][0]),
        ),
        "noise_at_1mhz": _rel_err_pct(
            float(bundle.noise["noise_v_per_sqrt_hz"][-1]),
            float(ref.noise["noise_v_per_sqrt_hz"][-1]),
        ),
        "flicker_corner_hz": _rel_err_pct(
            bundle.noise["flicker_corner_hz"], ref.noise["flicker_corner_hz"]
        ),
        "noise_curve_max": noise_curve_err,
        "q_inj_coulomb": _rel_err_pct(
            bundle.parasitics["charge"].q_inj_coulomb,
            ref.parasitics["charge"].q_inj_coulomb,
        ),
        "v_inj_v": _rel_err_pct(
            bundle.parasitics["charge"].v_inj_v, ref.parasitics["charge"].v_inj_v
        ),
        "v_feedthrough_v": _rel_err_pct(
            bundle.parasitics["feedthrough"].v_feedthrough_v,
            ref.parasitics["feedthrough"].v_feedthrough_v,
        ),
        "attenuation_db": _rel_err_pct(
            bundle.parasitics["feedthrough"].attenuation_db,
            ref.parasitics["feedthrough"].attenuation_db,
        ),
        "dummy_reduction_pct": _rel_err_pct(
            bundle.parasitics["charge"].dummy_reduction_pct,
            ref.parasitics["charge"].dummy_reduction_pct,
            zero_tol=1.0e-6,
        ),
    }


def _extract_summary_row(
    engine: EngineName,
    bundles: dict[str, TopologyBenchBundle],
    max_rel_err_pct: float,
) -> dict[str, Any]:
    """Build canonical summary row for ``outputs/compare/summary.csv``."""
    return {
        "variant": engine,
        "nmos_ron_vcm_ohm": bundles["nmos"].ron["metrics"].ron_at_vcm_ohm,
        "pmos_ron_vcm_ohm": bundles["pmos"].ron["metrics"].ron_at_vcm_ohm,
        "cmos_ron_vcm_ohm": bundles["cmos"].ron["metrics"].ron_at_vcm_ohm,
        "bs_ron_vcm_ohm": bundles["bs"].ron["metrics"].ron_at_vcm_ohm,
        "cmos_lin_err_pct": bundles["cmos"].ron["metrics"].linearity_error_pct,
        "nmos_en_1hz_nv_rthz": float(bundles["nmos"].noise["noise_v_per_sqrt_hz"][0]) * 1.0e9,
        "nmos_fc_hz": bundles["nmos"].noise["flicker_corner_hz"],
        "cmos_fc_hz": bundles["cmos"].noise["flicker_corner_hz"],
        "bs_fc_hz": bundles["bs"].noise["flicker_corner_hz"],
        "nmos_v_inj_mv": bundles["nmos"].parasitics["charge"].v_inj_v * 1.0e3,
        "nmos_dummy_v_inj_mv": bundles["nmos_dummy"].parasitics["charge"].v_inj_v * 1.0e3,
        "nmos_v_cf_mv": bundles["nmos"].parasitics["feedthrough"].v_feedthrough_v * 1.0e3,
        "max_rel_err_pct": max_rel_err_pct,
    }


def _format_csv_cell(key: str, val: Any) -> str:
    if key == "variant":
        return str(val)
    num = float(val)
    if key == "max_rel_err_pct":
        return f"{num:.5f}"
    if key.endswith("_ohm"):
        return f"{num:.2f}"
    return f"{num:.4f}"


def write_summary_csv(path: Path, rows: dict[EngineName, dict[str, Any]]) -> None:
    """Write ``outputs/compare/summary.csv`` with ``variant`` key column."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(SUMMARY_COLUMNS))
        writer.writeheader()
        for eng in ("python", "ngspice", "spectre"):
            if eng not in rows:
                continue
            row = rows[eng]
            writer.writerow({k: _format_csv_cell(k, row[k]) for k in SUMMARY_COLUMNS})


def _configure_axes(ax: plt.Axes, *, title: str, xlabel: str, ylabel: str) -> None:
    ax.set_title(title, fontsize=11, fontweight="bold")
    ax.set_xlabel(xlabel, fontsize=10)
    ax.set_ylabel(ylabel, fontsize=10)
    ax.grid(True, which="both", linestyle="--", alpha=0.32)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)


def render_overlay_plots(
    results: dict[EngineName, dict[str, TopologyBenchBundle]],
    cfg_base: SwitchConfig,
    out_dir: Path,
) -> list[Path]:
    """Render 5 curated 1-plot-per-SVG three-engine overlay figures."""
    out_dir.mkdir(parents=True, exist_ok=True)
    engines: list[EngineName] = [e for e in ("python", "ngspice", "spectre") if e in results]
    written: list[Path] = []

    # 1. Signal-dependent Ron vs Vin for NMOS and PMOS (single-device cutoff behavior)
    fig, ax = plt.subplots(figsize=(7.2, 4.4))
    for eng in engines:
        st = ENGINE_STYLES[eng]
        for stype, mfc, alpha, tag in (
            ("nmos", st["color"], 0.92, "NMOS"),
            ("pmos", "white", 0.80, "PMOS"),
        ):
            r = results[eng][stype].ron
            on = r["ron_ohm"] < cfg_base.roff_ohm * 0.5
            vin = r["vin_v"][on]
            ron = r["ron_ohm"][on]
            markevery = max(len(vin) // 8, 1)
            ax.semilogy(
                vin,
                ron,
                color=st["color"],
                linestyle=st["linestyle"],
                marker=st["marker"],
                markerfacecolor=mfc,
                markevery=markevery,
                linewidth=st["linewidth"],
                markersize=st["markersize"],
                alpha=alpha,
                label=f"{st['label']} {tag}",
            )
    _configure_axes(
        ax,
        title="Signal-Dependent On-Resistance: NMOS & PMOS (3-Engine Overlay)",
        xlabel="Input Voltage $V_{IN}$ (V)",
        ylabel="On-Resistance $R_{on}$ ($\\Omega$)",
    )
    ax.legend(fontsize=8.0, ncol=2, loc="upper center", framealpha=0.92)
    p1 = out_dir / "ron_nmos_pmos.svg"
    fig.tight_layout()
    fig.savefig(p1, format="svg")
    plt.close(fig)
    written.append(p1)

    # 2. Rail-to-rail Ron vs Vin for CMOS (TG) and Bootstrapped (BS)
    fig, ax = plt.subplots(figsize=(7.2, 4.4))
    for eng in engines:
        st = ENGINE_STYLES[eng]
        for stype, mfc, alpha, tag in (
            ("cmos", st["color"], 0.92, "CMOS (TG)"),
            ("bs", "white", 0.85, "Bootstrapped (BS)"),
        ):
            r = results[eng][stype].ron
            markevery = max(len(r["vin_v"]) // 9, 1)
            ax.semilogy(
                r["vin_v"],
                r["ron_ohm"],
                color=st["color"],
                linestyle=st["linestyle"],
                marker=st["marker"],
                markerfacecolor=mfc,
                markevery=markevery,
                linewidth=st["linewidth"],
                markersize=st["markersize"],
                alpha=alpha,
                label=f"{st['label']} {tag}",
            )
    _configure_axes(
        ax,
        title="Rail-to-Rail On-Resistance: CMOS (TG) & Bootstrapped (BS)",
        xlabel="Input Voltage $V_{IN}$ (V)",
        ylabel="On-Resistance $R_{on}$ ($\\Omega$)",
    )
    ax.set_ylim(100.0, 2.0e4)
    ax.legend(fontsize=8.0, ncol=2, loc="center right", framealpha=0.92)
    p2 = out_dir / "ron_cmos_bs.svg"
    fig.tight_layout()
    fig.savefig(p2, format="svg")
    plt.close(fig)
    written.append(p2)

    # 3. Channel noise spectral density e_n(f) for NMOS, CMOS, and BS
    fig, ax = plt.subplots(figsize=(7.2, 4.4))
    topo_ls = {"nmos": "-", "cmos": "--", "bs": "-."}
    topo_tag = {"nmos": "NMOS", "cmos": "CMOS", "bs": "BS"}
    for eng in engines:
        st = ENGINE_STYLES[eng]
        for stype in ("nmos", "cmos", "bs"):
            n = results[eng][stype].noise
            f = n["frequency_hz"]
            en_nv = n["noise_v_per_sqrt_hz"] * 1.0e9
            markevery = max(len(f) // 8, 1)
            ax.loglog(
                f,
                en_nv,
                color=st["color"],
                linestyle=topo_ls[stype],
                marker=st["marker"] if stype == "nmos" else None,
                markevery=markevery,
                linewidth=1.8 if eng == "python" else 1.5,
                markersize=4.5,
                alpha=0.88 if stype == "nmos" else 0.72,
                label=f"{st['label']} ({topo_tag[stype]})",
            )
    _configure_axes(
        ax,
        title="Channel Noise Spectral Density at $V_{CM}=0.9$ V (Thermal + 1/f)",
        xlabel="Frequency $f$ (Hz)",
        ylabel="Noise Spectral Density $e_n$ (nV/$\\sqrt{\\mathrm{Hz}}$)",
    )
    ax.legend(fontsize=7.5, ncol=3, loc="lower left", framealpha=0.92)
    p3 = out_dir / "noise_spectrum.svg"
    fig.tight_layout()
    fig.savefig(p3, format="svg")
    plt.close(fig)
    written.append(p3)

    # 4. Flicker corner frequency across all 8 topologies (3-engine grouped bars)
    fig, ax = plt.subplots(figsize=(7.6, 4.4))
    x = np.arange(len(SWITCH_TYPES))
    width = 0.25
    offsets = np.linspace(-width, width, len(engines))
    for off, eng in zip(offsets, engines, strict=True):
        st = ENGINE_STYLES[eng]
        vals = [results[eng][s].noise["flicker_corner_hz"] for s in SWITCH_TYPES]
        ax.bar(
            x + off,
            vals,
            width=width * 0.92,
            color=st["color"],
            alpha=0.88,
            label=st["label"],
        )
    ax.set_yscale("log")
    ax.set_xticks(x)
    ax.set_xticklabels(SWITCH_TYPES, rotation=22, ha="right", fontsize=8.5)
    _configure_axes(
        ax,
        title="Flicker Noise Corner Frequency Across All 8 Switch Topologies",
        xlabel="Switch Topology",
        ylabel="Flicker Corner $f_c$ (Hz)",
    )
    ax.legend(fontsize=8.5, loc="upper left", framealpha=0.92)
    p4 = out_dir / "flicker_corner.svg"
    fig.tight_layout()
    fig.savefig(p4, format="svg")
    plt.close(fig)
    written.append(p4)

    # 5. Parasitics (charge injection V_inj and clock feedthrough V_cf) across all 8 topologies
    fig, ax = plt.subplots(figsize=(7.6, 4.4))
    x = np.arange(len(SWITCH_TYPES))
    py_vinj = [results["python"][s].parasitics["charge"].v_inj_v * 1.0e3 for s in SWITCH_TYPES]
    py_vcf = [
        results["python"][s].parasitics["feedthrough"].v_feedthrough_v * 1.0e3
        for s in SWITCH_TYPES
    ]
    ax.bar(
        x - 0.18,
        py_vinj,
        width=0.34,
        color="#4c78a8",
        alpha=0.78,
        label="Charge Injection $V_{inj}$ (Python)",
    )
    ax.bar(
        x + 0.18,
        py_vcf,
        width=0.34,
        color="#f58518",
        alpha=0.78,
        label="Clock Feedthrough $V_{cf}$ (Python)",
    )
    for eng in engines:
        if eng == "python":
            continue
        st = ENGINE_STYLES[eng]
        eng_vinj = [results[eng][s].parasitics["charge"].v_inj_v * 1.0e3 for s in SWITCH_TYPES]
        eng_vcf = [
            results[eng][s].parasitics["feedthrough"].v_feedthrough_v * 1.0e3
            for s in SWITCH_TYPES
        ]
        ax.plot(
            x - 0.18,
            eng_vinj,
            linestyle="none",
            marker=st["marker"],
            color=st["color"],
            markersize=5.5,
            label=f"{st['label']} $V_{{inj}}$",
        )
        ax.plot(
            x + 0.18,
            eng_vcf,
            linestyle="none",
            marker=st["marker"],
            markerfacecolor="white",
            color=st["color"],
            markersize=5.5,
            label=f"{st['label']} $V_{{cf}}$",
        )
    ax.set_xticks(x)
    ax.set_xticklabels(SWITCH_TYPES, rotation=22, ha="right", fontsize=8.5)
    _configure_axes(
        ax,
        title="Charge Injection & Clock Feedthrough Across All 8 Topologies",
        xlabel="Switch Topology",
        ylabel="Induced Error Voltage (mV)",
    )
    ax.set_ylim(0.0, max(max(py_vinj), max(py_vcf)) * 1.25)
    ax.legend(fontsize=7.8, ncol=2, loc="upper right", framealpha=0.92)
    p5 = out_dir / "parasitics_comparison.svg"
    fig.tight_layout()
    fig.savefig(p5, format="svg")
    plt.close(fig)
    written.append(p5)

    return written


def _serialize_bundle(bundle: TopologyBenchBundle) -> dict[str, Any]:
    return {
        "ron": {
            "ron_min_ohm": bundle.ron["metrics"].ron_min_ohm,
            "ron_max_ohm": bundle.ron["metrics"].ron_max_ohm,
            "ron_at_vcm_ohm": bundle.ron["metrics"].ron_at_vcm_ohm,
            "linearity_error_pct": bundle.ron["metrics"].linearity_error_pct,
        },
        "noise": {
            "flicker_corner_hz": bundle.noise["flicker_corner_hz"],
            "noise_at_1hz_v_per_sqrt_hz": float(bundle.noise["noise_v_per_sqrt_hz"][0]),
            "noise_at_1mhz_v_per_sqrt_hz": float(bundle.noise["noise_v_per_sqrt_hz"][-1]),
        },
        "charge_injection": asdict(bundle.parasitics["charge"]),
        "clock_feedthrough": asdict(bundle.parasitics["feedthrough"]),
    }


def run_three_engine_comparison(
    cfg_base: SwitchConfig | None = None,
    *,
    output_dir: Path | None = None,
    engines: tuple[EngineName, ...] = ("python", "ngspice", "spectre"),
) -> dict[str, Any]:
    """Run all requested engines across all 8 topologies and write curated outputs."""
    base = cfg_base or SwitchConfig()
    out_dir = output_dir or (package_root() / "outputs" / "compare")

    results: dict[EngineName, dict[str, TopologyBenchBundle]] = {}
    with tempfile.TemporaryDirectory(prefix="switch_model_cmp_") as tmp:
        scratch = Path(tmp)
        for eng in engines:
            results[eng] = {}
            for stype in SWITCH_TYPES:
                cfg = replace(base, switch_type=SwitchType(stype))
                results[eng][stype] = _run_engine_for_topology(eng, cfg, scratch)

    ref_bundles = results["python"]
    rel_errors: dict[str, dict[str, dict[str, float]]] = {}
    max_errors: dict[EngineName, float] = {}
    for eng in engines:
        if eng == "python":
            rel_errors[eng] = {}
            max_errors[eng] = 0.0
            continue
        per_topo: dict[str, dict[str, float]] = {}
        worst = 0.0
        for stype in SWITCH_TYPES:
            cfg = replace(base, switch_type=SwitchType(stype))
            errs = _curve_rel_err_pct(results[eng][stype], ref_bundles[stype], cfg)
            per_topo[stype] = errs
            worst = max(worst, max(errs.values()))
        rel_errors[eng] = per_topo
        max_errors[eng] = worst

    summary_rows: dict[EngineName, dict[str, Any]] = {
        eng: _extract_summary_row(eng, results[eng], max_errors[eng]) for eng in engines
    }

    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / "summary.csv"
    json_path = out_dir / "metrics.json"
    write_summary_csv(csv_path, summary_rows)
    plots = render_overlay_plots(results, base, out_dir)

    root = package_root()
    payload: dict[str, Any] = {
        "config": asdict(base),
        "topologies": list(SWITCH_TYPES),
        "summary": summary_rows,
        "max_relative_error_vs_python_pct": max_errors,
        "relative_error_vs_python_pct": rel_errors,
        "engines": {
            eng: {stype: _serialize_bundle(results[eng][stype]) for stype in SWITCH_TYPES}
            for eng in engines
        },
        "artifacts": {
            "summary_csv": str(csv_path.relative_to(root))
            if csv_path.is_relative_to(root)
            else str(csv_path),
            "metrics_json": str(json_path.relative_to(root))
            if json_path.is_relative_to(root)
            else str(json_path),
            "plots": [
                str(p.relative_to(root)) if p.is_relative_to(root) else str(p) for p in plots
            ],
        },
    }
    json_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return payload


def main(argv: list[str] | None = None) -> int:
    """CLI entry point: ``python -m switch_model.compare``."""
    parser = argparse.ArgumentParser(
        description="Run 3-engine MOS switch comparison across all 8 topologies.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=package_root() / "outputs" / "compare",
        help="Output directory for summary.csv, metrics.json, and overlay SVGs.",
    )
    parser.add_argument(
        "--engines",
        nargs="+",
        choices=("python", "ngspice", "spectre"),
        default=["python", "ngspice", "spectre"],
        help="Engines to execute (fail-closed if a requested engine cannot run).",
    )
    args = parser.parse_args(argv)
    payload = run_three_engine_comparison(
        output_dir=args.output_dir,
        engines=tuple(args.engines),
    )
    print("=== Three-Engine Comparison Summary (8 Topologies) ===")
    for eng, row in payload["summary"].items():
        print(
            f"{eng:8s} | NMOS Ron@Vcm={row['nmos_ron_vcm_ohm']:.2f} Ω | "
            f"CMOS Ron@Vcm={row['cmos_ron_vcm_ohm']:.2f} Ω | "
            f"BS Ron={row['bs_ron_vcm_ohm']:.2f} Ω | "
            f"NMOS en@1Hz={row['nmos_en_1hz_nv_rthz']:.4f} nV/rtHz | "
            f"NMOS fc={row['nmos_fc_hz']:.4f} Hz | "
            f"max_err={row['max_rel_err_pct']:.5f}%"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
