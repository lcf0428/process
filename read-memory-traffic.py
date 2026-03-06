#!/usr/bin/env python3
import argparse
import csv
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

BEGIN = "---------- Begin Simulation Statistics ----------"
END = "---------- End Simulation Statistics   ----------"

SIMINSTS_RE = re.compile(r"^\s*simInsts\s+(\d+)\b")

# Hardcoded list of applications
ALL_APPS = [
    "bwaves",
    "cactuBSSN",
    "deepsjeng",
    "fotonik3d",
    "gcc",
    "imagick",
    "lbm",
    "mcf",
    "nab",
    "omnetpp",
    "roms",
    "wrf",
    "x264",
    "xalancbmk",
    "xz",
]

# Keys to parse from stats.txt
MEM_KEYS = [
    "board.memory.mem_ctrl.memToCPUTotalBytes",
    "board.memory.mem_ctrl.cpuToMemTotalBytes",
    "board.memory.mem_ctrl.memToCPUMigrationBytes",
    "board.memory.mem_ctrl.cpuToMemMigrationBytes",
    "board.memory.mem_ctrl.memToCPUMetaDataBytes",
    "board.memory.mem_ctrl.cpuToMemMetaDataBytes",
]

# Regex that matches any of the above keys and captures the integer value
MEM_RE = re.compile(r"^\s*(board\.memory\.mem_ctrl\.[A-Za-z0-9_]+)\s+([-+]?\d+)\b")

# Output “breakdown” components (computed)
COMP_ORDER = [
    "total_traffic",
    "total_normal",
    "total_migration",
    "total_metadata",
]

@dataclass
class RunStats:
    run_index: int
    simInsts: Optional[int] = None
    mem_vals: Dict[str, int] = field(default_factory=dict)

def split_runs(lines: List[str]) -> List[List[str]]:
    runs: List[List[str]] = []
    current: List[str] = []
    in_run = False
    for line in lines:
        if BEGIN in line:
            current = []
            in_run = True
            continue
        if END in line:
            runs.append(current)
            in_run = False
            continue
        if in_run:
            current.append(line)
    return runs

def parse_run(lines: List[str], idx: int) -> RunStats:
    rs = RunStats(run_index=idx)
    for line in lines:
        m = SIMINSTS_RE.match(line)
        if m:
            rs.simInsts = int(m.group(1))
            continue

        m = MEM_RE.match(line)
        if m:
            key = m.group(1)
            if key in MEM_KEYS:
                rs.mem_vals[key] = int(m.group(2))
            continue
    return rs

def pick_run(runs: List[RunStats]) -> RunStats:
    if not runs:
        raise ValueError("No runs found (missing Begin/End markers?)")
    return max(runs, key=lambda r: r.simInsts if r.simInsts is not None else -1)

def is_effectively_empty(path: Path) -> bool:
    try:
        if path.stat().st_size == 0:
            return True
        return path.read_text(encoding="utf-8", errors="replace").strip() == ""
    except OSError:
        return True

def read_stats(path: Path) -> RunStats:
    txt = path.read_text(encoding="utf-8", errors="replace")
    runs = split_runs(txt.splitlines())
    parsed = [parse_run(r, i) for i, r in enumerate(runs)]
    return pick_run(parsed)

def compute_components(mem_vals: Dict[str, int]) -> Dict[str, int]:
    m2c_total = mem_vals.get("board.memory.mem_ctrl.memToCPUTotalBytes", 0)
    c2m_total = mem_vals.get("board.memory.mem_ctrl.cpuToMemTotalBytes", 0)
    m2c_mig = mem_vals.get("board.memory.mem_ctrl.memToCPUMigrationBytes", 0)
    c2m_mig = mem_vals.get("board.memory.mem_ctrl.cpuToMemMigrationBytes", 0)
    m2c_meta = mem_vals.get("board.memory.mem_ctrl.memToCPUMetaDataBytes", 0)
    c2m_meta = mem_vals.get("board.memory.mem_ctrl.cpuToMemMetaDataBytes", 0)

    total_traffic = m2c_total + c2m_total
    total_migration = m2c_mig + c2m_mig
    total_metadata = m2c_meta + c2m_meta
    total_normal = total_traffic - total_migration - total_metadata

    return {
        "total_traffic": total_traffic,
        "total_migration": total_migration,
        "total_metadata": total_metadata,
        "total_normal": total_normal,
    }

def pct(x: float, denom: float) -> float:
    return 100.0 * x / denom if denom > 0 else 0.0

