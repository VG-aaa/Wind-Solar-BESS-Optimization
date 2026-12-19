"""Run the thesis solver on a small, synthetic radial feeder."""
import argparse
import numpy as np
import pandas as pd
from model.optim import solve


def example():
    buses = pd.DataFrame([(1, 0, 0), (2, 900, 160), (3, 700, 140)],
                         columns=['bus', 'load_kw', 'load_kvar'])
    lines = pd.DataFrame([(1, 2, .4, .2, 1480), (2, 3, .3, .2, 1500)],
                         columns=['from_bus', 'to_bus', 'r_ohm', 'x_ohm', 'limit_kva'])
    h = np.arange(24)
    peak = np.exp(-((h - 19) / 2.6)**2)
    forecast = pd.DataFrame(dict(time_index=h, load_multiplier=.65 + .58 * peak,
                                 pv_pu=np.maximum(0, np.sin(np.pi * (h - 6) / 12)),
                                 wind_pu=.23 + .12 * np.cos(h / 4),
                                 buy_aud_mwh=80 + 170 * peak, sell_aud_mwh=0))
    scenarios = pd.concat([
        forecast.assign(scenario_id=i, load_multiplier=forecast.load_multiplier * factor,
                        wind_pu=forecast.wind_pu * (2 - factor))
        for i, factor in enumerate([.92, 1., 1.08])
    ], ignore_index=True)
    config = dict(base_kv=12.66, slack_bus=1, dt_hours=1., voltage_min_pu=.90,
                  voltage_max_pu=1.10, solver_time_limit_seconds=60, solver_mip_gap=.005,
                  pv=dict(bus=2, capacity_kw=800), wind=dict(bus=3, capacity_kw=400),
                  curtailment_aud_mwh=100, unserved_energy_aud_mwh=10000,
                  wasserstein_metric_weights=[1, 1, 1],
                  battery=dict(bus=3, power_kw=500, capacity_kwh=1000,
                               energy_min_kwh=100, energy_max_kwh=900, initial_kwh=500,
                               eta_charge=.95, eta_discharge=.95, degradation_aud_mwh=5))
    return config, buses, lines, forecast, scenarios


def run(ac=False):
    cfg, buses, lines, fc, scenarios = example()
    for enabled in (False, True):
        if enabled:
            hours = np.argsort(fc.load_multiplier.to_numpy())
            cfg['demand_response'] = dict(available_hours=[*hours[:6], *hours[-6:]],
                                          flex_fraction=.10, cost_aud_mwh=50)
        result = solve(cfg, buses, lines, fc, scenarios, 'dro', radius=.005)
        s = result.first_stage
        np.testing.assert_allclose(s.energy_end_kwh,
                                   s.energy_start_kwh + .95*s.charge_kw - s.discharge_kw/.95,
                                   atol=1e-5)
        np.testing.assert_allclose(s.energy_end_kwh.iloc[-1], 500, atol=1e-5)
        if enabled:
            np.testing.assert_allclose(s.dr_up_kw.sum(), s.dr_down_kw.sum(), atol=1e-5)
        ens = result.operation.groupby('scenario_id').unserved_load_kw.sum()
        print(f'DR={enabled} | objective AUD {result.objective_aud:.2f} | '
              f'ENS by scenario (kWh) {ens.round(2).abs().tolist()}')
        if ac:
            from model.opendss import replay
            strict = dict(cfg, voltage_min_pu=.95, voltage_max_pu=1.05)
            checks = replay(strict, buses, lines, s, result.operation)
            print(f'AC snapshots passing: {checks.ac_feasible.sum()} / {len(checks)}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ac', action='store_true', help='Replay with OpenDSSDirect.py')
    run(parser.parse_args().ac)
