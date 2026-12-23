"""Three-engine parity tests across Python, ngspice, and Cadence Spectre Verilog-A."""

from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
import pytest

from switch_model.compare import SWITCH_TYPES, run_three_engine_comparison
from switch_model.config import SwitchConfig, SwitchNoiseConfig, SwitchType
from switch_model.model import simulate_noise, simulate_parasitics, simulate_ron_sweep
from switch_model.ngspice_engine import (
    NgspiceNotFoundError,
    NgspiceRunError,
    find_ngspice_executable,
    simulate_noise_ngspice,
    simulate_parasitics_ngspice,
    simulate_ron_ngspice,
)
from switch_model.spectre_engine import (
    SpectreNotFoundError,
    SpectreRunError,
    find_spectre_executable,
    parse_nutascii,
    simulate_noise_spectre,
    simulate_parasitics_spectre,
    simulate_ron_spectre,
)


def _has_ngspice() -> bool:
    try:
        find_ngspice_executable()
        return True
    except NgspiceNotFoundError:
        return False


def _has_spectre() -> bool:
    try:
        find_spectre_executable()
        return True
    except SpectreNotFoundError:
        return False


def test_parse_nutascii_handles_noise_partial_columns(tmp_path: Path) -> None:
    """Parser should handle Spectre 24.1 noise nutascii omitting trailing summary cols."""
    raw = tmp_path / "noise.raw"
    raw.write_text(
        "Title: noise test\n"
        "Plotname: Noise Analysis `noise': freq = (1 Hz -> 10 Hz)\n"
        "Flags: real\n"
        "No. Variables:        9\n"
        "No. Points:       2\n"
        "Variables:\t0\tfreq\tHz\n"
        "\t\t1\tN1.flicker\tV^2/Hz\n"
        "\t\t2\tN1.thermal\tV^2/Hz\n"
        "\t\t3\tN1.total\tV^2/Hz\n"
        "\t\t4\tRload.rn\tV^2/Hz\n"
        "\t\t5\tRload.total\tV^2/Hz\n"
        "\t\t6\tout\tV/sqrt(Hz)\n"
        "\t\t7\tin\tV/sqrt(Hz)\n"
        "\t\t8\tgain\tV/V\n"
        "Values:\n"
        " 0\t1\t2.5e-15\t1.65e-16\n"
        "\t2.665e-15\t1.65e-24\t1.65e-24\n"
        " 1\t10\t2.5e-16\t1.65e-16\n"
        "\t4.15e-16\t1.65e-24\t1.65e-24\n",
        encoding="utf-8",
    )
    plots = parse_nutascii(raw)
    assert len(plots) == 1
    assert np.allclose(plots[0].data["freq"], [1.0, 10.0])
    assert np.allclose(plots[0].data["N1.total"], [2.665e-15, 4.15e-16])
    assert "out" not in plots[0].data


def test_spectre_engine_fails_closed_when_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Missing Spectre executable must raise SpectreNotFoundError (no Python fallback)."""
    monkeypatch.setattr(Path, "is_file", lambda self: False)
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    cfg = SwitchConfig(switch_type=SwitchType.NMOS)
    with pytest.raises(SpectreNotFoundError):
        find_spectre_executable()
    with pytest.raises(SpectreNotFoundError):
        simulate_ron_spectre(cfg, tmp_path)


def test_ngspice_engine_fails_closed_on_bad_binary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Failing ngspice execution must raise NgspiceRunError (no Python fallback)."""
    monkeypatch.setattr(
        "switch_model.ngspice_engine.find_ngspice_executable",
        lambda: "/bin/false",
    )
    cfg = SwitchConfig(switch_type=SwitchType.NMOS)
    with pytest.raises(NgspiceRunError):
        simulate_noise_ngspice(cfg, tmp_path)
    with pytest.raises(NgspiceRunError):
        simulate_parasitics_ngspice(cfg, tmp_path)


