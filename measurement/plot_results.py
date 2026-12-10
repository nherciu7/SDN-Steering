#!/usr/bin/env python3
"""Charts from results/summary.csv. Runs WITHOUT sudo:
    python3 measurement/plot_results.py

For every group (mode, bulk, fail):
  - per run we first average h1 and h2 (one value per run, n = 5 runs),
  - the bar is the mean over the runs,
  - the error bar is the 95% confidence interval:
        mean +- t(0.975, n-1) * sd / sqrt(n)
Output (results/plots/):
  E1 (no failure):  rtt.png, first_packet_delay.png, throughput.png
  E2 (link cut):    failover_time.png, ping_timeline.png (one failover run)
  Table for the report: results/kpi_table.csv (mean +- 95% CI of every KPI)
"""
import csv
import math
import os
import re
import statistics

import matplotlib
matplotlib.use('Agg')  # no display in the VM, just write PNG files
import matplotlib.pyplot as plt

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSV = os.path.join(REPO, 'results', 'summary.csv')
RAW = os.path.join(REPO, 'results', 'raw')
PLOTS = os.path.join(REPO, 'results', 'plots')
TABLE = os.path.join(REPO, 'results', 'kpi_table.csv')
KPIS = ['rtt_avg', 'rtt_min', 'rtt_max', 'loss_pct', 'first_packet_delay_ms',
        'throughput_mbps', 'failover_time_ms']
MODES = ['static', 'reactive', 'failover']
BULK_LABEL = {0: 'no bulk load', 1: 'bulk 5 Mbit/s'}
BULK_COLOR = {0: '#4C78A8', 1: '#F58518'}  # blue / orange
# t(0.975, n-1) from a t-table, for n = 2..10 runs (no scipy needed).
T_975 = {2: 12.706, 3: 4.303, 4: 3.182, 5: 2.776, 6: 2.571,
         7: 2.447, 8: 2.365, 9: 2.306, 10: 2.262}


def per_run_values(rows, column, mode, bulk, fail):
    """One value per run (average of h1 and h2) for one group."""
    by_rep = {}
    for r in rows:
        if (r['mode'], int(r['bulk']), int(r['fail'])) == (mode, bulk, fail) \
                and r[column] != '':
            by_rep.setdefault(r['rep'], []).append(float(r[column]))
    return [sum(v) / len(v) for v in by_rep.values()]


def mean_ci(vals):
    """Mean and half-width of the 95% confidence interval (0 if only 1 run)."""
    n = len(vals)
    mean = sum(vals) / n
    if n < 2:
        return mean, 0.0
    return mean, T_975[n] * statistics.stdev(vals) / math.sqrt(n)


def finish(fig, ax, ylabel, title, filename):
    """Axis labels, title, save the PNG."""
    ax.set_xlim(-0.6, len(MODES) - 0.4)  # room for every mode, even if not measured
    ax.set_xticks(range(len(MODES)))
    ax.set_xticklabels(MODES)
    ax.set_ylabel(ylabel)
    ax.set_title(title)
    ax.grid(axis='y', alpha=0.3)
    ax.set_ylim(bottom=min(0, ax.get_ylim()[0]), top=ax.get_ylim()[1] * 1.25)
    fig.tight_layout()
    fig.savefig(os.path.join(PLOTS, filename), dpi=120)
    plt.close(fig)
    print('Saved', os.path.join(PLOTS, filename))


def bar_chart(rows, column, ylabel, title, filename, bulks=(0, 1)):
    """E1 (fail=0): one bar per mode and bulk level."""
    fig, ax = plt.subplots(figsize=(6.5, 4))
    width = 0.35
    for i, bulk in enumerate(bulks):
        for j, mode in enumerate(MODES):
            vals = per_run_values(rows, column, mode, bulk, 0)
            if not vals:
                continue  # this group has not been measured
            mean, ci = mean_ci(vals)
            x = j + (i - (len(bulks) - 1) / 2) * width  # bars side by side per mode
            ax.bar(x, mean, width * 0.9, yerr=ci, capsize=4, color=BULK_COLOR[bulk],
                   label=BULK_LABEL[bulk] if j == 0 else None)
            # write the mean just above the error bar
            ax.annotate('%.2f' % mean, (x, mean + ci), xytext=(0, 3),
                        textcoords='offset points', ha='center', fontsize=8)
    if len(bulks) > 1:  # with one bulk level the title already says which
        ax.legend(loc='upper left')
    finish(fig, ax, ylabel, title, filename)


