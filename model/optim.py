"""Finite-support Wasserstein DRO with day-ahead BESS and scenario recourse.

For scenario cost L_j, the exact finite-support W1 dual is:
 min_{lambda>=0,s} epsilon*lambda + mean_i s_i
 s_i >= L_j - lambda*d(xi_i,xi_j) for every i,j.
Support is the empirical scenarios supplied in the training CSV; this is not
an unrestricted continuous-support Wasserstein ambiguity set.
"""
from __future__ import annotations

from dataclasses import dataclass
from time import perf_counter
import numpy as np
import pandas as pd
from scipy.optimize import milp, Bounds, LinearConstraint
from scipy.sparse import coo_matrix


@dataclass(frozen=True)
class Solution:
    status: str
    objective_aud: float
    lower_bound_aud: float
    mip_gap: float
    runtime_seconds: float
    first_stage: pd.DataFrame
    operation: pd.DataFrame
    network: pd.DataFrame
    # Diagnostics for interpreting identical schedules across DRO radii.
    wasserstein_lambda_aud_per_unit: float | None = None
    scenario_cost_min_aud: float = float("nan")
    scenario_cost_max_aud: float = float("nan")


class ModelError(RuntimeError):
    pass


def solve(config: dict, buses: pd.DataFrame, lines: pd.DataFrame,
          forecast: pd.DataFrame, scenarios: pd.DataFrame, method: str,
          radius: float = 0.0, fixed_battery: pd.DataFrame | None = None,
          vmin: float | None = None, vmax: float | None = None,
          line_limit_factor: float = 1.0) -> Solution:
    """Solve DET/SAA/RO/finite-support W1 DRO with scipy.milp.

    Does not silently relax infeasibility. Scenarios must already match forecast
    time_index and have explicit load/PV/wind normalized realizations.
    """
    assert method in {"det", "saa", "ro", "dro"}
    times = forecast.time_index.tolist()
    T = len(times)
    labels = list(scenarios.scenario_id.drop_duplicates())
    S = len(labels)
    frames = [scenarios.loc[scenarios.scenario_id == key].set_index("time_index").loc[times]
              for key in labels]
    n = len(buses)
    m = len(lines)
    bus_ids = buses.bus.to_list()
    ix_bus = {int(bus): i for i, bus in enumerate(bus_ids)}
    ix_line = [(ix_bus[int(row.from_bus)], ix_bus[int(row.to_bus)]) for row in lines.itertuples()]
    entering = {j: k for k, (_i, j) in enumerate(ix_line)}
    children = {i: [] for i in range(n)}
    for k, (i, _j) in enumerate(ix_line):
        children[i].append(k)
    assert n == m + 1 and len(entering) == n - 1  # radial feeder is an internal contract
    battery = config["battery"]
    pv = config["pv"]
    wind = config["wind"]
    b_ix = ix_bus[int(battery["bus"])]
    pv_ix = ix_bus[int(pv["bus"])]
    wind_ix = ix_bus[int(wind["bus"])]
    dt = float(config["dt_hours"])
    v_lo = float(config["voltage_min_pu"] if vmin is None else vmin)**2
    v_hi = float(config["voltage_max_pu"] if vmax is None else vmax)**2
    coef_v = 2.0/(1000.0 * float(config["base_kv"])**2)

    # Minimal sparse MILP builder: index variables, add equalities/inequalities.
    obj: list[float] = []
    lb: list[float] = []
    ub: list[float] = []
    integral: list[int] = []
    rows: list[dict[int,float]] = []
    row_l: list[float] = []
    row_u: list[float] = []

    def var(lo=-np.inf, hi=np.inf, cost=0.0, integer=False):
        j = len(obj)
        obj.append(float(cost)); lb.append(float(lo)); ub.append(float(hi))
        integral.append(int(integer))
        return j

    def constrain(coeff: dict[int,float], lower=-np.inf, upper=np.inf):
        rows.append(coeff); row_l.append(float(lower)); row_u.append(float(upper))

    def eq(coeff, rhs):
        constrain(coeff, rhs, rhs)

    def le(coeff, rhs):
        constrain(coeff, upper=rhs)

    def ge(coeff, rhs):
        constrain(coeff, lower=rhs)

    def combine(*terms):
        z: dict[int,float] = {}
        for j, val in terms:
            z[j] = z.get(j, 0.0) + float(val)
        return {j: v for j, v in z.items() if v}

    c = [var(0, float(battery["power_kw"]), dt*float(battery["degradation_aud_mwh"])/1000) for _ in times]
    d = [var(0, float(battery["power_kw"]), dt*float(battery["degradation_aud_mwh"])/1000) for _ in times]
    z = [var(0, 1, integer=True) for _ in times]
    energy = [var(float(battery["energy_min_kwh"]), float(battery.get("energy_max_kwh",battery["capacity_kwh"]))) for _ in range(T+1)]
    eq({energy[0]: 1}, float(battery["initial_kwh"]))
    eq({energy[-1]: 1}, float(battery["initial_kwh"]))
    # Optional, explicit day-ahead aggregate shiftable-load response.
    # Positive up/down quantities shift active demand across hours, preserving
    # daily kWh, with uniform participation proportional to each bus base load.
    dr = config.get("demand_response")
    dr_reactive_mode = dr.get("reactive_mode", "p_only") if dr is not None else "p_only"
    if dr_reactive_mode not in {"p_only", "same_power_factor"}:
        raise ModelError(f"Unsupported DR reactive_mode: {dr_reactive_mode}")
    dr_up = []
    dr_down = []
    if dr is not None:
        total_load_kw = float(buses.load_kw.sum())
        allowed = set(int(h) for h in dr["available_hours"])
        for t, time in enumerate(times):
            power = float(dr["flex_fraction"])*total_load_kw*float(forecast.iloc[t].load_multiplier) if int(time) in allowed else 0.0
            fee = dt*float(dr["cost_aud_mwh"])/2000.0
            dr_up.append(var(0,power,cost=fee))
            dr_down.append(var(0,power,cost=fee))
        eq(combine(*((dr_up[t], 1) for t in range(T)),
                   *((dr_down[t], -1) for t in range(T))), 0.0)
    for t in range(T):
        le({c[t]: 1, z[t]: -float(battery["power_kw"])}, 0)
        le({d[t]: 1, z[t]: float(battery["power_kw"])}, float(battery["power_kw"]))
        eq(combine((energy[t+1],1),(energy[t],-1),
                   (c[t],-float(battery["eta_charge"])*dt),
                   (d[t],dt/float(battery["eta_discharge"]))), 0)
        if fixed_battery is not None:
            eq({c[t]: 1}, float(fixed_battery.iloc[t].charge_kw))
            eq({d[t]: 1}, float(fixed_battery.iloc[t].discharge_kw))
            if dr is not None:
                eq({dr_up[t]: 1}, float(fixed_battery.iloc[t].dr_up_kw))
                eq({dr_down[t]: 1}, float(fixed_battery.iloc[t].dr_down_kw))

    # Optional proportional emergency load shedding in scenario recourse.
    unserved_price = config.get("unserved_energy_aud_mwh")
    cost = [var() for _ in labels]
    lam = None
    period = {}
    lineout = {}
    for s, frame in enumerate(frames):
        scen_cost = {cost[s]: 1.0}
        for t, time in enumerate(times):
            profile = frame.iloc[t]
            ref = forecast.iloc[t]
            load_mul = float(profile.load_multiplier)
            if dr is not None:
                # Day-ahead load shifting must not turn positive demand into
                # fictitious generation under any modeled scenario.
                le({dr_down[t]:1}, float(buses.load_kw.sum())*load_mul)
            pv_avail = float(pv["capacity_kw"])*float(profile.pv_pu)
            wind_avail = float(wind["capacity_kw"])*float(profile.wind_pu)
            imp = var(0); exp = var(0)
            shed = var(0, 1) if unserved_price is not None else None
            pv_cut = var(0, pv_avail); wind_cut = var(0, wind_avail)
            period[s,t] = (imp,exp,pv_cut,wind_cut,shed)
            base_price = dt/1000.0
            scen_cost[imp] = -float(ref.buy_aud_mwh)*base_price
            scen_cost[exp] = float(ref.sell_aud_mwh)*base_price
            scen_cost[pv_cut] = -float(config["curtailment_aud_mwh"])*base_price
            scen_cost[wind_cut] = -float(config["curtailment_aud_mwh"])*base_price
            if shed is not None:
                scen_cost[shed] = -float(unserved_price)*base_price*float(buses.load_kw.sum())*load_mul
                if dr is not None:
                    # DR reductions cannot exceed the scenario's served base demand.
                    le({dr_down[t]: 1, shed: float(buses.load_kw.sum())*load_mul},
                       float(buses.load_kw.sum())*load_mul)
            P = [var() for _ in range(m)]
            Q = [var() for _ in range(m)]
            U = [var(v_lo,v_hi) for _ in range(n)]
            lineout[s,t] = (P,Q,U)
            eq({U[ix_bus[int(config["slack_bus"])]]:1}, float(config.get("slack_voltage_pu", 1.0))**2)
            for k, row in enumerate(lines.itertuples()):
                i,j = ix_line[k]
                eq(combine((U[j],1),(U[i],-1),
                           (P[k],coef_v*float(row.r_ohm)),
                           (Q[k],coef_v*float(row.x_ohm))),0)
                limit = float(row.limit_kva)*line_limit_factor
                # Eight-vertex inscribed polygon: safe, tighter than |P|+|Q|<=S.
                for face in range(8):
                    theta = np.pi/8 + face*np.pi/4
                    le({P[k]:np.cos(theta),Q[k]:np.sin(theta)},limit*np.cos(np.pi/8))
            for i, bus in enumerate(buses.itertuples()):
                incoming_p = [(P[entering[i]],1)] if i in entering else [(imp,1),(exp,-1)]
                outgoing_p = [(P[k],-1) for k in children[i]]
                injection = []
                available = 0.0
                if i == pv_ix:
                    injection.append((pv_cut,-1)); available += pv_avail
                if i == wind_ix:
                    injection.append((wind_cut,-1)); available += wind_avail
                if i == b_ix:
                    injection.extend(((d[t],1),(c[t],-1)))
                if shed is not None:
                    injection.append((shed, float(bus.load_kw)*load_mul))
                if dr is not None:
                    share = float(bus.load_kw)/total_load_kw
                    injection.extend(((dr_up[t],-share),(dr_down[t],share)))
                eq(combine(*incoming_p,*outgoing_p,*injection),float(bus.load_kw)*load_mul-available)
                incoming_q = [(Q[entering[i]],1)] if i in entering else []
                outgoing_q = [(Q[k],-1) for k in children[i]]
                if i == ix_bus[int(config["slack_bus"])]:
                    # Slack reactive import is unconstrained here and is implicit.
                    continue
                q_shed = [(shed, float(bus.load_kvar)*load_mul)] if shed is not None else []
                # Optional constant-power-factor DR: shifting active consumption
                # also shifts the corresponding reactive demand at each bus.
                # Under p_only (the original benchmark), DR changes only P.
                q_dr = []
                if dr is not None and dr_reactive_mode == "same_power_factor" and float(bus.load_kw) > 0:
                    share_q = float(bus.load_kvar)/total_load_kw
                    q_dr = [(dr_up[t], -share_q), (dr_down[t], share_q)]
                eq(combine(*incoming_q,*outgoing_q,*q_shed,*q_dr),float(bus.load_kvar)*load_mul)
        eq(scen_cost,0)

    if method == "saa" or method == "det":
        for item in cost: obj[item] += 1.0/S
    elif method == "ro":
        worst = var(cost=1)
        for item in cost: ge({worst:1,item:-1},0)
    else:
        # 1-Wasserstein distance over finite empirical trajectories.
        # Ground metric: mean weighted L1 difference over T and 3 profiles.
        weights = config["wasserstein_metric_weights"]
        vectors = [frame[["load_multiplier","pv_pu","wind_pu"]].to_numpy(dtype=float)
                   for frame in frames]
        dist = np.asarray([
            [sum(float(weights[q])*abs(a[:,q]-b[:,q]).sum()
                 for q in range(3))/(3*T) for b in vectors]
            for a in vectors
        ])
        lam = var(0,cost=radius)
        slack = [var(cost=1.0/S) for _ in labels]
        for i in range(S):
            for j in range(S):
                ge({slack[i]:1, cost[j]:-1, lam:float(dist[i,j])},0)

    mat_r=[];mat_c=[];mat_v=[]
    for r, coeff in enumerate(rows):
        for col, val in coeff.items():
            mat_r.append(r);mat_c.append(col);mat_v.append(val)
    A = coo_matrix((mat_v,(mat_r,mat_c)),shape=(len(rows),len(obj))).tocsr()
    options = {"time_limit":float(config["solver_time_limit_seconds"]),
               "mip_rel_gap":float(config["solver_mip_gap"])}
    tic=perf_counter()
    ans = milp(np.array(obj),integrality=np.array(integral),bounds=Bounds(lb,ub),
               constraints=LinearConstraint(A,row_l,row_u),options=options)
    runtime=perf_counter()-tic
    if ans.status != 0:
        raise ModelError(f"MILP did not reach optimality: status={ans.status}; {ans.message}")
    x = ans.x
    first = pd.DataFrame({"time_index":times,"charge_kw":[x[k] for k in c],
                          "discharge_kw":[x[k] for k in d],
                          "energy_start_kwh":[x[k] for k in energy[:-1]],
                          "energy_end_kwh":[x[k] for k in energy[1:]]})
    if dr is not None:
        first["dr_up_kw"] = [x[j] for j in dr_up]
        first["dr_down_kw"] = [x[j] for j in dr_down]
    operating=[];network=[]
    for s, label in enumerate(labels):
        for t, time in enumerate(times):
            imp,exp,pc,wc,shed=period[s,t]
            p,q,u=lineout[s,t]
            frame=frames[s].iloc[t]
            operating.append({"scenario_id":label,"time_index":time,
                "load_multiplier":float(frame.load_multiplier),
                "pv_available_kw":float(pv["capacity_kw"])*float(frame.pv_pu),
                "wind_available_kw":float(wind["capacity_kw"])*float(frame.wind_pu),
                "pv_curtail_kw":x[pc],"wind_curtail_kw":x[wc],
                "load_shed_fraction":float(x[shed]) if shed is not None else 0.0,
                "unserved_load_kw":float(buses.load_kw.sum())*float(frame.load_multiplier)*(
                    float(x[shed]) if shed is not None else 0.0),
                "grid_import_kw":x[imp],"grid_export_kw":x[exp],
                "scenario_total_cost_aud":x[cost[s]]})
            for k,line in enumerate(lines.itertuples()):
                network.append({"scenario_id":label,"time_index":time,
                    "line":k+1,"from_bus":int(line.from_bus),"to_bus":int(line.to_bus),
                    "p_kw":x[p[k]],"q_kvar":x[q[k]],"v_to_pu":np.sqrt(max(x[u[ix_line[k][1]]],0))})
    scenario_costs = np.asarray([x[j] for j in cost], dtype=float)
    return Solution("optimal",float(ans.fun),float(ans.mip_dual_bound),
                    float(ans.mip_gap), runtime, first,pd.DataFrame(operating),pd.DataFrame(network),
                    None if lam is None else float(x[lam]),
                    float(scenario_costs.min()), float(scenario_costs.max()))
