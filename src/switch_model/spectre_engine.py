"""Cadence Spectre Verilog-A runner for switch-model benches.

Compiles and simulates ``veriloga/configurable_switch.va`` in an NFS-visible
workdir under ``~/.cache/switch_model_spectre`` (Slurm-compatible) using a
shared compiled ``ahdllibdir`` and ``-format nutascii`` so numerical results
are parsed directly from Spectre without post-processing bandages.

Fail-closed policy: raises ``SpectreNotFoundError`` or ``SpectreRunError`` when
Spectre is unavailable, license-blocked, or fails simulation; never fabricates
results or falls back to Python.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from switch_model.config import SwitchConfig, SwitchType
from switch_model.io import (
    align_ron_to_vin_grid,
    linear_voltage_sweep,
    log_frequency_sweep,
    package_root,
)
from switch_model.model import (
    NoiseSimulationResult,
    ParasiticSimulationResult,
    RonSimulationResult,
)
from switch_model.netlist import drive_voltages, switch_kind_id
from switch_model.noise import flicker_corner_from_spectrum
from switch_model.parasitics import (
    ChargeInjectionMetrics,
    ClockFeedthroughMetrics,
    charge_injection,
    clock_feedthrough,
)
from switch_model.ron import extract_ron_metrics

_DUMMY_TYPES = frozenset(
    {
        SwitchType.NMOS_DUMMY,
        SwitchType.PMOS_DUMMY,
        SwitchType.CMOS_DUMMY,
        SwitchType.BS_DUMMY,
    }
)
_CMOS_TYPES = frozenset({SwitchType.CMOS, SwitchType.CMOS_DUMMY})
_VTEST_V = 1.0e-3
_Q_METRIC_SCALE = 1.0e15


class SpectreNotFoundError(RuntimeError):
    """Raised when the ``spectre`` executable is not available."""


class SpectreRunError(RuntimeError):
    """Raised when Cadence Spectre fails (license, AHDL compile, solver, or parse error)."""


@dataclass(frozen=True)
class NutasciiPlot:
    """Single real-valued plot parsed from a Spectre ``-format nutascii`` file."""

    plotname: str
    data: dict[str, NDArray[np.float64]]


@dataclass(frozen=True)
class SpectreNoiseResult:
    """Artifacts from a Spectre noise analysis run."""

    netlist_path: Path
    log_path: Path
    psf_dir: Path


@dataclass(frozen=True)
class SpectreParasiticsResult:
    """Artifacts from a Spectre parasitics bench run."""

    netlist_path: Path
    log_path: Path
    psf_dir: Path


@dataclass(frozen=True)
class SpectreRunResult:
    """Artifacts from a Spectre Ron run."""

    netlist_path: Path
    log_path: Path
    psf_dir: Path


def find_spectre_executable() -> str:
    """Return the Spectre binary path (preferring ``/usr/local/bin/spectre``)."""
    preferred = Path("/usr/local/bin/spectre")
    if preferred.is_file():
        return str(preferred)
    found = shutil.which("spectre")
    if found:
        return found
    raise SpectreNotFoundError(
        "Cadence Spectre not found (/usr/local/bin/spectre or PATH). "
        "Source your Cadence environment before running Spectre, or use --simulator python."
    )


def _format_param(value: float | int) -> str:
    """Format a template parameter for Spectre netlists."""
    if isinstance(value, int):
        return str(value)
    return f"{value:.12g}"


def _absolutize_va_includes(text: str, repo_root: Path) -> str:
    """Replace relative ahdl_include paths with absolute Verilog-A paths."""
    va_switch = (repo_root / "veriloga" / "configurable_switch.va").resolve()
    return text.replace(
        'ahdl_include "../../veriloga/configurable_switch.va"',
        f'ahdl_include "{va_switch}"',
    )


def _spectre_env() -> dict[str, str]:
    """Return subprocess environment for Spectre (inherits caller env, no license injection)."""
    return os.environ.copy()


def _cache_root() -> Path:
    """Return NFS-visible cache directory for Slurm-compatible Spectre runs."""
    base = Path.home() / ".cache" / "switch_model_spectre"
    base.mkdir(parents=True, exist_ok=True)
    return base


def _shared_ahdl_dir() -> Path:
    """Return shared compiled Verilog-A cache directory under NFS home."""
    ahdl = _cache_root() / "ahdl"
    ahdl.mkdir(parents=True, exist_ok=True)
    return ahdl


def _make_shared_workdir(prefix: str) -> tempfile.TemporaryDirectory[str]:
    """Create a temp directory on the NFS-visible home filesystem for Slurm Spectre jobs."""
    return tempfile.TemporaryDirectory(prefix=prefix, dir=_cache_root())


def _merge_status_json(path: Path, update: dict[str, object]) -> None:
    """Merge status key-values into an engine status JSON file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, object] = {}
    if path.is_file():
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            payload = {}
    payload.update(update)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def parse_nutascii(raw_path: Path) -> list[NutasciiPlot]:
    """Parse one or more real-valued plots from a Spectre ``-format nutascii`` file.

    Handles both full-column DC/tran plots and Spectre 24.1 noise nutascii
    outputs where trailing summary variables (e.g., ``out``, ``in``, ``gain``)
    are declared in the header but omitted from value rows.
    """
    if not raw_path.is_file():
        raise SpectreRunError(f"Expected Spectre nutascii output not found: {raw_path}")
    text = raw_path.read_text(encoding="utf-8", errors="replace")
    blocks = text.split("Plotname: ")[1:]
    if not blocks:
        raise SpectreRunError(f"No Plotname sections found in {raw_path}")

    plots: list[NutasciiPlot] = []
    for block in blocks:
        lines = block.splitlines()
        plotname = lines[0].strip()
        nvars = 0
        npts = 0
        var_start = -1
        val_start = -1
        for i, line in enumerate(lines):
            if line.startswith("No. Variables:"):
                nvars = int(line.split(":", 1)[1].strip())
            elif line.startswith("No. Points:"):
                npts = int(line.split(":", 1)[1].strip())
            elif line.startswith("Variables:"):
                var_start = i
            elif line.startswith("Values:"):
                val_start = i
                break
        if nvars <= 0 or npts <= 0 or var_start < 0 or val_start < 0:
            raise SpectreRunError(f"Malformed nutascii plot '{plotname}' in {raw_path}")

        names: list[str] = []
        for k in range(nvars):
            row = lines[var_start + k].replace("Variables:", "", 1).strip().split()
            names.append(row[1])

        records: list[list[float]] = []
        current: list[float] | None = None
        for line in lines[val_start + 1 :]:
            if not line.strip():
                continue
            if not line.startswith("\t"):
                parts = line.strip().split()
                if current is not None:
                    records.append(current)
                current = [float(tok) for tok in parts[1:]]
            else:
                if current is None:
                    raise SpectreRunError(
                        f"Unexpected continuation line in nutascii plot '{plotname}'"
                    )
                current.extend(float(tok) for tok in line.strip().split())
        if current is not None:
            records.append(current)

        if len(records) != npts:
            raise SpectreRunError(
                f"Expected {npts} points in nutascii plot '{plotname}', got {len(records)}"
            )
        ncols = len(records[0])
        if ncols <= 0 or ncols > nvars or any(len(r) != ncols for r in records):
            raise SpectreRunError(
                f"Inconsistent column count in nutascii plot '{plotname}' (declared {nvars})"
            )

        arr = np.asarray(records, dtype=np.float64)
        plots.append(
            NutasciiPlot(
                plotname=plotname,
                data={names[j]: arr[:, j] for j in range(ncols)},
            )
        )
    return plots


