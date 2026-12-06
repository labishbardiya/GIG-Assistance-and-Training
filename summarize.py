"""Summarize GIG drill attempts from the instructor's exported CSV."""

import argparse
from collections import defaultdict
import csv
from pathlib import Path
from statistics import median


REQUIRED = {
    "id", "mode", "phase", "participant", "duration_ms", "declaration",
    "assessed", "check", "condition", "condition_known",
}


def summarize(stream):
    reader = csv.DictReader(stream)
    missing = REQUIRED.difference(reader.fieldnames or [])
    if missing:
        raise ValueError(f"Missing CSV columns: {', '.join(sorted(missing))}")

    groups = defaultdict(list)
    seen = set()
    for row in reader:
        if not row["id"] or row["id"] in seen:
            raise ValueError(f"Missing or repeated attempt ID at CSV line {reader.line_num}")
        seen.add(row["id"])
        groups[row["mode"], row["phase"]].append(row)

    if not groups:
        return "No recorded attempts."

    lines = [
        "| Assigned mode | Phase | Attempts | Distinct aliases | Complete / all | Missed | "
        "Check unknown | Unassessed | False ready / known faulty | Median duration (s) |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for (mode, phase), rows in sorted(groups.items()):
        assessed = [r for r in rows if r["assessed"] == "1"]
        checks = [r["check"] for r in assessed]
        faulty = [r for r in assessed if r["condition_known"] == "1" and r["condition"] == "faulty"]
        false_ready = sum(r["declaration"] == "ready" for r in faulty)
        false_ready_rate = f"{false_ready}/{len(faulty)}" if faulty else "n/a (0 faulty)"
        aliases = len({r["participant"] for r in rows})
        seconds = median(int(r["duration_ms"]) for r in rows) / 1000
        lines.append(
            f"| {mode} | {phase} | {len(rows)} | {aliases} | {checks.count('complete')}/{len(rows)} | "
            f"{checks.count('missed')} | {checks.count('unknown')} | {len(rows) - len(assessed)} | "
            f"{false_ready_rate} | {seconds:.3f} |"
        )
    lines.append("\nEach row counts attempts, including repeat attempts by the same alias.")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv_path", type=Path, help="CSV downloaded from /api/results.csv")
    args = parser.parse_args()
    try:
        with args.csv_path.open(encoding="utf-8-sig", newline="") as stream:
            print(summarize(stream))
    except (OSError, ValueError, csv.Error) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")


if __name__ == "__main__":
    main()
