#!/usr/bin/env python3
"""Ron versus Vin sweep for MOS switch macromodels."""

from __future__ import annotations

import argparse
from pathlib import Path

from switch_model.cli_helpers import (
    add_noise_args,
    add_output_args,
    add_simulator_args,
    add_switch_args,
    build_switch_config,
    resolve_engine_label,
)
from switch_model.io import write_ron_csv
from switch_model.metrics import build_switch_metrics, write_metrics_json
from switch_model.model import simulate_ron_sweep
from switch_model.ngspice_engine import (
    NgspiceNotFoundError,
    NgspiceRunError,
    archive_veriloga_copy,
    simulate_ron_ngspice,
)
from switch_model.plotting import plot_ron_sweep
from switch_model.report import refresh_reports_after_bench, write_ron_report
from switch_model.spectre_engine import (
    SpectreNotFoundError,
    SpectreRunError,
    simulate_ron_spectre,
)


def main() -> None:
    """Run Ron sweep and write CSV, SVG, metrics, and report."""
    parser = argparse.ArgumentParser(description="MOS switch Ron testbench.")
    add_switch_args(parser)
    add_noise_args(parser)
    add_simulator_args(parser)
    add_output_args(parser)
    args = parser.parse_args()

    cfg = build_switch_config(args)
    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    try:
        if args.simulator == "python":
            result = simulate_ron_sweep(cfg)
        elif args.simulator == "ngspice":
            archive_veriloga_copy(out_dir)
            result = simulate_ron_ngspice(cfg, out_dir)
        elif args.simulator == "spectre":
            result = simulate_ron_spectre(cfg, out_dir)
        else:
            raise ValueError(f"Unknown simulator: {args.simulator}")
    except (NgspiceNotFoundError, NgspiceRunError, SpectreNotFoundError, SpectreRunError) as exc:
        raise SystemExit(str(exc)) from exc

    engine = resolve_engine_label(args.simulator)
    ron_source = args.simulator
    if args.simulator == "spectre":
        if (out_dir / "logs" / "spectre_ron_fallback.log").is_file():
            ron_source = "python_fallback"
        else:
            ron_source = "spectre_va"
    elif args.simulator == "ngspice":
        ron_source = "ngspice_behavioral"
    write_ron_csv(out_dir / "ron_sweep.csv", result["vin_v"], result["ron_ohm"])
    plot_ron_sweep(
        result["vin_v"],
        result["ron_ohm"],
        out_dir / "ron_sweep.svg",
        title=f"Signal-dependent Ron ({engine})",
        switch_type=cfg.switch_type.value,
    )
    write_metrics_json(
        out_dir / "switch_metrics.json",
        build_switch_metrics(
            cfg,
            ron=result,
            engine=args.simulator,
            ron_source=ron_source,
        ),
    )
    write_ron_report(
        out_dir / "RON_REPORT.md",
        switch_type=cfg.switch_type.value,
        ron_min_ohm=result["metrics"].ron_min_ohm,
        ron_max_ohm=result["metrics"].ron_max_ohm,
        linearity_error_pct=result["metrics"].linearity_error_pct,
    )
    for report_path in refresh_reports_after_bench(out_dir, switch_type=cfg.switch_type.value):
        print(f"Updated {report_path}")
    print(f"Wrote Ron results to {out_dir}")


if __name__ == "__main__":
    main()
