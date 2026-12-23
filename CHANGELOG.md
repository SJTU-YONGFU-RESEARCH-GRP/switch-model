# Changelog

All notable changes to `switch-model` are documented in this file.

## [0.2.0] - 2026-12-23

### Fixed
- **Verilog-A channel noise physics (`veriloga/configurable_switch.va`):** Replaced mixed voltage/current contributions (`V(in, out) <+ ron * I(in, out)` + `I(in, out) <+ white_noise/flicker_noise`) on branch `(in, out)` with pure admittance form (`I(in, out) <+ V(in, out) / ron`) and dimensionally exact Norton current noise PSDs (`4*k*T/ron`, `(EN_WHITE/ron)^2`, `(EN_FLICKER_1HZ/ron)^2`, `pn_flicker/ron^2`). Previously, the mixed-branch conflict caused Spectre to open-circuit the channel in `.noise` analysis and required Python-anchoring post-processing in `spectre_psf.py`.
- **Spectre DC $R_{\text{on}}$ measurement at $V_{\text{in}} = 0\text{ V}$ (`testbench/spectre/ron_sweep.scs`):** Switched from ground-referenced `Rload` (`0 V / 0 A` indeterminate at `Vin = 0`) to a $1\text{ mV}$ floating differential probe (`Vtest`) with `gmin=1e-15`, directly measuring `Ron(0)` in Spectre without Python fallback.
- **ngspice NMOS/CMOS conductance & solver precision (`src/switch_model/netlist.py`, `testbench/ngspice/ron_sweep.cir`):** Aligned NMOS conductance gating to `(V(clk) > Vth_n) * ((V(clk) - V(in) - Vth_n) > 1e-6)` (removing `max(..., 1e-9)` off-state clamp) and tightened `.options reltol=1e-8`, eliminating the 0.01% CMOS mid-rail discrepancy.
- **Temperature alignment across engines:** Propagated `cfg.noise.temperature_k - 273.15` to ngspice (`.temp`) and Spectre (`opts options temp=...`) so thermal noise matches Python at `300.0 K`.
- **Native SPICE parasitics evaluation (`testbench/ngspice/parasitics_bench.cir`, `testbench/spectre/parasitics_bench.scs`):** Replaced precomputed Python metric literals with native SPICE equations evaluated from physical capacitance and clock parameters.
- **All-8-topology batch coverage (`scripts/run_all_simulations.sh`):** Added previously omitted `pmos_dummy` and `cmos_dummy` topologies.

### Changed
- **Fail-closed Cadence Spectre & ngspice engines (`spectre_engine.py`, `ngspice_engine.py`):** Removed silent Python fallback on simulator/parse failure; added `SpectreRunError` and `NgspiceRunError`. Spectre now stages runs in NFS-visible `~/.cache/switch_model_spectre` (Slurm-compatible), reuses a shared compiled `-ahdllibdir` cache, and parses `-format nutascii` directly.
- **Curated three-engine comparison (`python -m switch_model.compare`):** Generates `outputs/compare/summary.csv` (with `variant` column: `python`, `ngspice`, `spectre`), `outputs/compare/metrics.json`, and 5 single-plot-per-SVG three-engine overlay figures (`ron_nmos_pmos.svg`, `ron_cmos_bs.svg`, `noise_spectrum.svg`, `flicker_corner.svg`, `parasitics_comparison.svg`). Verified worst-case full-curve discrepancy vs Python across all 8 topologies: `0.00002%` (ngspice) and `0.00118%` (Spectre 24.1 Verilog-A).
- **Repository hygiene:** Untracked stale `__pycache__/*.pyc`, `testbench/spectre/*.{log,raw,ahdlSimDB}`, and redundant per-engine `outputs/{python,ngspice,spectre}/` dumps; updated `.gitignore` to retain only curated `outputs/compare/`.

### Added
- `tests/test_three_engines.py` verifying nutascii parsing, fail-closed engine error handling, all-8-topology ngspice parity, real Spectre Verilog-A Ron/noise/parasitics parity (including custom white noise), and curated comparison output generation.
- Updated `README.md` (`Why this model?`, verified 3-engine summary table, curated SVG gallery), `docs/MODEL.md` (shared parameter table, Norton noise derivation, applicability bounds), and `docs/bench_spec.md`.

### Preserved (100% Backward Compatible)
- All 8 switch topologies (`SwitchType` enum) and all 9 Verilog-A files (`veriloga/configurable_switch.va` + 8 wrappers) keep identical module names, port order, and parameter names/defaults.
- All existing Python APIs (`SwitchConfig`, `simulate_ron_sweep`, `simulate_noise`, `simulate_charge_injection`, `simulate_clock_feedthrough`, `compare_engines`, `spectre_psf`) and CLI scripts (`scripts/run_*.py`, `scripts/compare_engines.py`).

## [0.1.0] - 2026-06-05

### Added
- Initial Python macromodel, Verilog-A `configurable_switch.va` + 8 topology wrappers, ngspice and Spectre testbenches, report generators, and baseline unit tests.
