# Wind, solar and battery dispatch on a 33-bus feeder

**Master’s research project** · Power systems · Python · SciPy / HiGHS · OpenDSS

Can shifting demand reduce supply shortfalls without installing a larger battery? I tested this question on the IEEE 33-bus distribution feeder using historical operating profiles from the Australian Energy Market Operator (AEMO).

With the same **500 kW / 1 MWh battery** and the same scheduling method, adding demand response (DR) reduced total energy not supplied (ENS) by **79.34%** across 244 matched test days. The benefit was concentrated on a few high-stress days.

[Verify the results](#verify-the-results) · [Run the solver](#run-the-solver) · [Model and data notes](METHODS.md)

## What changed when demand could shift?

The three cases use finite-support Wasserstein distributionally robust optimisation (DRO) with a fixed radius of 0.005. The battery starts and ends each day at 50% charge. DR moves consumption between selected hours while preserving daily energy.

| Resources | Mean ENS (kWh/day) | Mean cost (AUD/day) | Days with a shortfall | Days with full supply and a strict AC pass |
|---|---:|---:|---:|---:|
| Base (grid, wind and solar) | 59.11 | 7,543.18 | 11 | 74 |
| Base + battery | 37.72 | 7,299.35 | 9 | 79 |
| Base + battery + DR | **7.79** | **6,989.65** | **4** | **95** |

![Paired daily shortfalls with and without demand response. Eight dates improved, and 5 February was worse.](figures/shortfalls.png)

On 11 February, DR cut the shortfall from 2,437 to 543 kWh. On 5 February it increased from 682 to 838 kWh. Both schedules supplied all demand on the other 235 dates outside the chart.

- **Cost.** The model saved AUD 309.70 per day on average. Avoided shortfall penalties accounted for 96.64% of that amount. The estimate depends on the assumed AUD 10/kWh penalty.
- **Network limits.** With DR, 240 days had full supply, but only 95 also passed the stricter AC checks. An operator would still need to address network violations before using these schedules.
- **Choice of method.** The 79.34% comparison isolates the effect of DR. With storage and DR, sample average approximation achieved a slightly lower mean ENS than DRO (7.69 versus 7.79 kWh/day).

## Verify the results

From the repository root, run Python 3.10 or later. This step needs no third-party packages.

```bash
python analyze.py
```

The script validates the paired dates in [daily.csv](data/daily.csv), prints all 12 method and resource combinations, and checks the main figures against the thesis. Expected output includes:

```text
DRO | ENS reduction 79.34% | lower / higher / unchanged: 8 / 1 / 235
Savings: AUD 309.70/day | avoided ENS penalty: 96.64%
```

## Run the solver

The [optimisation model](model/optim.py) is the thesis solver. The [demo](demo.py) runs it on a synthetic three-bus feeder with three 24-hour scenarios. It solves twice, checks the battery energy balance, terminal charge and DR energy neutrality, and prints scenario shortfalls. Use a fresh Python environment.

```bash
python -m pip install -r requirements.txt
python demo.py
python plot.py
```

The last command rebuilds the chart from the historical study results. For an optional AC replay of the **synthetic** schedules, install the [OpenDSS interface](model/opendss.py) dependency separately.

```bash
python -m pip install OpenDSSDirect.py
python demo.py --ac
```

## Scope

This portfolio edition includes the solver, AC replay code and selected daily simulation outputs. The raw market archives, full feeder input files and rolling batch pipeline are excluded. The included data reproduce the summary statistics and chart. A fresh run of the full 33-bus historical experiment requires additional inputs.
