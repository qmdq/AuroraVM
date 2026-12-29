"""Compare desktop actions using monotonic timestamps from a single capture clock per trial.

CSV columns: variant,display,action,scenario,input_ns,visible_ns,ready_ns.
Scenario identifies first use, repeated use, or sustained load. Capture input and the
two visual markers on the same timeline, for example by annotating high-speed video.
An empty endpoint represents a timeout and remains in the trial count.
"""

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path
from statistics import fmean


def stats(values):
    ordered = sorted(values)
    if not ordered:
        return None

    def percentile(pct):
        return ordered[(len(ordered) * pct + 99) // 100 - 1] / 1_000_000

    return {
        "mean_ms": fmean(ordered) / 1_000_000,
        "p50_ms": percentile(50),
        "p95_ms": percentile(95),
        "p99_ms": percentile(99),
    }


def analyze(rows):
    groups = defaultdict(list)
    for line, row in enumerate(rows, 2):
        label = tuple(row[c].strip() for c in ("variant", "display", "action", "scenario"))
        if not all(label):
            raise ValueError(f"Missing group label on line {line}")
        start = int(row["input_ns"])
        visible = int(row["visible_ns"]) if row["visible_ns"].strip() else None
        ready = int(row["ready_ns"]) if row["ready_ns"].strip() else None
        if start < 0 or (visible is not None and visible < start):
            raise ValueError(f"Invalid input or visible timestamp on line {line}")
        if ready is not None and (visible is None or ready < visible):
            raise ValueError(f"Ready timestamp requires an earlier visible timestamp on line {line}")
        groups[label].append((start, visible, ready))

    result = []
    for (variant, display, action, scenario), trials in sorted(groups.items()):
        visible = [frame - t0 for t0, frame, _ in trials if frame is not None]
        ready = [end - t0 for t0, _, end in trials if end is not None]
        result.append(dict(variant=variant, display=display, action=action, scenario=scenario,
                           trials=len(trials), visible_timeouts=len(trials) - len(visible),
                           ready_timeouts=len(trials) - len(ready), enough_trials=len(trials) >= 10,
                           input_to_visible=stats(visible), input_to_ready=stats(ready)))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture_csv", type=Path)
    args = parser.parse_args()
    with args.capture_csv.open(newline="", encoding="utf-8-sig") as capture:
        result = analyze(csv.DictReader(capture))
    if not result:
        parser.error("The capture has no trials")
    print(json.dumps(result, indent=2))
    return 0 if all(row["enough_trials"] for row in result) else 1


if __name__ == "__main__":
    raise SystemExit(main())