def run_spectre_netlist(
    netlist: Path,
    *,
    cwd: Path,
    log_name: str = "spectre.log",
    raw_path: Path | None = None,
    ahdl_dir: Path | None = None,
    format_name: str = "nutascii",
    timeout_s: float = 120.0,
) -> subprocess.CompletedProcess[str]:
    """Execute Cadence Spectre on a rendered netlist."""
    executable = find_spectre_executable()
    cmd = [
        executable,
        str(netlist.resolve()),
        "-format",
        format_name,
        "=log",
        log_name,
    ]
    if raw_path is not None:
        cmd.extend(["-raw", str(raw_path.resolve())])
    if ahdl_dir is not None:
        cmd.extend(["-ahdllibdir", str(ahdl_dir.resolve())])
    return subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=timeout_s,
        check=False,
        env=_spectre_env(),
    )


def _execute_in_nfs_workdir(
    netlist_text: str,
    *,
    stem: str,
    output_dir: Path,
    log_filename: str,
    use_ahdl: bool = True,
    timeout_s: float = 120.0,
) -> tuple[list[NutasciiPlot], Path, Path, Path]:
    """Stage netlist in NFS cache, run Spectre nutascii, archive logs, and parse."""
    logs_dir = output_dir / "logs"
    netlists_dir = logs_dir / "netlists"
    netlists_dir.mkdir(parents=True, exist_ok=True)

    archived_scs = netlists_dir / f"{stem}.scs"
    archived_scs.write_text(netlist_text, encoding="utf-8")
    archived_log = logs_dir / log_filename
    archived_raw = netlists_dir / f"{stem}.raw"

    with _make_shared_workdir(f"sw_sp_{stem}_") as tmp:
        work_dir = Path(tmp)
        work_scs = work_dir / f"{stem}.scs"
        work_raw = work_dir / f"{stem}.raw"
        work_log = work_dir / f"{stem}.log"
        work_scs.write_text(netlist_text, encoding="utf-8")

        completed = run_spectre_netlist(
            work_scs,
            cwd=work_dir,
            log_name=work_log.name,
            raw_path=work_raw,
            ahdl_dir=_shared_ahdl_dir() if use_ahdl else None,
            format_name="nutascii",
            timeout_s=timeout_s,
        )
        log_body = (
            work_log.read_text(encoding="utf-8", errors="replace")
            if work_log.is_file()
            else ""
        )
        archived_log.write_text(
            completed.stdout + completed.stderr + ("\n" + log_body if log_body else ""),
            encoding="utf-8",
        )
        if completed.returncode != 0:
            tail = (log_body or completed.stderr or completed.stdout)[-2000:]
            raise SpectreRunError(
                f"Cadence Spectre failed (exit={completed.returncode}) on {stem}; "
                f"see {archived_log}\n{tail}"
            )
        plots = parse_nutascii(work_raw)
        shutil.copy2(work_raw, archived_raw)
    return plots, archived_scs, archived_log, archived_raw


