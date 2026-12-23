# switch-model

[![License: CC BY 4.0](https://img.shields.io/badge/License-CC%20BY%204.0-green?logo=creativecommons&logoColor=white)](https://creativecommons.org/licenses/by/4.0/)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-3776ab.svg)](https://www.python.org/downloads/)
[![Version](https://img.shields.io/badge/version-0.2.0-blue)](CHANGELOG.md)
[![Simulators](https://img.shields.io/badge/simulators-Python%20%7C%20ngspice%20%7C%20Spectre-blueviolet)](#three-engine-verification-summary)

Three-engine (**Python / ngspice / Cadence Spectre Verilog-A**) configurable MOS switch behavioral models covering all eight topologies (NMOS, PMOS, CMOS transmission gate, bootstrapped, and their dummy-compensated variants), following the chopper-amplifier switch analysis in Zhou et al., *Flicker Noise Analysis on Chopper Amplifier*, IEEE NEWCAS 2021.

- **Model specification:** [docs/MODEL.md](docs/MODEL.md)
- **Bench specifications:** [docs/bench_spec.md](docs/bench_spec.md)
- **Primary paper:** [docs/Flicker_Noise_Analysis_on_Chopper_Amplifier.pdf](docs/Flicker_Noise_Analysis_on_Chopper_Amplifier.pdf)
- **Changelog:** [CHANGELOG.md](CHANGELOG.md) (current: `v0.2.0`)
- **License:** CC BY 4.0 ([LICENSE](LICENSE))

## Why this model?

Ideal zero-impedance switches hide the dominant linearity, noise, and offset error mechanisms in chopper-stabilized amplifiers, switched-capacitor filters, and sample-and-hold front ends:

- **Signal-dependent on-resistance ($R_{\text{on}}$) and cutoff:** Single-device NMOS and PMOS switches exhibit strong $V_{\text{in}}$-dependent $R_{\text{on}}$ and turn off before reaching the opposite supply rail; CMOS transmission gates restore rail-to-rail conduction with residual mid-rail impedance peaking, while bootstrapped (BS) switches hold constant $R_{\text{on}}$.
- **Channel thermal and $1/f$ flicker noise:** Modeling both $4kTR_{\text{on}}$ thermal noise and $1/f^{E_F}$ flicker noise (including Coram current-dependent scaling) quantifies the flicker corner $f_c$ across switch impedances, from $11.3\text{ Hz}$ (PMOS) to $754.5\text{ Hz}$ (BS).
- **Charge injection and clock feedthrough:** Capacitive coupling through $C_{gs}$, $C_{gd}$, $C_{p1}$, and $C_{p2}$ produces signal-node voltage steps ($V_{\text{inj}}$, $V_{\text{cf}}$) and allows direct evaluation of dummy-switch charge steering (50% nominal $V_{\text{inj}}$ reduction) and CMOS clock-mismatch sensitivity.
- **Verified three-engine parity across all 8 topologies:** One parameter set (`SwitchConfig`) drives Python, ngspice behavioral SPICE, and Cadence Spectre 24.1 Verilog-A (`veriloga/configurable_switch.va`) fail-closed with `< 0.002%` worst-case full-curve discrepancy across all 8 topologies and all 3 benches.

> Behavioral macromodels support rapid system-level exploration and cross-simulator consistency checks; they do not replace transistor-level PDK verification for body-effect modulation, velocity saturation, or periodic cyclostationary noise folding.

## Features

| Area | What is included |
| --- | --- |
| **Switch topologies (8)** | `nmos`, `pmos`, `cmos`, `nmos_dummy`, `pmos_dummy`, `cmos_dummy`, `bs`, `bs_dummy` |
| **Non-idealities** | Signal-dependent $R_{\text{on}}(V_{\text{in}})$, thermal + flicker channel noise, charge injection, clock feedthrough |
| **Engines** | `python` (analytic reference), `ngspice` (behavioral SPICE), `spectre` (Cadence Spectre Verilog-A, NFS-cached nutascii, fail-closed) |
| **Benches** | $R_{\text{on}}$ DC sweep, channel noise spectrum (`1 Hz – 1 MHz`), parasitics metrics, 8-topology 3-engine comparison |

## Installation

```bash
cd switch-model
./scripts/install_python.sh
source .venv/bin/activate
pytest
```

## Quick start

```bash
# Run full 3-engine verification across all 8 topologies -> outputs/compare/
python -m switch_model.compare

# Individual per-bench CLIs (python / ngspice / spectre)
python scripts/run_ron.py --switch-type nmos --output-dir outputs/python/nmos
python scripts/run_noise.py --switch-type bs --output-dir outputs/python/bs
python scripts/run_parasitics.py --switch-type nmos_dummy --output-dir outputs/python/nmos_dummy
python scripts/run_compare_switches.py

# Batch all 8 topologies across available engines
./scripts/run_all_simulations.sh --skip-missing
```

### Python API

```python
from switch_model import SwitchConfig, SwitchType, simulate_ron_sweep, simulate_noise

cfg = SwitchConfig(switch_type=SwitchType.CMOS, cgs_f=50e-15, fch_hz=2e3)
ron = simulate_ron_sweep(cfg)
noise = simulate_noise(cfg)
```

## Three-engine verification summary

Default configuration (`VDD=1.8 V`, `Vth,n=0.4 V`, `Vth,p=-0.4 V`, `K_n=2e-5`, `K_p=1.5e-5`, `Ratio=10`, `Ron,BS=200 Ω`, `Cgs=Cgd=Cp1=Cp2=25 fF`, `C_load=1 pF`, `en_flicker@1Hz=50 nV/√Hz`, `T=300 K`; 50-point DC sweep `Vin ∈ [0, 1.8] V` where nearest grid sample to `Vcm=0.9 V` is `0.8816 V`, and 61-point log noise sweep `1 Hz – 1 MHz` biased at exact `Vcm=0.9 V`). Ground-truth CSV: [`outputs/compare/summary.csv`](outputs/compare/summary.csv), full 8-topology sweep JSON: [`outputs/compare/metrics.json`](outputs/compare/metrics.json).

| variant | nmos_ron_vcm_ohm | pmos_ron_vcm_ohm | cmos_ron_vcm_ohm | bs_ron_vcm_ohm | cmos_lin_err_pct | nmos_en_1hz_nv_rthz | nmos_fc_hz | cmos_fc_hz | bs_fc_hz | nmos_v_inj_mv | nmos_dummy_v_inj_mv | nmos_v_cf_mv | max_rel_err_pct |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `python` | 9645.67 | 13841.81 | 5684.45 | 200.00 | 1543.0901 | 51.6302 | 15.0895 | 26.4067 | 754.4761 | 85.7143 | 42.8571 | 41.8605 | 0.00000 |
| `ngspice` | 9645.67 | 13841.81 | 5684.45 | 200.00 | 1543.0901 | 51.6302 | 15.0895 | 26.4067 | 754.4761 | 85.7143 | 42.8571 | 41.8605 | 0.00002 |
| `spectre` | 9645.67 | 13841.81 | 5684.45 | 200.00 | 1543.0901 | 51.6302 | 15.0895 | 26.4066 | 754.4761 | 85.7143 | 42.8571 | 41.8605 | 0.00118 |

Across all 8 topologies (`nmos`, `pmos`, `cmos`, `nmos_dummy`, `pmos_dummy`, `cmos_dummy`, `bs`, `bs_dummy`), all 50 $R_{\text{on}}$ DC sweep points, all 61 noise frequency points (`1 Hz – 1 MHz`), and all parasitic metrics, worst-case relative discrepancy versus Python is **`0.00002%`** for `ngspice` (46+) and **`0.00118%`** for Cadence `Spectre` (24.1 Verilog-A; residual at 1 MHz is the physical RC roll-off of $C_{p2}=25\text{ fF}$ against PMOS $R_{\text{on}}=13.33\text{ k}\Omega$).

## Three-engine overlay plots (`outputs/compare/`)

Curated 1-plot-per-SVG overlays comparing Python, ngspice, and Cadence Spectre Verilog-A:

- **NMOS & PMOS signal-dependent $R_{\text{on}}(V_{\text{in}})$:** [outputs/compare/ron_nmos_pmos.svg](outputs/compare/ron_nmos_pmos.svg)
- **CMOS (TG) & Bootstrapped (BS) rail-to-rail $R_{\text{on}}(V_{\text{in}})$:** [outputs/compare/ron_cmos_bs.svg](outputs/compare/ron_cmos_bs.svg)
- **Channel noise spectral density (`1 Hz – 1 MHz`):** [outputs/compare/noise_spectrum.svg](outputs/compare/noise_spectrum.svg)
- **Flicker corner $f_c$ across all 8 topologies:** [outputs/compare/flicker_corner.svg](outputs/compare/flicker_corner.svg)
- **Charge injection $V_{\text{inj}}$ & clock feedthrough $V_{\text{cf}}$ across all 8 topologies:** [outputs/compare/parasitics_comparison.svg](outputs/compare/parasitics_comparison.svg)

![NMOS and PMOS Ron 3-engine overlay](outputs/compare/ron_nmos_pmos.svg)
![CMOS and BS Ron 3-engine overlay](outputs/compare/ron_cmos_bs.svg)
![Channel noise spectrum 3-engine overlay](outputs/compare/noise_spectrum.svg)
![Flicker corner 3-engine comparison](outputs/compare/flicker_corner.svg)
![Parasitics 3-engine comparison](outputs/compare/parasitics_comparison.svg)

## Project layout

```text
switch-model/
├── CHANGELOG.md
├── LICENSE
├── README.md
├── pyproject.toml
├── docs/
│   ├── MODEL.md
│   ├── README.md
│   ├── bench_spec.md
│   ├── golden_metrics.yaml
│   └── Flicker_Noise_Analysis_on_Chopper_Amplifier.pdf
├── outputs/
│   └── compare/
│       ├── flicker_corner.svg
│       ├── metrics.json
│       ├── noise_spectrum.svg
│       ├── parasitics_comparison.svg
│       ├── ron_cmos_bs.svg
│       ├── ron_nmos_pmos.svg
│       └── summary.csv
├── scripts/
│   ├── compare_engines.py
│   ├── ensure_python_env.sh
│   ├── install_python.sh
│   ├── run_all_simulations.sh
│   ├── run_compare_switches.py
│   ├── run_noise.py
│   ├── run_parasitics.py
│   ├── run_ron.py
│   └── write_summary_report.py
├── src/switch_model/
│   ├── __init__.py
│   ├── cli_helpers.py
│   ├── compare.py
│   ├── config.py
│   ├── io.py
│   ├── metrics.py
│   ├── model.py
│   ├── netlist.py
│   ├── ngspice_engine.py
│   ├── noise.py
│   ├── parasitics.py
│   ├── plotting.py
│   ├── report.py
│   ├── ron.py
│   ├── spectre_engine.py
│   └── spectre_psf.py
├── testbench/
│   ├── ngspice/
│   │   ├── noise_sweep.cir
│   │   ├── parasitics_bench.cir
│   │   └── ron_sweep.cir
│   └── spectre/
│       ├── noise_sweep.scs
│       ├── parasitics_bench.scs
│       └── ron_sweep.scs
├── tests/
└── veriloga/
    ├── configurable_switch.va
    └── configurable_*_switch.va  # 8 topology wrappers
```

## Citation

If you use this work, please cite:

> T. Zhou, Z. Gao, J. Huang, Y. Lu, M. Chen, and Y. Li, "Flicker Noise Analysis on Chopper Amplifier," in *Proc. IEEE Int. New Circuits and Systems Conf. (NEWCAS)*, 2021. DOI: [10.1109/NEWCAS50681.2021.9462742](https://doi.org/10.1109/NEWCAS50681.2021.9462742)

BibTeX and full modeling equations: [docs/MODEL.md](docs/MODEL.md).

## License

CC BY 4.0 — see [LICENSE](LICENSE). Copyright (c) 2026 SJTU-YONGFU-RESEARCH-GRP.
