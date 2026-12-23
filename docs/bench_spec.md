# Bench specifications

## Benches

| Command / Script | Purpose | Outputs |
| --- | --- | --- |
| `python -m switch_model.compare` | Full 8-topology 3-engine verification & overlays | `outputs/compare/{summary.csv,metrics.json,*.svg}` |
| `scripts/run_ron.py` | $R_{\text{on}}$ vs $V_{\text{in}}$ (signal dependence) | `ron_sweep.csv`, `ron_sweep.svg`, `RON_REPORT.md` |
| `scripts/run_noise.py` | Channel noise spectrum (`1 Hz – 1 MHz`) | `noise_spectrum.csv`, `noise_spectrum.svg`, `NOISE_REPORT.md` |
| `scripts/run_parasitics.py` | Charge injection + clock feedthrough | `switch_metrics.json`, `parasitics_summary.svg`, `PARASITICS_REPORT.md` |
| `scripts/run_compare_switches.py` | All eight topologies (Python reference) | `switch_comparison.json` |
| `scripts/run_all_simulations.sh` | Batch all 8 topologies across available engines | `outputs/<engine>/REPORT.md`, `outputs/REPORT.md` |
| `scripts/write_summary_report.py` | Regenerate summary from existing artifacts | `outputs/<engine>/REPORT.md` |

## Metrics (`switch_metrics.json`)

| Key | Unit | Description |
| --- | --- | --- |
| `ron.ron_min_ohm` | Ω | Minimum on-state $R_{\text{on}}$ in $V_{\text{in}}$ sweep |
| `ron.ron_max_ohm` | Ω | Maximum on-state $R_{\text{on}}$ in $V_{\text{in}}$ sweep |
| `ron.ron_at_vcm_ohm` | Ω | $R_{\text{on}}$ at grid sample closest to $V_{cm}$ |
| `ron.linearity_error_pct` | % | $100 \times (R_{\text{on,max}} - R_{\text{on,min}}) / R_{\text{ref}}$ |
| `noise.flicker_corner_hz` | Hz | Thermal/flicker equality frequency $f_c$ |
| `noise.noise_at_1hz_v_per_sqrt_hz` | V/√Hz | Output channel noise density at $1\text{ Hz}$ |
| `charge_injection.q_inj_coulomb` | C | Net injected charge on turn-off |
| `charge_injection.v_inj_v` | V | Equivalent injection step at signal node |
| `clock_feedthrough.v_feedthrough_v` | V | Capacitive clock feedthrough step at output |
| `clock_feedthrough.attenuation_db` | dB | $20 \log_{10}(C_{gd,\text{eff}} / (C_{gd,\text{eff}} + C_{\text{load,eff}}))$ |

## Engines (Fail-Closed)

| Engine | $R_{\text{on}}$ | Noise | Parasitics | Implementation |
| --- | --- | --- | --- | --- |
| `python` | Analytic | Analytic | Analytic | `src/switch_model/` |
| `ngspice` | Behavioral B-source DC | `.noise` + `.control` $1/f$ | Native `.control` | `testbench/ngspice/*.cir` |
| `spectre` | Verilog-A DC (`Vtest`) | Verilog-A `.noise` | Native DC bench | `veriloga/configurable_switch.va` + `testbench/spectre/*.scs` |

Both `ngspice` and `spectre` are **fail-closed**: if the simulator binary is absent, license-blocked, or fails execution/parsing, the runner raises `NgspiceNotFoundError`/`NgspiceRunError` or `SpectreNotFoundError`/`SpectreRunError` rather than falling back to Python. Cadence Spectre stages runs in NFS-visible `~/.cache/switch_model_spectre` with a shared compiled `-ahdllibdir` cache and `-format nutascii`.

## Cross-engine comparison

```bash
# Curated 3-engine comparison (writes outputs/compare/summary.csv, metrics.json, 5 SVGs)
python -m switch_model.compare

# Optional full per-engine directory batch
./scripts/run_all_simulations.sh --skip-missing
python scripts/compare_engines.py --output-root outputs
```