def render_spectre_ron_netlist(template_path: Path, cfg: SwitchConfig) -> str:
    """Render Spectre Ron DC netlist with VA parameters."""
    repo = package_root()
    text = template_path.read_text(encoding="utf-8")
    vclk, vclk_bar = drive_voltages(cfg)
    noise = cfg.noise
    overrides = {
        "switch_kind": switch_kind_id(cfg),
        "vth_n_v": cfg.vth_n_v,
        "vth_p_v": cfg.vth_p_v,
        "k_n": cfg.k_n,
        "k_p": cfg.k_p,
        "ratio": cfg.ratio,
        "ron_bs_ohm": cfg.ron_bs_ohm,
        "roff_ohm": cfg.roff_ohm,
        "vdd_v": cfg.vdd_v,
        "vclk_v": vclk,
        "vclk_bar_v": vclk_bar,
        "vin_start_v": cfg.sweep.vin_start_v,
        "vin_stop_v": cfg.sweep.vin_stop_v,
        "vin_step_v": (cfg.sweep.vin_stop_v - cfg.sweep.vin_start_v)
        / max(cfg.sweep.vin_points - 1, 1),
        "cgs_f": cfg.cgs_f,
        "cgd_f": cfg.cgd_f,
        "cp1_f": cfg.cp1_f,
        "cp2_f": cfg.cp2_f,
        "cgs_dummy_f": cfg.cgs_dummy_f,
        "cgd_dummy_f": cfg.cgd_dummy_f,
        "en_flicker_1hz_v_per_sqrt_hz": noise.en_flicker_1hz_v_per_sqrt_hz,
        "en_flicker_ef": noise.en_flicker_ef,
        "kf": noise.kf,
        "af": noise.af,
        "enable_noise": 0,
        "vtest_v": _VTEST_V,
    }
    for name, value in overrides.items():
        text = re.sub(
            rf"^parameters\s+{name}=.*$",
            f"parameters {name}={_format_param(value)}",
            text,
            flags=re.MULTILINE,
        )
    return _absolutize_va_includes(text, repo)


