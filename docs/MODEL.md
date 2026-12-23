# MOS Switch Behavioral Model Reference (`v0.2.0`)

Deep modeling specification for **switch-model**, aligned with Zhou et al., *Flicker Noise Analysis on Chopper Amplifier*, IEEE NEWCAS 2021, and implemented identically across three simulation engines:

- **Python reference engine:** [`src/switch_model/ron.py`](../src/switch_model/ron.py), [`src/switch_model/noise.py`](../src/switch_model/noise.py), [`src/switch_model/parasitics.py`](../src/switch_model/parasitics.py)
- **ngspice behavioral SPICE:** [`testbench/ngspice/`](../testbench/ngspice/) + [`src/switch_model/ngspice_engine.py`](../src/switch_model/ngspice_engine.py)
- **Cadence Spectre Verilog-A:** [`veriloga/configurable_switch.va`](../veriloga/configurable_switch.va) + [`testbench/spectre/`](../testbench/spectre/) + [`src/switch_model/spectre_engine.py`](../src/switch_model/spectre_engine.py)

## Related documentation

- [bench_spec.md](bench_spec.md) — bench definitions, CLI scripts, and outputs
- [golden_metrics.yaml](golden_metrics.yaml) — paper reference targets (NEWCAS 2021 Table I)
- [Flicker_Noise_Analysis_on_Chopper_Amplifier.pdf](Flicker_Noise_Analysis_on_Chopper_Amplifier.pdf) — primary reference (NEWCAS 2021)

## Citation

```bibtex
@inproceedings{zhou2021flicker,
  title={Flicker Noise Analysis on Chopper Amplifier},
  author={Zhou, Ting and Gao, Zhuo and Huang, Jiajie and Lu, Yewangqing and Chen, Mingyi and Li, Yongfu},
  booktitle={IEEE International New Circuits and Systems Conference (NEWCAS)},
  year={2021},
  doi={10.1109/NEWCAS50681.2021.9462742}
}
```

---

## 1. Switch Topologies & Verilog-A Mapping

All eight topologies share the single base module `veriloga/configurable_switch.va` parameterized by `SWITCH_KIND`, with dedicated thin wrappers preserving legacy port conventions:

| Type | Enum | Paper label | `SWITCH_KIND` | Wrapper path | Port order |
| --- | --- | --- | ---: | --- | --- |
| NMOS | `nmos` | NS | 0 | `veriloga/configurable_nmos_switch.va` | `(in, out, clk, vdd, vss)` |
| PMOS | `pmos` | — | 1 | `veriloga/configurable_pmos_switch.va` | `(in, out, clk, vdd, vss)` |
| CMOS | `cmos` | TG | 2 | `veriloga/configurable_cmos_switch.va` | `(in, out, clk, clk_bar, vdd, vss)` |
| NMOS dummy | `nmos_dummy` | NS-D | 3 | `veriloga/configurable_nmos_dummy_switch.va` | `(in, out, clk, vdd, vss)` |
| Bootstrapped | `bs` | BS | 4 | `veriloga/configurable_bs_switch.va` | `(in, out, clk, vdd, vss)` |
| BS dummy | `bs_dummy` | BS+D | 5 | `veriloga/configurable_bs_dummy_switch.va` | `(in, out, clk, vdd, vss)` |
| PMOS dummy | `pmos_dummy` | PMOS-D | 6 | `veriloga/configurable_pmos_dummy_switch.va` | `(in, out, clk, vdd, vss)` |
| CMOS dummy | `cmos_dummy` | TG-D | 7 | `veriloga/configurable_cmos_dummy_switch.va` | `(in, out, clk, clk_bar, vdd, vss)` |

Base module port order: `configurable_switch(in, out, clk, clk_bar, vdd, vss)`.

---

## 2. Parameter Table

Defaults match `SwitchConfig` (and Zhou et al., NEWCAS 2021 Table I: 25 fF parasitic capacitances, 2 kHz nominal chopping frequency):