def format_app_table(app: str, rs: RunStats, comps: Dict[str, int]) -> None:
    total = float(comps.get("total_traffic", 0))
    print(f"\n== {app} ==")
    print(f"Selected run: {rs.run_index}  simInsts={rs.simInsts}")
    print(f"{'Component':<18}{'Bytes':>18}{'Percent':>12}")
    print("-" * 48)
    for k in COMP_ORDER:
        v = comps.get(k, 0)
        print(f"{k:<18}{v:>18}{pct(v, total):>11.2f}%")

def format_total_table(title: str, comps: Dict[str, int]) -> None:
    total = float(comps.get("total_traffic", 0))
    print(f"\n== {title} ==")
    print(f"{'Component':<18}{'Bytes':>18}{'Percent':>12}")
    print("-" * 48)
    for k in COMP_ORDER:
        v = comps.get(k, 0)
        print(f"{k:<18}{v:>18}{pct(v, total):>11.2f}%")

def format_equal_table(
    title: str,
    mean_pct: Dict[str, float],
    equal_total_bytes_avg: Optional[float],
    baseline_equal_total_bytes: Optional[float],
) -> Dict[str, float]:
    """
    Equal-weight mean over per-app percentages.
    BaselineNorm = Percent * (equal_total_bytes_avg / baseline_equal_total_bytes)
    """
    print(f"\n== {title} ==")
    baseline_norm: Dict[str, float] = {}

    have_equal = equal_total_bytes_avg is not None and equal_total_bytes_avg > 0
    have_base = baseline_equal_total_bytes is not None and baseline_equal_total_bytes > 0
    show_base = have_equal and have_base

    if have_equal:
        if have_base:
            print(
                f"(equal_total_bytes_avg={equal_total_bytes_avg:.3f}, "
                f"baseline_equal_total_bytes={baseline_equal_total_bytes:.3f})"
            )
            print(
                f"(baseline scale factor = {equal_total_bytes_avg/baseline_equal_total_bytes:.6f})"
            )
        else:
            print(f"(equal_total_bytes_avg={equal_total_bytes_avg:.3f})")

    if show_base:
        print(f"{'Component':<18}{'Percent':>12}{'BaselineNorm':>14}")
        print("-" * 44)
    else:
        print(f"{'Component':<18}{'Percent':>12}")
        print("-" * 30)

    for k in COMP_ORDER:
        p = mean_pct.get(k, 0.0)
        if show_base:
            bn = p * (equal_total_bytes_avg / baseline_equal_total_bytes)
            baseline_norm[k] = bn
            print(f"{k:<18}{p:>11.2f}%{bn:>13.2f}%")
        else:
            print(f"{k:<18}{p:>11.2f}%")

    return baseline_norm

def add_sum(dst: Dict[str, int], src: Dict[str, int]) -> None:
    for k, v in src.items():
        dst[k] = dst.get(k, 0) + int(v)

