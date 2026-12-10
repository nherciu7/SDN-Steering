"""Automated checks for part C (measurement & automation).

Two kinds of tests:
  1. Parser tests: give parse_results.py small, known inputs and check
     that it reads them correctly (we test our own measurement tool).
  2. Quality gates: check that results/summary.csv is complete and that
     every KPI is within the limits we expect (pass / fail).

Run (no sudo, no Mininet needed):
    python3 -m pytest measurement/tests -v
GitHub Actions runs it on every push (.github/workflows/tests.yml).
"""
import csv
import json
import os
import sys

# Paths: this file is in measurement/tests/, the repo root is two levels up.
HERE = os.path.dirname(os.path.abspath(__file__))
MEASUREMENT = os.path.dirname(HERE)
REPO = os.path.dirname(MEASUREMENT)
sys.path.insert(0, MEASUREMENT)
from parse_results import failover_time, parse_iperf, parse_ping, parse_ping_times

SUMMARY = os.path.join(REPO, 'results', 'summary.csv')

# Limits for the quality gates.
MODES = ('static', 'reactive', 'failover')
REPS = 5
# (E1: 3 modes x 2 loads + E2: 3 modes) x repetitions x hosts (h1, h2)
EXPECTED_ROWS = (3 * 2 + 3) * REPS * 2
THEORY_MIN_RTT = 24.0            # 2 x (1 + 5 + 5 + 1) ms on the primary path
MAX_MIN_RTT = 30.0               # the fastest ping must stay close to theory
MAX_LOSS = 1.0                   # % packet loss allowed
BULK_RATE = 5.0                  # Mbit/s sent by h3
MIN_THROUGHPUT = 0.95 * BULK_RATE
MAX_FIRST_PACKET_DELAY = 20.0    # ms, upper limit for the controller cost


def read_summary():
    with open(SUMMARY) as f:
        return list(csv.DictReader(f))


def run_name(row):
    return '%s_bulk%s_fail%s_rep%s %s' % (  # noqa: UP031
        row['mode'], row['bulk'], row['fail'], row['rep'], row['host'])


def average(values):
    return sum(values) / len(values)


# ---------------------------------------------------------------------------
# 1. Parser tests
# tmp_path is a temporary folder that pytest creates for each test.
# ---------------------------------------------------------------------------

PING_OUTPUT = """PING 10.0.0.100 (10.0.0.100) 56(84) bytes of data.
64 bytes from 10.0.0.100: icmp_seq=1 ttl=64 time=33.5 ms
64 bytes from 10.0.0.100: icmp_seq=2 ttl=64 time=25.2 ms
64 bytes from 10.0.0.100: icmp_seq=3 ttl=64 time=26.0 ms

--- 10.0.0.100 ping statistics ---
3 packets transmitted, 3 received, 0% packet loss, time 402ms
"""


def test_parse_ping_reads_every_reply(tmp_path):
    path = tmp_path / 'ping_h1.txt'
    path.write_text(PING_OUTPUT)
    rtts, loss = parse_ping(str(path))
    assert rtts == {1: 33.5, 2: 25.2, 3: 26.0}
    assert loss == 0.0


def test_parse_ping_reads_packet_loss(tmp_path):
    path = tmp_path / 'ping_h1.txt'
    path.write_text('64 bytes from 10.0.0.100: icmp_seq=1 ttl=64 time=25.0 ms\n'
                    '4 packets transmitted, 1 received, 75% packet loss, time 600ms\n')
    rtts, loss = parse_ping(str(path))
    assert rtts == {1: 25.0}
    assert loss == 75.0


# Failover gap: replies with -D timestamps, link cut at t = 10.0 s.
def write_timed_ping(path, seqs):
    # one reply every 0.1 s, RTT 25 ms; only the seqs in the list are received
    path.write_text(''.join(
        '[%.3f] 64 bytes from 10.0.0.100: icmp_seq=%d ttl=64 time=25.0 ms\n'  # noqa: UP031
        % (s * 0.1 + 0.025, s) for s in seqs))