| Python field | Verilog-A parameter | Unit | Default | Role |
| --- | --- | --- | ---: | --- |
| `switch_type` | `SWITCH_KIND` | enum / 0..7 | `nmos` (0) | Topology selector |
| `vth_n_v` | `VTH_N_V` | V | `0.4` | NMOS threshold voltage |
| `vth_p_v` | `VTH_P_V` | V | `-0.4` | PMOS threshold voltage (negative) |
| `k_n` | `K_N` | A/V² | `2.0e-5` | NMOS transconductance parameter $\mu_n C_{ox}$ |
| `k_p` | `K_P` | A/V² | `1.5e-5` | PMOS transconductance parameter $\mu_p C_{ox}$ |
| `ratio` | `RATIO` | 1 | `10.0` | Aspect ratio $W/L$ |
| `ron_bs_ohm` | `RON_BS_OHM` | Ω | `200.0` | Constant on-resistance for bootstrapped switches |
| `roff_ohm` | `ROFF_OHM` | Ω | `1.0e12` | Off-state channel resistance |
| `vdd_v`, `vss_v` | `VDD_V` | V | `1.8`, `0.0` | Supply rails (`Vcm = 0.5*(VDD + VSS)`) |
| `vclk_high_v`, `vclk_low_v` | `VCLK_HIGH_V`, `VCLK_LOW_V` | V | `1.8`, `0.0` | Clock swing $\Delta V_{clk} = V_{clk,H} - V_{clk,L}$ |
| `cgs_f`, `cgd_f`, `cp1_f`, `cp2_f` | `CGS_F`, `CGD_F`, `CP1_F`, `CP2_F` | F | `25e-15` | Main switch parasitic capacitances |
| `cgs_dummy_f`, `cgd_dummy_f` | `CGS_DUMMY_F`, `CGD_DUMMY_F` | F | `25e-15` | Dummy switch parasitic capacitances |
| `dummy_charge_split` | `DUMMY_CHARGE_SPLIT` | 1 | `0.5` | Fraction of channel charge absorbed by dummy switch |
| `c_load_f` | `C_LOAD_F` | F | `1.0e-12` | External capacitive load at signal node |
| `clock_mismatch_ratio` | `—` (parasitics bench) | 1 | `0.0` | CMOS parasitic capacitance mismatch factor |
| `noise.en_white_v_per_sqrt_hz` | `EN_WHITE_V_PER_SQRT_HZ` | V/√Hz | `0.0` | Optional white floor override (`0` derives from $4kTR_{\text{on}}$) |
| `noise.en_flicker_1hz_v_per_sqrt_hz` | `EN_FLICKER_1HZ_V_PER_SQRT_HZ` | V/√Hz | `50e-9` | Input-referred $1/f$ noise density at 1 Hz |
| `noise.en_flicker_ef` | `EN_FLICKER_EF` | 1 | `1.0` | Flicker frequency exponent $E_F$ |
| `noise.kf`, `noise.af` | `KF`, `AF` | — | `1e-24`, `1.0` | Coram current-dependent flicker parameters |
| `noise.temperature_k` | `$temperature` (via `temp`) | K | `300.0` | Noise temperature (`temp = 26.85 °C` in SPICE) |

---

## 3. Shared Closed-Form Equations

### 3.1 Signal-Dependent On-Resistance (Paper Fig. 3)

For gate overdrive cutoff margin $\epsilon_v = 10^{-6}\text{ V}$:

- **NMOS (`nmos`, `nmos_dummy`), active-high clock $V_{clk} = V_{clk,H}$:**

$$R_{\text{on},n}(V_{\text{in}}) = \begin{cases} \dfrac{1}{K_n \cdot \text{Ratio} \cdot (V_{clk} - V_{\text{in}} - V_{th,n})}, & V_{clk} > V_{th,n} \text{ and } V_{clk} - V_{\text{in}} - V_{th,n} > \epsilon_v \\[8pt] R_{\text{off}}, & \text{otherwise} \end{cases}$$