def main():
    ap = argparse.ArgumentParser(description="Extract and aggregate gem5 memory traffic (normal/migration/metadata).")
    ap.add_argument("root", help="Root results directory")
    ap.add_argument("--design", required=True, help="Design suffix in folder <app>_<design>")
    ap.add_argument("--apps", default="all", help="Comma-separated apps or 'all'")
    ap.add_argument("--csv-out", default="mem_traffic.csv")
    ap.add_argument(
        "--baseline-equal-total-bytes",
        type=float,
        default=None,
        help="Baseline design's equal_total_bytes_avg (printed by baseline run). Enables *_pct_baselineNorm in __EQUAL__.",
    )
    args = ap.parse_args()

    root = Path(args.root)
    apps = ALL_APPS if args.apps.strip() == "all" else [a.strip() for a in args.apps.split(",") if a.strip()]

    per_app_comps: Dict[str, Dict[str, int]] = {}
    per_app_run: Dict[str, RunStats] = {}

    # Time-weighted totals (sum of bytes)
    total_sum: Dict[str, int] = {}

    # Equal-weight: mean of per-app percentages
    sum_pct: Dict[str, float] = {k: 0.0 for k in COMP_ORDER}
    n_used = 0
    sum_total_bytes = 0.0  # average total bytes scalar for equal-weight

    for app in apps:
        stats_path = root / f"{app}_{args.design}" / "stats.txt"

        if not stats_path.exists():
            print(f"Skipping {app}: missing {stats_path}")
            continue
        if is_effectively_empty(stats_path):
            print(f"Skipping {app}: {stats_path} is empty (still running?)")
            continue

        try:
            rs = read_stats(stats_path)
        except Exception as e:
            print(f"Skipping {app}: failed to parse {stats_path} ({e})")
            continue

        if not rs.mem_vals:
            print(f"Skipping {app}: no memory traffic counters found (partial stats?)")
            continue

        comps = compute_components(rs.mem_vals)
        per_app_comps[app] = comps
        per_app_run[app] = rs

        # Print per-app table
        format_app_table(app, rs, comps)

        # Time-weighted sum
        add_sum(total_sum, comps)

        # Equal-weight accumulation
        denom = float(comps.get("total_traffic", 0))
        sum_total_bytes += denom
        for k in COMP_ORDER:
            sum_pct[k] += pct(float(comps.get(k, 0)), denom)

        n_used += 1

    # Build suite TOTAL (time-weighted sum)
    if per_app_comps:
        format_total_table("SUITE TOTAL (time-weighted; sum bytes over apps)", total_sum)

        # Build suite EQUAL
        mean_pct = {k: (sum_pct[k] / n_used) for k in COMP_ORDER} if n_used > 0 else {k: 0.0 for k in COMP_ORDER}
        equal_total_bytes_avg = (sum_total_bytes / n_used) if n_used > 0 else None

        baseline_norm = format_equal_table(
            f"SUITE EQUAL-WEIGHT (mean of per-app %; N={n_used})",
            mean_pct,
            equal_total_bytes_avg,
            args.baseline_equal_total_bytes,
        )
    else:
        print("\nNo completed apps parsed (all missing/empty/failed). CSV will still be written with header only.")
        mean_pct = {k: 0.0 for k in COMP_ORDER}
        equal_total_bytes_avg = None
        baseline_norm = {}

    # CSV
    base_cols = ["design", "app", "selected_run", "simInsts", "equal_total_bytes_avg", "agg_mode"]
    byte_cols = [f"{k}_bytes" for k in COMP_ORDER]
    pct_cols = [f"{k}_pct" for k in COMP_ORDER]
    bn_cols = [f"{k}_pct_baselineNorm" for k in COMP_ORDER]
    fields = base_cols + byte_cols + pct_cols + bn_cols

    def per_app_row(app: str) -> Dict[str, object]:
        rs = per_app_run[app]
        comps = per_app_comps[app]
        denom = float(comps.get("total_traffic", 0))
        row: Dict[str, object] = {
            "design": args.design,
            "app": app,
            "selected_run": rs.run_index,
            "simInsts": rs.simInsts if rs.simInsts is not None else "",
            "equal_total_bytes_avg": "",
            "agg_mode": "per_app",
        }
        for k in COMP_ORDER:
            row[f"{k}_bytes"] = comps.get(k, 0)
            row[f"{k}_pct"] = round(pct(float(comps.get(k, 0)), denom), 6)
            row[f"{k}_pct_baselineNorm"] = ""
        return row

    def total_row() -> Dict[str, object]:
        denom = float(total_sum.get("total_traffic", 0))
        row: Dict[str, object] = {
            "design": args.design,
            "app": "__TOTAL__",
            "selected_run": "",
            "simInsts": "",
            "equal_total_bytes_avg": "",
            "agg_mode": "time_weighted_sum",
        }
        for k in COMP_ORDER:
            row[f"{k}_bytes"] = total_sum.get(k, 0)
            row[f"{k}_pct"] = round(pct(float(total_sum.get(k, 0)), denom), 6)
            row[f"{k}_pct_baselineNorm"] = ""
        return row

    def equal_row() -> Dict[str, object]:
        row: Dict[str, object] = {
            "design": args.design,
            "app": "__EQUAL__",
            "selected_run": "",
            "simInsts": "",
            "equal_total_bytes_avg": round(equal_total_bytes_avg, 6) if equal_total_bytes_avg is not None else "",
            "agg_mode": "equal_weight_mean_pct",
        }
        for k in COMP_ORDER:
            row[f"{k}_bytes"] = ""  # not meaningful for equal-weight
            row[f"{k}_pct"] = round(mean_pct.get(k, 0.0), 6)
            row[f"{k}_pct_baselineNorm"] = round(baseline_norm.get(k, 0.0), 6) if baseline_norm else ""
        return row

    csv_path = Path(args.csv_out)
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()

        for app in apps:
            if app in per_app_comps:
                w.writerow(per_app_row(app))

        if per_app_comps:
            w.writerow(total_row())
            w.writerow(equal_row())

    print(f"\nCSV written to: {csv_path.resolve()}")

if __name__ == "__main__":
    main()