def run_spectre_ron(cfg: SwitchConfig, output_dir: Path) -> SpectreRunResult:
    """Run Spectre DC Ron sweep with Verilog-A switch."""
    repo = package_root()
    template = repo / "testbench" / "spectre" / "ron_sweep.scs"
    netlist_text = render_spectre_ron_netlist(template, cfg)
    _, scs_path, log_path, raw_path = _execute_in_nfs_workdir(
        netlist_text,
        stem="ron_sweep",
        output_dir=output_dir,
        log_filename="spectre_ron_sweep.log",
        use_ahdl=True,
    )
    return SpectreRunResult(netlist_path=scs_path, log_path=log_path, psf_dir=raw_path)


def simulate_ron_spectre(cfg: SwitchConfig, output_dir: Path) -> RonSimulationResult:
    """Run Ron sweep in Cadence Spectre (Verilog-A, fail-closed)."""
    from switch_model.ngspice_engine import archive_veriloga_copy

    archive_veriloga_copy(output_dir)
    artifacts = run_spectre_ron(cfg, output_dir)
    plots = parse_nutascii(artifacts.psf_dir)
    plot = plots[0]
    if "dc" not in plot.data or "Vtest:p" not in plot.data:
        raise SpectreRunError(
            f"Missing dc/Vtest:p traces in Spectre Ron output ({sorted(plot.data)})"
        )
    vin_sim = plot.data["dc"]
    i_test = np.abs(plot.data["Vtest:p"])
    ron_sim = np.where(i_test > 1.0e-24, _VTEST_V / np.maximum(i_test, 1.0e-30), cfg.roff_ohm)
    ron_sim = np.clip(ron_sim, 0.0, cfg.roff_ohm)

    vin_ref = linear_voltage_sweep(
        cfg.sweep.vin_start_v,
        cfg.sweep.vin_stop_v,
        cfg.sweep.vin_points,
    )
    ron_ref = align_ron_to_vin_grid(vin_ref, vin_sim, ron_sim)
    metrics = extract_ron_metrics(vin_ref, ron_ref, cfg)

    _merge_status_json(
        output_dir / "logs" / "spectre_engine_status.json",
        {"ron_source": "spectre_va", "raw_path": str(artifacts.psf_dir)},
    )
    fallback_log = output_dir / "logs" / "spectre_ron_fallback.log"
    if fallback_log.is_file():
        fallback_log.unlink()
    return RonSimulationResult(vin_v=vin_ref, ron_ohm=ron_ref, metrics=metrics)