- **PMOS (`pmos`, `pmos_dummy`), active-low clock $V_{clk} = V_{clk,L}$:**

$$V_{ov,p} = V_{th,p} - (V_{clk} - V_{\text{in}}) = V_{\text{in}} - V_{clk} - |V_{th,p}|$$

$$R_{\text{on},p}(V_{\text{in}}) = \begin{cases} \dfrac{1}{K_p \cdot \text{Ratio} \cdot V_{ov,p}}, & V_{clk} - V_{\text{in}} < V_{th,p} \text{ and } V_{ov,p} > \epsilon_v \\[8pt] R_{\text{off}}, & \text{otherwise} \end{cases}$$

- **CMOS Transmission Gate (`cmos`, `cmos_dummy`):** Complementary clocks $V_{clk} = V_{clk,H}$, $V_{\overline{clk}} = V_{clk,L}$:

$$R_{\text{on},TG}(V_{\text{in}}) = \left( R_{\text{on},n}^{-1}(V_{\text{in}}, V_{clk}) + R_{\text{on},p}^{-1}(V_{\text{in}}, V_{\overline{clk}}) \right)^{-1}$$

- **Bootstrapped (`bs`, `bs_dummy`):** Constant $R_{\text{on}} = R_{\text{on},BS}$ when $V_{clk} > V_{th,n}$, else $R_{\text{off}}$.

- **Linearity error metric:** Over finite on-state sweep samples ($R_{\text{on}} < 0.5 R_{\text{off}}$):

$$\text{Linearity Error (\%)} = 100 \times \frac{R_{\text{on,max}} - R_{\text{on,min}}}{R_{\text{ref}}}$$

where $R_{\text{ref}} = R_{\text{on},BS}$ (or $R_{\text{on,min}}$ for `bs`).

### 3.2 Channel Thermal & Flicker Noise (Paper Fig. 3)

Biased at common-mode voltage $V_{cm} = \frac{1}{2}(V_{DD} + V_{SS})$ with switch asserted on:

$$e_{n,\text{th}} = \begin{cases} e_{n,\text{white}}, & e_{n,\text{white}} > 0 \\ \sqrt{4 k_B T R_{\text{on}}(V_{cm})}, & e_{n,\text{white}} \le 0 \end{cases}$$

$$e_n(f) = \sqrt{e_{n,\text{th}}^2 + \frac{S_{f,1\text{Hz}}}{f^{E_F}}}, \qquad f_c = \left(\frac{\sqrt{S_{f,1\text{Hz}}}}{e_{n,\text{th}}}\right)^{2 / E_F}$$

where $S_{f,1\text{Hz}} = e_{n,\text{flicker@1Hz}}^2$ when `en_flicker_1hz_v_per_sqrt_hz > 0`, or Coram bias-current flicker $S_{f,1\text{Hz}} = K_F |I_r|^{A_F}$ ($I_r = (V_{\text{in}} - V_{\text{out}}) / R_{\text{on}}$) when `en_flicker_1hz_v_per_sqrt_hz == 0`.

**Verilog-A admittance / Norton equivalence:** `configurable_switch.va` implements the channel strictly in admittance form,

$$I(\text{in}, \text{out}) \mathrel{<+} \frac{V(\text{in}, \text{out})}{R_{\text{on}}} + i_{n,\text{th}} + i_{n,\text{fl}}$$

with Norton current noise PSDs $S_{i,\text{th}} = e_{n,\text{th}}^2 / R_{\text{on}}^2$ ($= 4k_B T / R_{\text{on}}$ by default) and $S_{i,\text{fl}}(f) = S_{f,1\text{Hz}} / (R_{\text{on}}^2 f^{E_F})$. Across $R_{\text{on}} \ll R_{\text{load}}$, the open-circuit output voltage noise PSD equals $e_n^2(f)$ directly with no mixed-branch conflict.

### 3.3 Parasitic Non-Idealities (Paper Fig. 1)

