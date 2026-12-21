"""Prints the success criteria (T-11, T-12, T-13) for one game session.

Usage:
    python -m tools.success_report                 # newest session in sessions/
    python -m tools.success_report sessions/session_X.csv

Reads the per-shot CSV written by backend/session_logger.py.
"""
import csv
import sys
from pathlib import Path
from statistics import mean

LATENCY_LIMIT_MS = 100.0   # T-13 / R2: trigger to hit/miss result
MIN_SHOTS = 10             # below this, the numbers are not meaningful


def newest_session(log_dir: Path) -> Path:
    files = sorted(log_dir.glob("session_*.csv"), key=lambda p: p.stat().st_mtime)
    if not files:
        raise SystemExit(f"No session CSV found in {log_dir}/")
    return files[-1]


def _num(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def percentile(values, p):
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, round(p / 100 * len(ordered)) - 1))
    return ordered[index]


def report(path: Path) -> None:
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    print(f"Session: {path}")
    print(f"Shots logged: {len(rows)}")
    if len(rows) < MIN_SHOTS:
        print(f"Warning: fewer than {MIN_SHOTS} shots, results are not meaningful yet.")
    print()

    # T-11: hit with the real laser and real trigger
    judged = [r for r in rows if r["hit"] not in ("", None)]
    hits = [r for r in judged if r["hit"] == "True"]
    print("T-11  Hit with real laser and trigger (target: shots on a target scored as hits)")
    if judged:
        rate = 100.0 * len(hits) / len(judged)
        print(f"      hits {len(hits)} of {len(judged)} judged shots ({rate:.0f} %)")
    else:
        print("      no judged shots in this session")
    no_pos = sum(1 for r in rows if not _num(r["cam_x"]) and not _num(r["cam_y"]))
    if no_pos:
        print(f"      {no_pos} shots had no laser position (not counted as hit or miss)")
    print()

    # T-12: missed and duplicate trigger events
    ids = []
    for r in rows:
        value = _num(r["shot_id"])
        if value is not None:
            ids.append(int(value))
    unique = sorted(set(ids))
    duplicates = len(ids) - len(unique)
    gaps = 0
    if len(unique) > 1:
        expected = unique[-1] - unique[0] + 1
        gaps = expected - len(unique)
    print("T-12  Wireless link: missed and duplicate trigger events (target: no missed triggers)")
    print(f"      unique shot ids: {len(unique)}, missing ids (gaps): {gaps}, duplicate rows: {duplicates}")
    print("      Duplicates are expected: the gun sends each shot 3 times and the Pi drops them.")
    print()

    # T-13: trigger to result latency
    # Trigger to result = ESP-to-Pi network delay (estimate) + Pi processing time
    latencies = []
    nets, procs = [], []
    for r in rows:
        net = _num(r["network_delay_ms"])
        proc = _num(r["process_ms"])
        if net is not None and proc is not None:
            latencies.append(net + proc)
            nets.append(net)
            procs.append(proc)
    print("T-13  End-to-end latency, trigger to result (target: at most 100 ms)")
    if latencies:
        p95 = percentile(latencies, 95)
        worst = max(latencies)
        verdict = "PASS" if p95 <= LATENCY_LIMIT_MS else "FAIL"
        print(f"      mean {mean(latencies):.1f} ms, p95 {p95:.1f} ms, max {worst:.1f} ms  -> {verdict}")
        print(f"      {len(latencies)} shots. Breakdown (mean / p95 / max, ms):")
        print(f"        network delay ESP->Pi (ESTIMATE): {mean(nets):.1f} / {percentile(nets, 95):.1f} / {max(nets):.1f}")
        print(f"        Pi processing (MEASURED):         {mean(procs):.1f} / {percentile(procs, 95):.1f} / {max(procs):.1f}")
    else:
        print("      no latency values in this session (needs process_ms: run with the updated backend)")
    print()


def main() -> None:
    if len(sys.argv) > 1:
        path = Path(sys.argv[1])
    else:
        path = newest_session(Path("sessions"))
    report(path)


if __name__ == "__main__":
    main()