def render_spectre_noise_netlist(template_path: Path, cfg: SwitchConfig) -> str:
    """Render Spectre channel noise netlist with VA parameters."""
    repo = package_root()
    text = template_path.read_text(encoding="utf-8")
    vclk, vclk_bar = drive_voltages(cfg)
    vcm = 0.5 * (cfg.vdd_v + cfg.vss_v)
    noise = cfg.noise
    overrides = {
        "temp_c": noise.temperature_k - 273.15,
        "switch_kind": switch_kind_id(cfg),
        "vth_n_v": cfg.vth_n_v,
        "vth_p_v": cfg.vth_p_v,
        "k_n": cfg.k_n,
        "k_p": cfg.k_p,
        "ratio": cfg.ratio,
        "ron_bs_ohm": cfg.ron_bs_ohm,
        "roff_ohm": cfg.roff_ohm,
        "vdd_v": cfg.vdd_v,
        "vclk_v": vclk,
        "vclk_bar_v": vclk_bar,
        "vin_vcm_v": vcm,
        "cgs_f": cfg.cgs_f,
        "cgd_f": cfg.cgd_f,
        "cp1_f": cfg.cp1_f,
        "cp2_f": cfg.cp2_f,
        "cgs_dummy_f": cfg.cgs_dummy_f,
        "cgd_dummy_f": cfg.cgd_dummy_f,
        "en_white_v_per_sqrt_hz": noise.en_white_v_per_sqrt_hz,
        "en_flicker_1hz_v_per_sqrt_hz": noise.en_flicker_1hz_v_per_sqrt_hz,
        "en_flicker_ef": noise.en_flicker_ef,
        "kf": noise.kf,
        "af": noise.af,
        "enable_noise": 1 if noise.enable_noise else 0,
        "f_start": cfg.sweep.f_start_hz,
        "f_stop": cfg.sweep.f_stop_hz,
        "dec": cfg.sweep.points_per_decade,
    }
    for name, value in overrides.items():
        text = re.sub(
            rf"^parameters\s+{name}=.*$",
            f"parameters {name}={_format_param(value)}",
            text,
            flags=re.MULTILINE,
        )
    return _absolutize_va_includes(text, repo)


def run_spectre_noise(cfg: SwitchConfig, output_dir: Path) -> SpectreNoiseResult:
    """Run Spectre noise analysis with Verilog-A switch."""
    repo = package_root()
    template = repo / "testbench" / "spectre" / "noise_sweep.scs"
    netlist_text = render_spectre_noise_netlist(template, cfg)
    _, scs_path, log_path, raw_path = _execute_in_nfs_workdir(
        netlist_text,
        stem="noise_sweep",
        output_dir=output_dir,
        log_filename="spectre_noise_sweep.log",
        use_ahdl=True,
    )
    return SpectreNoiseResult(netlist_path=scs_path, log_path=log_path, psf_dir=raw_path)


def simulate_noise_spectre(cfg: SwitchConfig, output_dir: Path) -> NoiseSimulationResult:
    """Run Spectre VA noise bench and extract true V/√Hz spectrum (fail-closed)."""
    from switch_model.ngspice_engine import archive_veriloga_copy

    archive_veriloga_copy(output_dir)
    logs_dir = output_dir / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    fallback_log = logs_dir / "spectre_noise_fallback.log"

    artifacts = run_spectre_noise(cfg, output_dir)
    plots = parse_nutascii(artifacts.psf_dir)
    plot = plots[0]
    if "freq" not in plot.data:
        raise SpectreRunError(
            f"Missing freq vector in Spectre noise output ({sorted(plot.data)})"
        )
    freq_sim = plot.data["freq"]
    if "out" in plot.data:
        noise_sim = np.abs(plot.data["out"])
    elif "N1.total" in plot.data:
        total_psd = np.maximum(plot.data["N1.total"], 0.0)
        if "Rload.total" in plot.data:
            total_psd = total_psd + np.maximum(plot.data["Rload.total"], 0.0)
        noise_sim = np.sqrt(total_psd)
    elif not cfg.noise.enable_noise:
        noise_sim = np.zeros_like(freq_sim, dtype=np.float64)
    else:
        raise SpectreRunError(
            f"Missing N1.total/out noise trace in Spectre output ({sorted(plot.data)})"
        )

    frequency_hz = log_frequency_sweep(
        cfg.sweep.f_start_hz,
        cfg.sweep.f_stop_hz,
        cfg.sweep.points_per_decade,
    )
    log_f = np.log10(frequency_hz)
    log_sim = np.log10(np.maximum(freq_sim, 1.0e-30))
    spectrum = np.interp(log_f, log_sim, noise_sim).astype(np.float64)

    result = NoiseSimulationResult(
        frequency_hz=frequency_hz,
        noise_v_per_sqrt_hz=spectrum,
        flicker_corner_hz=flicker_corner_from_spectrum(frequency_hz, spectrum, cfg=cfg),
    )
    _merge_status_json(
        logs_dir / "spectre_engine_status.json",
        {"noise_source": "spectre_va", "raw_path": str(artifacts.psf_dir)},
    )
    if fallback_log.is_file():
        fallback_log.unlink()
    return result


