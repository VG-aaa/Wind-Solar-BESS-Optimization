"""Independent, balanced three-phase AC check via OpenDSSDirect.py.

Only reads decisions made by the optimizer; SOC remains in optimization code.
Loads and PV/wind/BESS are equivalent fixed P/Q injections for each snapshot.
Requires `pip install opendssdirect.py` on an internet-connected computer.
"""
from __future__ import annotations
import numpy as np
import pandas as pd


def replay(config: dict, buses: pd.DataFrame, lines: pd.DataFrame,
           first: pd.DataFrame, operation: pd.DataFrame) -> pd.DataFrame:
    from opendssdirect import dss
    kv=float(config["base_kv"])
    dss.Basic.ClearAll()
    # Match the optimizer's fixed substation voltage setpoint exactly.
    substation_pu=float(config.get("slack_voltage_pu", 1.0))
    dss.Text.Command(f"New Circuit.IEEE33 basekv={kv} pu={substation_pu} phases=3 bus1=1")
    dss.Text.Command("Set controlmode=off")
    for k, line in enumerate(lines.itertuples(),1):
        r=float(line.r_ohm);x=float(line.x_ohm)
        dss.Text.Command(
            f"New Line.L{k} bus1={int(line.from_bus)} bus2={int(line.to_bus)} "
            f"phases=3 length=1 units=km r1={r} x1={x} r0={r} x0={x} c1=0 c0=0"
        )
    for row in buses.itertuples():
        dss.Text.Command(
            f"New Load.N{int(row.bus)} bus1={int(row.bus)} phases=3 conn=wye "
            f"model=1 kv={kv} kW={float(row.load_kw)} kvar={float(row.load_kvar)}"
        )
    for key in ("pv", "wind"):
        rating = float(config[key]["capacity_kw"])
        dss.Text.Command(f"New Generator.{key} bus1={config[key]['bus']} phases=3 "
                         f"conn=wye kv={kv} kVA={rating} kW=0 kvar=0 model=1")
    bbus=int(config["battery"]["bus"])
    dss.Text.Command(f"New Load.BESS_CH bus1={bbus} phases=3 conn=wye "
                     f"model=1 kv={kv} kW=0 kvar=0")
    if float(config['battery']['power_kw']) > 0:
        dss.Text.Command(f"New Generator.BESS_DIS bus1={bbus} phases=3 conn=wye "
                         f"kv={kv} kVA={float(config['battery']['power_kw'])} "
                         f"kW=0 kvar=0 model=1")
    dss.Text.Command(f"Set voltagebases=[{kv}]")
    dss.Text.Command("CalcVoltageBases")
    lookup=first.set_index("time_index")
    dr_config = config.get("demand_response") or {}
    dr_reactive_mode = dr_config.get("reactive_mode", "p_only")
    if dr_reactive_mode not in {"p_only", "same_power_factor"}:
        raise ValueError(f"Unsupported DR reactive_mode: {dr_reactive_mode}")
    records=[]
    for row in operation.itertuples(index=False):
        t=row.time_index
        batt=lookup.loc[t]
        dr_net = float(batt.dr_up_kw-batt.dr_down_kw) if 'dr_up_kw' in first.columns else 0.0
        served = 1.0 - float(row.load_shed_fraction)
        total_load_kw = float(buses.load_kw.sum())
        for bus in buses.itertuples(index=False):
            active_kw = float(bus.load_kw)*(row.load_multiplier*served+dr_net/total_load_kw)
            reactive_kvar = float(bus.load_kvar)*row.load_multiplier*served
            if dr_reactive_mode == "same_power_factor" and float(bus.load_kw) > 0:
                reactive_kvar += float(bus.load_kvar)*dr_net/total_load_kw
            dss.Text.Command(f"Edit Load.N{int(bus.bus)} "
                             f"kW={active_kw:.10g} "
                             f"kvar={reactive_kvar:.10g}")
        dss.Text.Command(f"Edit Generator.pv kW={row.pv_available_kw-row.pv_curtail_kw:.10g}")
        dss.Text.Command(f"Edit Generator.wind kW={row.wind_available_kw-row.wind_curtail_kw:.10g}")
        dss.Text.Command(f"Edit Load.BESS_CH kW={float(batt.charge_kw):.10g}")
        if float(config["battery"]["power_kw"]) > 0:
            dss.Text.Command(f"Edit Generator.BESS_DIS kW={float(batt.discharge_kw):.10g}")
        dss.Solution.Solve()
        if not dss.Solution.Converged():
            raise RuntimeError(f"OpenDSS failed: scenario={row.scenario_id}, time={t}")
        pu=np.asarray(dss.Circuit.AllBusMagPu(),dtype=float)
        if not np.all(np.isfinite(pu)):
            raise RuntimeError("Non-finite OpenDSS voltage magnitude")
        overload=[]
        for k, line in enumerate(lines.itertuples(),1):
            dss.Circuit.SetActiveElement(f"Line.L{k}")
            pq=dss.CktElement.Powers()
            # Three phase terminal apparent power = |sum(P_phase+jQ_phase)|.
            kva=abs(sum(complex(pq[2*i],pq[2*i+1]) for i in range(3)))
            overload.append(kva/float(line.limit_kva))
        loss=dss.Circuit.Losses()[0]/1000.0
        minpu=float(pu.min());maxpu=float(pu.max());max_ratio=float(max(overload))
        records.append({"scenario_id":row.scenario_id,"time_index":t,
                        "ac_min_voltage_pu":minpu,"ac_max_voltage_pu":maxpu,
                        "ac_max_line_loading_pu":max_ratio,"ac_loss_kw":float(loss),
                        "ac_feasible":bool(minpu>=float(config["voltage_min_pu"])-1e-6
                           and maxpu<=float(config["voltage_max_pu"])+1e-6
                           and max_ratio<=1+1e-6)})
    return pd.DataFrame(records)
