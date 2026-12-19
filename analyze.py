"""Audit the matched daily results using only the Python standard library."""
import csv
from datetime import date
from math import isfinite
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parent
TOL = 1e-5
METHODS = ('det', 'saa', 'ro', 'dro')
CASES = ('base', 'bess', 'bess_dr')


def load():
    groups = {(m, c): {} for m in METHODS for c in CASES}
    with (ROOT / 'data/daily.csv').open(newline='', encoding='utf-8') as file:
        for row in csv.DictReader(file):
            group = groups[row['method'], row['case']]
            day = date.fromisoformat(row['date'])
            ens, cost, ac = float(row['ens_kwh']), float(row['cost_aud']), int(row['ac_pass'])
            if day in group or not all(map(isfinite, (ens, cost))) or ens < -TOL or ac not in (0, 1):
                raise ValueError(f'Invalid or duplicate observation on {day}')
            group[day] = (ens, cost, ac)
    days = sorted(groups['dro', 'bess'])
    if len(days) != 244 or any(sorted(group) != days for group in groups.values()):
        raise ValueError('Expected the same 244 unique dates in every group')
    return days, groups


def main():
    days, groups = load()
    print('Method Case       kWh/day    AUD/day   ENS days   Full supply + AC days')
    for (method, case), group in groups.items():
        ens, cost, ac = zip(*group.values())
        events = sum(x > TOL for x in ens)
        joint = sum(x <= TOL and flag for x, flag in zip(ens, ac))
        print(f'{method:6} {case:9} {mean(ens):8.2f} {mean(cost):10.2f} {events:10} {joint:21}')
    off, on = groups['dro', 'bess'], groups['dro', 'bess_dr']
    delta = [off[d][0] - on[d][0] for d in days]
    pct = 100 * sum(delta) / sum(off[d][0] for d in days)
    savings = mean(off[d][1] - on[d][1] for d in days)
    share = 100 * mean(delta) * 10 / savings
    better = sum(x > TOL for x in delta)
    worse = sum(x < -TOL for x in delta)
    print(f'DRO | ENS reduction {pct:.2f}% | lower / higher / unchanged: '
          f'{better} / {worse} / {len(days)-better-worse}')
    print(f'Savings: AUD {savings:.2f}/day | avoided ENS penalty: {share:.2f}%')
    if (round(pct, 2), better, worse, round(savings, 2), round(share, 2)) != (79.34, 8, 1, 309.70, 96.64):
        raise ValueError('Mismatch with the published project summary')


if __name__ == '__main__':
    main()