With clock swing $\Delta V_{clk} = V_{clk,H} - V_{clk,L}$ and indicator flags $d \in \{0, 1\}$ (dummy present) and $m \in \{0, 1\}$ (CMOS topology):

- **Charge injection:**

$$Q_{\text{inj}} = (C_{gs} + C_{gd}) \Delta V_{clk} (1 - d \cdot \text{split}), \qquad V_{\text{inj}} = \frac{Q_{\text{inj}}}{C_{gs} + C_{gd} + C_{\text{load}}}$$

- **Clock feedthrough:** Effective overlap and parasitic capacitances scale by $(1 + m \cdot \text{clock\_mismatch\_ratio})$ and include dummy contributions when $d = 1$:

$$C_{\text{load,eff}} = C_{\text{load}} + C_{p1,\text{eff}} + C_{p2,\text{eff}}, \qquad V_{cf} = \frac{C_{gd,\text{eff}}}{C_{gd,\text{eff}} + C_{\text{load,eff}}} \Delta V_{clk}$$

$$\text{Attenuation (dB)} = 20 \log_{10}\!\left(\frac{C_{gd,\text{eff}}}{C_{gd,\text{eff}} + C_{\text{load,eff}}}\right)$$

---

## 4. Physical Applicability Bounds & Known Limitations

1. **Quasi-static triode $R_{\text{on}}$ without body effect or velocity saturation:** Threshold voltages $V_{th,n}$ and $V_{th,p}$ are treated as constants independent of source-bulk voltage $V_{SB}$, and strong-inversion linear conduction is used without subthreshold exponential tail or short-channel mobility degradation. Near cutoff ($V_{\text{in}} \to V_{clk} - V_{th,n}$ for NMOS or $V_{\text{in}} \to V_{clk} + |V_{th,p}|$ for PMOS), $R_{\text{on}}$ grows hyperbolically up to $R_{\text{off}}$; this produces large `linearity_error_pct` on full-rail sweeps for single-transistor NMOS/PMOS switches.
2. **Discrete grid sampling of `ron_at_vcm_ohm`:** On the default 50-point linear sweep `np.linspace(0.0, 1.8, 50)`, $V_{cm} = 0.9\text{ V}$ lies midway between grid indices 24 (`0.88163 V`) and 25 (`0.91837 V`); `extract_ron_metrics` reports index 24 (`9645.67 Ω` for NMOS vs exact `10000.0 Ω` at `0.9000 V`). All three engines align on the identical grid. Noise analysis biases at exact $V_{cm} = 0.9\text{ V}$.
3. **Small-signal stationary noise vs periodic chopper folding:** The channel noise bench computes stationary small-signal PSD at a fixed DC operating point ($V_{cm}$). Periodic cyclostationary noise folding at chopping frequency $f_{ch}$ (`PNOISE` / PSS analysis) is outside the small-signal noise bench scope.
4. **Lumped turn-off charge injection:** Channel charge splitting assumes a constant factor `dummy_charge_split` (default `0.5`) rather than clock-fall-time-dependent dynamic partitioning between source and drain impedances.
5. **High-frequency RC roll-off in Spectre VA noise:** Because `configurable_switch.va` includes physical output parasitic capacitance $C_{p2} = 25\text{ fF}$ on node `out`, Spectre noise exhibits a real pole at $f_p = (2\pi R_{\text{on}} C_{p2})^{-1}$ ($\approx 478\text{ MHz}$ for PMOS at $13.33\text{ k}\Omega$), introducing a physical `-0.00118%` attenuation at $1\text{ MHz}$ relative to the capacitance-free analytic formula.

---

## 5. Python API

```python
from switch_model import SwitchConfig, SwitchType, simulate_ron_sweep, simulate_noise

cfg = SwitchConfig(switch_type=SwitchType.BS, fch_hz=2.0e3)
ron = simulate_ron_sweep(cfg)
noise = simulate_noise(cfg)
```
