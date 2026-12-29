"""Summarize sampled NVMe CQE, MSI-X, GIC pending and IAR timestamps."""

import argparse
from collections import defaultdict
from pathlib import Path
import re
from statistics import mean


ISSUE = re.compile(
    r"aurora_nvme_irq_issue id (\d+) cq (\d+) cid \d+ vector \d+ "
    r"cqe_ns (\d+) issue_ns (\d+)"
)
PENDING = re.compile(r"aurora_nvme_irq_pending id (\d+) cpu (\d+) irq (\d+) pending_ns (\d+)")
IAR = re.compile(r"aurora_nvme_irq_iar id (\d+) cpu (\d+) irq (\d+) iar_ns (\d+) done_ns (\d+)")
LINE = re.compile(r"aurora_nvme_irq_line id (\d+) cpu (\d+) irq (\d+) line_ns (\d+)")
ENTRY = re.compile(r"aurora_nvme_irq_entry id (\d+) cpu_index \d+ irq (\d+) "
                   r"seen_ns (\d+) entry_ns (\d+) masked ([01])")
BQL = re.compile(r"aurora_nvme_irq_bql id (\d+) cpu (\d+) irq (\d+) "
                 r"bql_start_ns (\d+) bql_end_ns (\d+)")


def read_samples(lines):
    issues, pending, iar = {}, {}, {}
    irq_line, entry, bql = {}, {}, {}
    duplicate = set()
    ambiguous_phase = set()
    patterns = ((ISSUE, issues, duplicate), (PENDING, pending, duplicate),
                (IAR, iar, duplicate), (LINE, irq_line, ambiguous_phase),
                (ENTRY, entry, ambiguous_phase), (BQL, bql, ambiguous_phase))
    for line in lines:
        for pattern, rows, duplicates in patterns:
            match = pattern.search(line)
            if match:
                key, *values = map(int, match.groups())
                if key in rows:
                    duplicates.add(key)
                rows[key] = values
                break

    stages = defaultdict(list)
    phases = defaultdict(list)
    for key in (issues.keys() & pending.keys() & iar.keys()) - duplicate:
        cq, cqe, issue = issues[key]
        cpu, irq, set_pending = pending[key]
        iar_cpu, iar_irq, accept, done = iar[key]
        if (cpu, irq) != (iar_cpu, iar_irq) or not cqe <= issue <= set_pending <= accept <= done:
            continue
        stages[cq].append((issue - cqe, set_pending - issue, accept - set_pending,
                           done - accept, done - cqe))
        if (key in ambiguous_phase or key not in irq_line or key not in entry
                or key not in bql):
            continue
        line_cpu, line_irq, line_ready = irq_line[key]
        entry_irq, seen, taken, masked = entry[key]
        bql_cpu, bql_irq, lock_start, lock_end = bql[key]
        if ((line_cpu, line_irq) != (cpu, irq) or (bql_cpu, bql_irq) != (cpu, irq)
                or entry_irq != irq
                or not set_pending <= line_ready <= seen <= taken <= lock_start <= lock_end <= accept):
            continue
        phases[cq].append((line_ready - set_pending, seen - line_ready, taken - seen,
                           lock_start - taken, lock_end - lock_start, accept - lock_end, masked))
    return len(issues), stages, phases


def print_table(labels, rows):
    print(f"{'stage':<32} {'total ms':>10} {'mean us':>9} {'p50 us':>9} {'p95 us':>9} {'p99 us':>9}")
    for name, samples in zip(labels, zip(*rows)):
        values = sorted(samples)
        p50, p95, p99 = (values[(len(values) * p - 1) // 100] / 1000 for p in (50, 95, 99))
        print(f"{name:<32} {sum(values)/1e6:10.3f} {mean(values)/1000:9.2f}"
              f" {p50:9.2f} {p95:9.2f} {p99:9.2f}")


def summarize(lines):
    issued, stages, phases = read_samples(lines)
    matched = sum(map(len, stages.values()))
    print(f"matched {matched}/{issued} sampled NVMe interrupts")
    for cq, rows in sorted(stages.items()):
        print(f"CQ {cq}, {len(rows)} samples")
        print_table(("CQE -> MSI-X", "MSI-X -> GIC pending", "GIC pending -> IAR",
                     "IAR service", "CQE -> IAR complete"), rows)
        if phases[cq]:
            complete = phases[cq]
            print(f"CQ {cq}, {len(complete)}/{len(rows)} with complete IRQ phases, "
                  f"{sum(row[-1] for row in complete)} initially IRQ-masked")
            print_table(("GIC pending -> IRQ line", "IRQ line -> vCPU first sees IRQ",
                         "First seen -> exception entry", "Exception entry -> IAR exit",
                         "IAR BQL wait", "BQL acquired -> GIC IAR"), complete)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    with parser.parse_args().log.open(encoding="utf-8", errors="replace") as log:
        summarize(log)
