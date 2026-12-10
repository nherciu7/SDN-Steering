# Project 8 — SDN steering of IoT traffic to the cloud

Data Communications group project 2026–2027 · Group 442G · Politehnica Bucharest

IoT sensors at a gateway site send telemetry to a cloud server over two
possible paths (fast primary, slow backup). We compare **static routing**
with **controller-driven (SDN) routing** in RTT, packet loss, throughput,
first-packet delay and (final) recovery after a link failure.

Plan: [`docs/Project8_Roadmap_442G_v2.pdf`](docs/Project8_Roadmap_442G_v2.pdf)

## Team

| Member | Part | Folder | Docs |
|---|---|---|---|
| Georgescu Mihai | A — Network & emulation | `topology/` | [topology/README.md](topology/README.md) |
| Dragu Stefan | B — Control plane (Ryu) | `controller/` | [controller/README.md](controller/README.md) |
| Herciu Nichita | C — Measurement & automation | `measurement/`, `results/` | this file |

## How to reproduce

### 1. Environment

- Official **Mininet 2.3.0 VM** (Ubuntu 20.04, Python 3.8) in VirtualBox.
  Mininet, Open vSwitch and iperf3 are preinstalled.
- **Ryu** (installed for the normal user; the newest eventlet breaks
  Ryu 4.34, so pin it):
  ```bash
  pip3 install --user ryu==4.34 eventlet==0.30.2
  pip3 install --user matplotlib
  ```
- Clone the repo and work from its root folder:
  ```bash
  git clone https://github.com/nherciu7/SDN-Steering.git
  cd SDN-Steering
  ```

### 2. One run

```bash
sudo python3 measurement/run_test.py --mode failover --bulk 0 --fail 1 --rep 1 --duration 60
```
- `--mode static|reactive|failover`, `--bulk 0|1` (1 = 5 Mbit/s UDP from h3),
  `--fail 0|1` (1 = cut the s1–s2 link 20 s after the pings start),
  `--rep` = repetition number, `--duration` in seconds (default 30).
- It cleans Mininet (`mn -c`), starts Ryu in reactive/failover mode, builds
  the network, makes h1 and h2 ping srv every 0.2 s (every 0.1 s with
  timestamps if `--fail 1`), adds iperf3 load if `--bulk 1`, then stops
  everything. There is no warm-up traffic: the first ping measures the
  first-packet delay.

### 3. The whole final matrix (about 55 minutes)

```bash
nohup bash measurement/run_all.sh > run_all.log 2>&1 &   # 45 runs, then parser and plots
```
- **E1:** 3 modes × 2 loads (none, 5 Mbit/s) × 5 repetitions = 30 runs, no failure.
- **E2:** 3 modes × 5 repetitions = 15 runs without load, s1–s2 cut at t = 20 s.
- Each run lasts 60 s. The order is interleaved: each repetition goes through
  all 9 combinations before the next starts, so drift in the VM hits every
  mode equally.

Or only the analysis (no sudo needed):
```bash
python3 measurement/parse_results.py
python3 measurement/plot_results.py
```

### 4. Where the output goes

| Path | Content |
|---|---|
| `results/raw/<mode>_bulk<b>_fail<f>_rep<r>/` | `ping_h1.txt`, `ping_h2.txt`, `iperf.json` (bulk=1), `controller.log` (reactive/failover), `failure.txt` (fail=1, time of the cut). Not in git, regenerate with the scripts. |
| `results/summary.csv` | one row per run and host: RTT avg/min/max, loss %, first ping, first-packet delay, throughput, failover time, recovered |
| `results/kpi_table.csv` | per mode/load/failure: mean and 95 % CI over the 5 runs for each KPI |
| `results/plots/` | `rtt.png`, `first_packet_delay.png`, `throughput.png`, `failover_time.png`, `ping_timeline.png` |
| `results/summary_midterm.csv` | the 12 midterm runs (kept for comparison) |

KPIs: **first-packet delay** = first ping RTT − median RTT of the other
pings. **Throughput** = UDP rate received by srv (from iperf3).
**Failover time** = consecutive lost pings × 0.1 s. **Recovered** = a reply
arrives more than 1 s after the cut. Plots show the mean over the 5
repetitions with 95 % confidence-interval bars.

## Final results

Mean ± 95 % CI over 5 runs (source: `results/kpi_table.csv`).

**E2 — link failure (no load):**

| Mode | Recovers | Failover time (ms) | Loss |
|---|---|---|---|
| static | no (0/10 host-runs) | — | 68 % |
| reactive | no (0/10) | — | 67 % |
| failover | **yes (10/10)** | **30 ± 56** (0 ms in 7 host-runs, 100 ms in 3) | 0.05 % |

Static and reactive lose every ping after the cut (2/3 of a 60 s run);
the failover app moves the flows to the backup path s1–s3–s4 and loses at
most one ping. After the cut the minimum RTT is 65–67 ms in every run
(expected 64 ms: 2 × 15 ms backup links instead of 2 × 5 ms).

**E1 — no failure:**

| Mode | Load | RTT avg (ms) | RTT min (ms) | Loss | First-packet delay (ms) | Throughput (Mbit/s) |
|---|---|---|---|---|---|---|
| static | none | 57 ± 24 | 26.0 ± 0.5 | 0 % | −12.8 ± 9.4 | — |
| reactive | none | 56 ± 21 | 26.0 ± 1.1 | 0 % | −9.6 ± 9.3 | — |
| failover | none | 39 ± 19 | 25.4 ± 0.3 | 0 % | +0.4 ± 6.2 | — |
| static | 5 Mbit/s | 374 ± 389 | 24.9 ± 0.3 | 2.2 % | (not meaningful) | 4.84 ± 0.40 |
| reactive | 5 Mbit/s | 94 ± 106 | 24.8 ± 0.3 | 0.03 % | (not meaningful) | 4.99 ± 0.03 |
| failover | 5 Mbit/s | 141 ± 163 | 24.8 ± 0.3 | 0.13 % | (not meaningful) | 5.00 ± 0.00 |

- Minimum RTT ≈ 25 ms in every mode (expected 24 ms): same path, same
  delay. Without a failure the three modes forward identically.
- Average RTT and first-packet delay are dominated by VM timing jitter (see
  below): the CIs of the three modes overlap, so we see no difference
  between modes. Under this jitter the ≈ 5 ms controller cost measured at
  the midterm cannot be resolved; VM pauses push the "median of the rest"
  up, which makes the first-packet delay negative.
- Under load the queue at s1 grows during VM pauses (max RTT up to 10.9 s
  in one run). The reactive-vs-static difference seen at the midterm is not
  confirmed: with interleaved runs, the order flips and the CIs overlap.
- In `static_bulk1_fail0_rep4` replies were delayed up to 10 s and ping
  was stopped by the run's timeout before printing its summary, so h1's
  loss is missing for that run. The run is kept as measured; the timeout
  margin in `run_test.py` was raised from 15 s to 30 s afterwards.

**VM timing jitter.** The runs were made in VirtualBox on a Windows host with
Hyper-V active. A 10 ms sleep inside the idle VM overshot by up to ~170 ms.
These pauses raise average and maximum RTT and widen the CIs, but they hit
all modes alike (interleaved order), so the failover result and the
minimum-RTT comparison stay valid.

## Midterm experiment

**2 modes** (static, reactive) × **2 loads** × **3 repetitions** = 12 runs of
30 s; numbers in `results/summary_midterm.csv` and the midterm report.
Reactive's first-packet delay was **+5.5 ms** (static ≈ 0), minimum RTT ≈ 25 ms,
no loss, full 5 Mbit/s throughput.
