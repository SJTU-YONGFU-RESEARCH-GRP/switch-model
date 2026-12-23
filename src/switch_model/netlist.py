"""Netlist expression helpers shared by ngspice and Spectre renderers."""

from __future__ import annotations

from switch_model.config import SwitchConfig, SwitchType


def switch_kind_id(cfg: SwitchConfig) -> int:
    """Return ``SWITCH_KIND`` integer for Verilog-A / netlist templates."""
    mapping = {
        SwitchType.NMOS: 0,
        SwitchType.PMOS: 1,
        SwitchType.CMOS: 2,
        SwitchType.NMOS_DUMMY: 3,
        SwitchType.BS: 4,
        SwitchType.BS_DUMMY: 5,
        SwitchType.PMOS_DUMMY: 6,
        SwitchType.CMOS_DUMMY: 7,
    }
    return mapping[cfg.switch_type]


def drive_voltages(cfg: SwitchConfig) -> tuple[float, float]:
    """Return (vclk, vclk_bar) for the configured switch topology."""
    if cfg.switch_type in (SwitchType.PMOS, SwitchType.PMOS_DUMMY):
        return cfg.vclk_low_v, cfg.vdd_v - cfg.vclk_low_v
    if cfg.switch_type in (SwitchType.CMOS, SwitchType.CMOS_DUMMY):
        return cfg.vclk_high_v, cfg.vclk_low_v
    return cfg.vclk_high_v, cfg.vclk_low_v


def _nmos_conductance_expr(
    clk: str,
    inp: str,
    *,
    kn: float,
    ratio: float,
    vth_n: float,
    roff: float,
) -> str:
    """NMOS channel conductance matching ``nmos_ron()`` / Verilog-A (no ``max`` floor)."""
    vgs_eff = f"({clk}-{inp}-{vth_n})"
    on = f"({clk}>{vth_n})*({vgs_eff}>1e-6)"
    g_on = f"{kn}*{ratio}*{vgs_eff}"
    g_off = f"{1.0 / roff}"
    return f"({on})*({g_on}) + (1-({on}))*({g_off})"


def _pmos_conductance_expr(
    clk: str,
    inp: str,
    *,
    kp: float,
    ratio: float,
    vth_p: float,
    roff: float,
) -> str:
    """PMOS channel conductance matching ``pmos_ron()`` / Verilog-A (no ``max`` floor)."""
    vgs = f"({clk}-{inp})"
    vgs_eff = f"({vth_p}-{vgs})"
    on = f"({vgs}<{vth_p})*({vgs_eff}>1e-6)"
    g_on = f"{kp}*{ratio}*{vgs_eff}"
    g_off = f"{1.0 / roff}"
    return f"({on})*({g_on}) + (1-({on}))*({g_off})"


def ngspice_ron_probe_expr(cfg: SwitchConfig) -> str:
    """Return ngspice B-source voltage expression for Ron (ohm) vs Vin."""
    roff = cfg.roff_ohm
    kn = cfg.k_n
    kp = cfg.k_p
    ratio = cfg.ratio
    vth_n = cfg.vth_n_v
    vth_p = cfg.vth_p_v
    ron_bs = cfg.ron_bs_ohm

    nmos_g = _nmos_conductance_expr(
        "V(clk)", "V(in)", kn=kn, ratio=ratio, vth_n=vth_n, roff=roff
    )
    pmos_g = _pmos_conductance_expr(
        "V(clk)", "V(in)", kp=kp, ratio=ratio, vth_p=vth_p, roff=roff
    )
    bs_g = f"(V(clk)>{vth_n})*{1.0 / ron_bs} + (V(clk)<={vth_n})*{1.0 / roff}"

    match cfg.switch_type:
        case SwitchType.NMOS | SwitchType.NMOS_DUMMY:
            g_expr = nmos_g
        case SwitchType.PMOS | SwitchType.PMOS_DUMMY:
            g_expr = pmos_g
        case SwitchType.BS | SwitchType.BS_DUMMY:
            g_expr = bs_g
        case SwitchType.CMOS | SwitchType.CMOS_DUMMY:
            # Parallel conductance: g = g_n + g_p (avoid division by zero).
            pmos_cmos = _pmos_conductance_expr(
                "V(clkbar)", "V(in)", kp=kp, ratio=ratio, vth_p=vth_p, roff=roff
            )
            g_expr = f"(({nmos_g}) + ({pmos_cmos}))"
        case _:
            msg = f"Unsupported switch type: {cfg.switch_type}"
            raise ValueError(msg)

    return f"abs(1 / ({g_expr}))"
