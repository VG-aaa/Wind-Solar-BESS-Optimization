# Study design and result definitions

[Back to the project](README.md)

## From regional profiles to feeder schedules

The study scales historical AEMO load, wind and solar profiles to a controlled IEEE 33-bus case. These are simulated feeder outcomes. The dates refer to study days, and the shortfalls do not represent recorded customer outages.

For each target date, the schedule uses 60 historical training days followed by 15 reserved days. The day immediately before the target is excluded to avoid using an incomplete day at the 18:00 decision time. The radius remains fixed throughout. The 244 matched dates run from 21 December 2025 to 31 August 2026 with gaps.

| Parameter | Main experiment |
|---|---|
| Feeder | 12.66 kV, source at 1.05 p.u., assumed 7,200 kVA per branch |
| Solar / wind | 1,114.5 kW at bus 18 / 743 kW at bus 30 |
| Battery at bus 30 | 500 kW, 1,000 kWh, 100–900 kWh operating range |
| Battery state | 500 kWh at both endpoints, 95% efficiency each way |
| Demand response | Six highest and six lowest forecast load hours, up to 10% of hourly forecast demand, zero net daily shift |
| Charges in AUD/MWh | 50 for shifted energy, 5 for battery throughput, 100 for curtailment, 10,000 for ENS |

## Scheduling and verification

The mixed-integer model selects a common day-ahead battery schedule and optional load shifts. For each scenario it balances power through grid exchange, renewable curtailment and, when necessary, unserved demand. Linearised radial power flow uses a 0.90–1.10 p.u. scheduling band and an inscribed polygon for branch limits.

The solver supports four criteria. Deterministic scheduling uses a single nominal trajectory. Sample average approximation averages scenario costs, and robust optimisation takes the maximum. DRO allows probability to move among the supplied trajectories subject to the Wasserstein budget. For scenario costs L, distances d and radius ρ, the dual minimises:

```text
ρ λ + mean(s)
subject to λ ≥ 0 and s[i] ≥ L[j] − λ d[i,j] for every pair i,j
```

Battery and load-shift charges enter separately. The test holds the day-ahead plan fixed. OpenDSS then evaluates balanced three-phase snapshots. A strict pass requires all 24 hours to meet 0.95–1.05 p.u. and branch loading at or below 100%, with tolerance 0.000001. This stricter band and AC losses can expose constraints that the scheduling model misses.

## Data dictionary

The public extract contains 2,928 rows from the main experiment (244 days × 4 methods × 3 configurations). Each key is unique. No seasonal, pilot or ageing-extension rows enter the comparison.

| Column | Definition |
|---|---|
| date | Target date in ISO format |
| method | det, saa, ro or dro, in the order described above |
| case | base = no storage or DR, bess = battery only, bess_dr = same battery plus DR |
| ens_kwh | Daily unserved energy, with values up to 0.00001 kWh treated as zero for event counts |
| cost_aud | Daily model cost including the ENS penalty and applicable flexibility charges |
| ac_pass | 1 for a strict AC pass, 0 otherwise. Full supply is tested separately. |

The extract uses the main storage-disabled case and the two demand-response variants. It retains the daily ENS, analysis cost and normalised strict AC flag from the experiment outputs. Values are stored to ten decimal places.

Total ENS falls from 9,204.03 to 1,901.45 kWh. The percentage uses the unrounded totals, dividing the difference by the battery-only total. This avoids dividing by zero on days without shortfalls.

## Technical references

- [AEMO NEMWeb](https://nemweb.com.au/) for historical market inputs.
- [MATPOWER case33bw](https://github.com/MATPOWER/matpower/blob/master/data/case33bw.m) for the radial benchmark based on Baran and Wu.
- [SciPy mixed-integer linear programming](https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.milp.html) and [OpenDSSDirect.py](https://dss-extensions.org/OpenDSSDirect.py/) for the computational tools.