def render_spectre_parasitics_netlist(template_path: Path, cfg: SwitchConfig) -> str:
    """Render Spectre parasitics bench from physical circuit parameters."""
    dv_clk = cfg.vclk_high_v - cfg.vclk_low_v
    replacements = {
        "cgs_f": _format_param(cfg.cgs_f),
        "cgd_f": _format_param(cfg.cgd_f),
        "cp1_f": _format_param(cfg.cp1_f),
        "cp2_f": _format_param(cfg.cp2_f),
        "cgs_dummy_f": _format_param(cfg.cgs_dummy_f),
        "cgd_dummy_f": _format_param(cfg.cgd_dummy_f),
        "cp1_dummy_f": _format_param(cfg.cp1_dummy_f),
        "cp2_dummy_f": _format_param(cfg.cp2_dummy_f),
        "c_load_f": _format_param(cfg.c_load_f),
        "dv_clk_v": _format_param(dv_clk),
        "dummy_charge_split": _format_param(cfg.dummy_charge_split),
        "is_dummy": "1" if cfg.switch_type in _DUMMY_TYPES else "0",
        "is_cmos": "1" if cfg.switch_type in _CMOS_TYPES else "0",
        "clock_mismatch_ratio": _format_param(cfg.clock_mismatch_ratio),
    }
    text = template_path.read_text(encoding="utf-8")
    for key, value in replacements.items():
        text = text.replace(f"PLACEHOLDER_{key.upper()}", value)
    return text


def run_spectre_parasitics(cfg: SwitchConfig, output_dir: Path) -> SpectreParasiticsResult:
    """Run Spectre parasitics DC bench and archive nutascii scalars."""
    repo = package_root()
    template = repo / "testbench" / "spectre" / "parasitics_bench.scs"
    netlist_text = render_spectre_parasitics_netlist(template, cfg)
    _, scs_path, log_path, raw_path = _execute_in_nfs_workdir(
        netlist_text,
        stem="parasitics_bench",
        output_dir=output_dir,
        log_filename="spectre_parasitics.log",
        use_ahdl=False,
    )
    return SpectreParasiticsResult(netlist_path=scs_path, log_path=log_path, psf_dir=raw_path)


def simulate_parasitics_spectre(
    cfg: SwitchConfig, output_dir: Path
) -> ParasiticSimulationResult:
    """Run parasitics via Spectre DC bench (fail-closed; no Python fallback)."""
    logs_dir = output_dir / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    status_path = logs_dir / "spectre_parasitics_status.json"
    fallback_log = logs_dir / "spectre_parasitics_fallback.log"

    artifacts = run_spectre_parasitics(cfg, output_dir)
    plots = parse_nutascii(artifacts.psf_dir)
    data = plots[0].data
    required = ("mq", "mv", "mcf", "matt", "md")
    missing = [name for name in required if name not in data]
    if missing:
        raise SpectreRunError(
            f"Missing parasitic nodes {missing} in Spectre nutascii ({sorted(data)})"
        )

    ref_charge = charge_injection(cfg)
    ref_feed = clock_feedthrough(cfg)
    charge = ChargeInjectionMetrics(
        q_inj_coulomb=float(data["mq"][0]) / _Q_METRIC_SCALE,
        v_inj_v=float(data["mv"][0]),
        cgs_contribution_c=ref_charge.cgs_contribution_c,
        cgd_contribution_c=ref_charge.cgd_contribution_c,
        dummy_reduction_pct=float(data["md"][0]),
    )
    feed = ClockFeedthroughMetrics(
        v_feedthrough_v=float(data["mcf"][0]),
        cgd_f=ref_feed.cgd_f,
        c_load_f=ref_feed.c_load_f,
        attenuation_db=float(data["matt"][0]),
    )
    status_path.write_text(
        json.dumps(
            {"parasitics_source": "spectre_behavioral", "raw_path": str(artifacts.psf_dir)},
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    if fallback_log.is_file():
        fallback_log.unlink()
    return ParasiticSimulationResult(charge=charge, feedthrough=feed)