def failover_chart(rows):
    """E2 (fail=1, bulk=0): failover time; modes that never recover get a note."""
    fig, ax = plt.subplots(figsize=(6.5, 4))
    for j, mode in enumerate(MODES):
        vals = per_run_values(rows, 'failover_time_ms', mode, 0, 1)
        if vals:
            mean, ci = mean_ci(vals)
            ax.bar(j, mean, 0.5, yerr=ci, capsize=4, color=BULK_COLOR[0])
            ax.annotate('%.0f ms' % mean, (j, mean + ci), xytext=(0, 3),
                        textcoords='offset points', ha='center', fontsize=8)
        elif any(r['mode'] == mode and r['fail'] == '1' for r in rows):
            ax.text(j, 0, 'no recovery', ha='center', va='bottom', color='#B22222')
    finish(fig, ax, 'Failover time (ms)',
           'Lost pings x 100 ms after the s1-s2 cut (E2)', 'failover_time.png')


def timeline_chart():
    """RTT vs time for ONE failover run (h1), with the moment of the cut."""
    runs = sorted(n for n in os.listdir(RAW) if re.match(r'failover_bulk0_fail1_rep\d+$', n))
    if not runs:
        return
    run_dir = os.path.join(RAW, runs[0])
    t_fail = re.search(r'DOWN at ([\d.]+)', open(os.path.join(run_dir, 'failure.txt')).read())
    points = []  # (arrival time, rtt) from "[1765...] ... time=25.1 ms"
    for line in open(os.path.join(run_dir, 'ping_h1.txt')):
        m = re.search(r'^\[([\d.]+)\] .*time=([\d.]+) ms', line)
        if m:
            points.append((float(m.group(1)), float(m.group(2))))
    if not points or not t_fail:
        return
    t0 = points[0][0]  # time axis starts at the first reply
    fig, ax = plt.subplots(figsize=(7, 3.5))
    ax.plot([t - t0 for t, _ in points], [r for _, r in points], '.', markersize=3)
    ax.axvline(float(t_fail.group(1)) - t0, color='#B22222', linestyle='--',
               label='s1-s2 link cut')
    ax.set_xlabel('Time (s)')
    ax.set_ylabel('RTT h1 -> srv (ms)')
    ax.set_title('Ping timeline, %s' % runs[0])
    ax.grid(alpha=0.3)
    ax.legend(loc='upper left')
    fig.tight_layout()
    fig.savefig(os.path.join(PLOTS, 'ping_timeline.png'), dpi=120)
    plt.close(fig)
    print('Saved', os.path.join(PLOTS, 'ping_timeline.png'))


def kpi_table(rows):
    """Mean +- 95% CI of every KPI for every group, one line each."""
    groups = sorted({(r['mode'], int(r['bulk']), int(r['fail'])) for r in rows})
    with open(TABLE, 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['mode', 'bulk', 'fail', 'kpi', 'n_runs', 'mean', 'ci95'])
        for mode, bulk, fail in groups:
            for kpi in KPIS:
                vals = per_run_values(rows, kpi, mode, bulk, fail)
                if vals:  # e.g. no throughput without bulk load
                    mean, ci = mean_ci(vals)
                    w.writerow([mode, bulk, fail, kpi, len(vals), round(mean, 2), round(ci, 2)])
    print('Saved', TABLE)


def main():
    rows = list(csv.DictReader(open(CSV)))
    os.makedirs(PLOTS, exist_ok=True)
    bar_chart(rows, 'rtt_avg', 'RTT (ms)', 'Average RTT h1/h2 -> srv (E1)', 'rtt.png')
    # First-packet delay only without load (the parser leaves it empty otherwise).
    bar_chart(rows, 'first_packet_delay_ms', 'First-packet delay (ms)',
              'First ping RTT minus median RTT (E1, bulk=0)',
              'first_packet_delay.png', bulks=(0,))
    # Throughput only exists when there is bulk traffic.
    bar_chart(rows, 'throughput_mbps', 'Throughput (Mbit/s)',
              'iperf3 UDP throughput h3 -> srv (E1)', 'throughput.png', bulks=(1,))
    failover_chart(rows)
    timeline_chart()
    kpi_table(rows)


if __name__ == '__main__':
    main()