def test_failover_time_counts_missing_pings(tmp_path):
    path = tmp_path / 'ping_h1.txt'
    write_timed_ping(path, [s for s in range(1, 200) if s not in (100, 101, 102)])
    assert failover_time(parse_ping_times(str(path)), 10.0) == (300, 'yes')


def test_failover_time_no_recovery(tmp_path):
    path = tmp_path / 'ping_h1.txt'
    write_timed_ping(path, range(1, 100))  # replies stop at the cut
    assert failover_time(parse_ping_times(str(path)), 10.0) == ('', 'no')


def test_failover_time_ignores_loss_before_cut(tmp_path):
    path = tmp_path / 'ping_h1.txt'
    write_timed_ping(path, [s for s in range(1, 200) if s not in (30, 100)])
    assert failover_time(parse_ping_times(str(path)), 10.0) == (100, 'yes')


def test_parse_iperf_missing_file_gives_empty(tmp_path):
    assert parse_iperf(str(tmp_path / 'iperf.json')) == ''


def test_parse_iperf_broken_file_gives_empty(tmp_path):
    path = tmp_path / 'iperf.json'
    path.write_text('iperf3: error - unable to connect to server')
    assert parse_iperf(str(path)) == ''


def test_parse_iperf_vm_format_subtracts_lost_packets(tmp_path):
    # iperf3 3.7 (our VM): sending rate + percentage lost at the server.
    path = tmp_path / 'iperf.json'
    path.write_text(json.dumps(
        {'end': {'sum': {'bits_per_second': 5000000, 'lost_percent': 10}}}))
    assert parse_iperf(str(path)) == 4.5


def test_parse_iperf_new_format(tmp_path):
    # Newer iperf3 versions report the received rate directly.
    path = tmp_path / 'iperf.json'
    path.write_text(json.dumps(
        {'end': {'sum_received': {'bits_per_second': 5000000}}}))
    assert parse_iperf(str(path)) == 5.0


# ---------------------------------------------------------------------------
# 2. Quality gates on results/summary.csv
# ---------------------------------------------------------------------------

def test_summary_has_every_run():
    rows = read_summary()
    assert len(rows) == EXPECTED_ROWS
    for mode in MODES:
        for bulk, fail in (('0', '0'), ('1', '0'), ('0', '1')):  # E1, E1, E2
            for rep in range(1, REPS + 1):
                hosts = [r['host'] for r in rows
                         if (r['mode'], r['bulk'], r['fail'], r['rep'])
                         == (mode, bulk, fail, str(rep))]
                assert sorted(hosts) == ['h1', 'h2'], \
                    'missing run {}_bulk{}_fail{}_rep{}'.format(mode, bulk, fail, rep)  # noqa: UP032


def test_no_packet_loss():
    # Only without a link failure: with the cut, losing pings is the point.
    for row in read_summary():
        if row['fail'] == '0':
            assert float(row['loss_pct']) <= MAX_LOSS, run_name(row)


def test_only_failover_recovers():
    for row in read_summary():
        if row['fail'] == '1':
            expected = 'yes' if row['mode'] == 'failover' else 'no'
            assert row['recovered'] == expected, run_name(row)


def test_min_rtt_matches_link_delays():
    # No ping can be faster than the link delays; the fastest one should
    # be close to them. If not, the emulated network is not what we built.
    # (With a failure the run starts on the primary path, so this still holds.)
    for row in read_summary():
        assert THEORY_MIN_RTT <= float(row['rtt_min']) <= MAX_MIN_RTT, run_name(row)


def test_bulk_traffic_gets_through():
    for row in read_summary():
        if row['bulk'] == '1':
            assert float(row['throughput_mbps']) >= MIN_THROUGHPUT, run_name(row)


def test_reactive_first_packet_pays_controller_cost():
    # Without load: reactive must be slower on the first packet than static
    # (it asks the controller), but the cost must stay small.
    rows = read_summary()

    def delays(mode):
        return [float(r['first_packet_delay_ms']) for r in rows
                if r['mode'] == mode and r['first_packet_delay_ms'] != '']

    static = average(delays('static'))
    reactive = average(delays('reactive'))
    assert reactive > static
    assert reactive < MAX_FIRST_PACKET_DELAY