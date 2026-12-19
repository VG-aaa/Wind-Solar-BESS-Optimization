"""Regenerate the README figure from the paired daily observations."""
import matplotlib.pyplot as plt
from analyze import ROOT, TOL, load

days, groups = load()
off, on = groups['dro', 'bess'], groups['dro', 'bess_dr']
events = [d for d in days if max(off[d][0], on[d][0]) > TOL]
fig, ax = plt.subplots(figsize=(10, 4.35))
fig.subplots_adjust(left=.085, bottom=.16, right=.98, top=.74)
ink = '#162F48'
fig.text(.04, .90, 'Daily energy not supplied on the nine shortfall dates',
         fontsize=17, weight='bold', color=ink)
fig.text(.04, .81, 'kWh per day   /   IEEE 33-bus feeder   /   Fixed DRO policy', color='#486278')
for group, offset, color, label in [(off, -.18, '#3268A8', 'Battery'), (on, .18, '#DB9154', 'Battery + DR')]:
    ax.bar([i+offset for i in range(len(events))], [group[d][0] for d in events],
           width=.34, color=color, label=label)
ax.set_xticks(range(len(events)), [d.strftime('%d %b') for d in events])
ax.set_yticks(range(0, 2501, 500))
ax.tick_params(length=0, colors=ink, pad=6)
ax.spines[:].set_visible(False)
ax.set_axisbelow(True)
ax.grid(axis='y', color='#DEE7F0')
ax.legend(loc='lower right', bbox_to_anchor=(1, 1.02), ncol=2, frameon=False)
fig.text(.085, .024, 'Dec 2025 – Feb 2026   •   Both schedules met demand on the other 235 test dates.', color=ink)
fig.savefig(ROOT / 'figures/shortfalls.png', dpi=180, metadata={'Software': None})