def test_spectre_engine_fails_closed_on_bad_binary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Failing Spectre execution must raise SpectreRunError (no Python fallback)."""
    monkeypatch.setattr(
        "switch_model.spectre_engine.find_spectre_executable",
        lambda: "/bin/false",
    )
    cfg = SwitchConfig(switch_type=SwitchType.NMOS)
    with pytest.raises(SpectreRunError):
        simulate_ron_spectre(cfg, tmp_path)
    with pytest.raises(SpectreRunError):
        simulate_noise_spectre(cfg, tmp_path)
    with pytest.raises(SpectreRunError):
        simulate_parasitics_spectre(cfg, tmp_path)


@pytest.mark.skipif(not _has_ngspice(), reason="ngspice not installed")
@pytest.mark.parametrize("switch_type", list(SwitchType))
def test_ngspice_all_eight_topologies_within_one_percent(
    tmp_path: Path, switch_type: SwitchType
) -> None:
    """ngspice Ron, noise, and parasitics match Python within 0.1% across all 8 topologies."""
    cfg = SwitchConfig(switch_type=switch_type)
    py_r = simulate_ron_sweep(cfg)
    ng_r = simulate_ron_ngspice(cfg, tmp_path / switch_type.value)
    mask = py_r["ron_ohm"] < cfg.roff_ohm * 0.5
    ron_err = float(
        np.max(np.abs(ng_r["ron_ohm"][mask] - py_r["ron_ohm"][mask]) / py_r["ron_ohm"][mask])
    )
    assert ron_err < 1.0e-3

    py_n = simulate_noise(cfg)
    ng_n = simulate_noise_ngspice(cfg, tmp_path / switch_type.value)
    ng_interp = np.interp(
        py_n["frequency_hz"], ng_n["frequency_hz"], ng_n["noise_v_per_sqrt_hz"]
    )
    noise_err = float(
        np.max(np.abs(ng_interp - py_n["noise_v_per_sqrt_hz"]) / py_n["noise_v_per_sqrt_hz"])
    )
    assert noise_err < 1.0e-3
    assert ng_n["flicker_corner_hz"] == pytest.approx(py_n["flicker_corner_hz"], rel=1.0e-3)

    py_p = simulate_parasitics(cfg)
    ng_p = simulate_parasitics_ngspice(cfg, tmp_path / switch_type.value)
    assert ng_p["charge"].q_inj_coulomb == pytest.approx(py_p["charge"].q_inj_coulomb, rel=1.0e-5)
    assert ng_p["feedthrough"].v_feedthrough_v == pytest.approx(
        py_p["feedthrough"].v_feedthrough_v, rel=1.0e-5
    )


@pytest.mark.skipif(not _has_spectre(), reason="Cadence Spectre not installed")
@pytest.mark.parametrize(
    "switch_type",
    [SwitchType.NMOS, SwitchType.PMOS, SwitchType.CMOS, SwitchType.BS],
)
def test_spectre_va_ron_noise_parasitics_parity(
    tmp_path: Path, switch_type: SwitchType
) -> None:
    """Real Spectre Verilog-A Ron, true thermal+1/f noise, and parasitics match Python < 0.1%."""
    cfg = SwitchConfig(switch_type=switch_type)
    py_r = simulate_ron_sweep(cfg)
    sp_r = simulate_ron_spectre(cfg, tmp_path / switch_type.value)
    mask = py_r["ron_ohm"] < cfg.roff_ohm * 0.5
    ron_err = float(
        np.max(np.abs(sp_r["ron_ohm"][mask] - py_r["ron_ohm"][mask]) / py_r["ron_ohm"][mask])
    )
    assert ron_err < 1.0e-3
    # Verify Vin=0 is measured natively by Vtest without ROFF artifact
    if switch_type in (SwitchType.NMOS, SwitchType.CMOS, SwitchType.BS):
        assert sp_r["ron_ohm"][0] == pytest.approx(py_r["ron_ohm"][0], rel=1.0e-4)

    py_n = simulate_noise(cfg)
    sp_n = simulate_noise_spectre(cfg, tmp_path / switch_type.value)
    noise_err = float(
        np.max(
            np.abs(sp_n["noise_v_per_sqrt_hz"] - py_n["noise_v_per_sqrt_hz"])
            / py_n["noise_v_per_sqrt_hz"]
        )
    )
    assert noise_err < 1.0e-3
    assert sp_n["flicker_corner_hz"] == pytest.approx(py_n["flicker_corner_hz"], rel=1.0e-3)

    py_p = simulate_parasitics(cfg)
    sp_p = simulate_parasitics_spectre(cfg, tmp_path / switch_type.value)
    assert sp_p["charge"].q_inj_coulomb == pytest.approx(py_p["charge"].q_inj_coulomb, rel=1.0e-5)
    assert sp_p["feedthrough"].v_feedthrough_v == pytest.approx(
        py_p["feedthrough"].v_feedthrough_v, rel=1.0e-5
    )


@pytest.mark.skipif(not _has_spectre(), reason="Cadence Spectre not installed")
def test_spectre_va_custom_white_noise_parity(tmp_path: Path) -> None:
    """Spectre VA custom white-noise floor matches Python (verifies Norton PSD scaling)."""
    cfg = SwitchConfig(
        switch_type=SwitchType.BS,
        noise=SwitchNoiseConfig(
            en_white_v_per_sqrt_hz=15.0e-9,
            en_flicker_1hz_v_per_sqrt_hz=40.0e-9,
        ),
    )
    py_n = simulate_noise(cfg)
    sp_n = simulate_noise_spectre(cfg, tmp_path / "bs_white")
    rel = float(
        np.max(
            np.abs(sp_n["noise_v_per_sqrt_hz"] - py_n["noise_v_per_sqrt_hz"])
            / py_n["noise_v_per_sqrt_hz"]
        )
    )
    assert rel < 1.0e-3


def test_python_only_comparison_writes_curated_artifacts(tmp_path: Path) -> None:
    """Comparison runner produces summary.csv, metrics.json, and 5 SVGs."""
    payload = run_three_engine_comparison(output_dir=tmp_path, engines=("python",))
    assert (tmp_path / "summary.csv").is_file()
    assert (tmp_path / "metrics.json").is_file()
    assert len(payload["topologies"]) == len(SWITCH_TYPES) == 8
    svgs = sorted(p.name for p in tmp_path.glob("*.svg"))
    assert len(svgs) == 5
