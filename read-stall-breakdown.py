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
COMMIT_RE = re.compile(
    r"^\s*board\.processor\.cores\.core\.commit\.cycleStateBreakdown::([A-Za-z0-9_]+)\s+([-+]?\d+)\b"
)
CYCLES_RE = re.compile(
    r"^\s*board\.processor\.cores\.core\.commit\.cycleStateCycles\s+([-+]?\d+)\b"
)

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

# Preferred display / CSV order
STATE_ORDER = [
    "CommitSuccess",
    "Squash",
    "LoadStall",
    "StoreStall",
    "LoadOrder",
    "StoreOrder",
    "ROBEmpty",
    "MemBarrier",
    "WriteBarrier",
    "InstructionFault",
    "NoThreadReady",
    "total",
]

@dataclass
class RunStats:
    run_index: int
    simInsts: Optional[int] = None
    commit_breakdown: Dict[str, int] = field(default_factory=dict)
    commit_cycleStateCycles: Optional[int] = None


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
        m = COMMIT_RE.match(line)
        if m:
            rs.commit_breakdown[m.group(1)] = int(m.group(2))
            continue
        m = CYCLES_RE.match(line)
        if m:
            rs.commit_cycleStateCycles = int(m.group(1))
            continue
    return rs


def pick_run(runs: List[RunStats]) -> RunStats:
    if not runs:
        raise ValueError("No runs found (missing Begin/End markers?)")
    # default: choose the run with maximum simInsts
    return max(runs, key=lambda r: r.simInsts if r.simInsts is not None else -1)


def is_effectively_empty(path: Path) -> bool:
    """Treat file as empty if size==0 or only whitespace/newlines."""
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


def get_denominator(rs: RunStats) -> int:
    """
    Denominator for percentages:
      1) commit.cycleStateCycles if present
      2) cycleStateBreakdown::total if present
      3) sum of breakdown values
    """
    if rs.commit_cycleStateCycles is not None and rs.commit_cycleStateCycles > 0:
        return rs.commit_cycleStateCycles
    if rs.commit_breakdown.get("total", 0) > 0:
        return rs.commit_breakdown["total"]
    s = sum(int(v) for v in rs.commit_breakdown.values())
    return s if s > 0 else 1


def pct(cycles: int, denom: int) -> float:
    return 100.0 * float(cycles) / float(denom) if denom > 0 else 0.0


def format_table(title: str, rs: RunStats, state_order: List[str]) -> None:
    denom = get_denominator(rs)
    print(f"\n== {title} ==")
    print(
        f"Selected run: {rs.run_index}  simInsts={rs.simInsts}  "
        f"cycleStateCycles={rs.commit_cycleStateCycles}  denom={denom}"
    )
    print(f"{'State':<20}{'Cycles':>20}{'Percent':>12}")
    print("-" * 52)

    for s in state_order:
        if s in rs.commit_breakdown:
            cyc = rs.commit_breakdown[s]
            print(f"{s:<20}{cyc:>20}{pct(cyc, denom):>11.2f}%")

    extras = sorted(set(rs.commit_breakdown.keys()) - set(state_order))
    for s in extras:
        cyc = rs.commit_breakdown[s]
        print(f"{s:<20}{cyc:>20}{pct(cyc, denom):>11.2f}%")


def format_equal_weight_table(
    title: str,
    mean_pct: Dict[str, float],
    state_order: List[str],
    equal_total_cycles_avg: Optional[float],
    baseline_equal_total_cycles: Optional[float],
) -> Dict[str, float]:
    """
    Prints equal-weight table (Percent) and optionally baseline-normalized %.

    BaselineNorm is defined as:
      BaselineNorm_s = Percent_s * (equal_total_cycles_avg / baseline_equal_total_cycles)

    So if you run the baseline design and pass baseline_equal_total_cycles equal to its
    printed equal_total_cycles_avg, then Percent == BaselineNorm for baseline.
    """
    print(f"\n== {title} ==")

    baseline_norm_pct: Dict[str, float] = {}

    have_equal_total = equal_total_cycles_avg is not None and equal_total_cycles_avg > 0
    have_baseline = baseline_equal_total_cycles is not None and baseline_equal_total_cycles > 0
    show_baseline = have_equal_total and have_baseline

    if have_equal_total:
        if have_baseline:
            print(
                f"(equal_total_cycles_avg={equal_total_cycles_avg:.3f}, "
                f"baseline_equal_total_cycles={baseline_equal_total_cycles:.3f})"
            )
        else:
            print(f"(equal_total_cycles_avg={equal_total_cycles_avg:.3f})")

    if show_baseline:
        scale = float(equal_total_cycles_avg) / float(baseline_equal_total_cycles)
        print(f"(baseline scale factor = equal_total_cycles_avg / baseline_equal_total_cycles = {scale:.6f})")
        print(f"{'State':<20}{'Percent':>12}{'BaselineNorm':>14}")
        print("-" * 46)
    else:
        print(f"{'State':<20}{'Percent':>12}")
        print("-" * 32)

    def baseline_norm_for_state(st: str) -> float:
        # Percent_s * (equal_total_cycles_avg / baseline_equal_total_cycles)
        return mean_pct.get(st, 0.0) * (float(equal_total_cycles_avg) / float(baseline_equal_total_cycles))

    for s in state_order:
        if s in mean_pct:
            if show_baseline:
                bn = baseline_norm_for_state(s)
                baseline_norm_pct[s] = bn
                print(f"{s:<20}{mean_pct[s]:>11.2f}%{bn:>13.2f}%")
            else:
                print(f"{s:<20}{mean_pct[s]:>11.2f}%")

    extras = sorted(set(mean_pct.keys()) - set(state_order))
    for s in extras:
        if show_baseline:
            bn = baseline_norm_for_state(s)
            baseline_norm_pct[s] = bn
            print(f"{s:<20}{mean_pct[s]:>11.2f}%{bn:>13.2f}%")
        else:
            print(f"{s:<20}{mean_pct[s]:>11.2f}%")

    return baseline_norm_pct


def add_dict_sum(dst: Dict[str, int], src: Dict[str, int]) -> None:
    for k, v in src.items():
        dst[k] = dst.get(k, 0) + int(v)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root", help="Root results directory")
    ap.add_argument("--design", required=True, help="Design suffix in folder <app>_<design>")
    ap.add_argument("--apps", default="all", help="Comma-separated apps or 'all'")
    ap.add_argument("--csv-out", default="commit_breakdown.csv")
    ap.add_argument(
        "--baseline-equal-total-cycles",
        type=float,
        default=None,
        help=(
            "Baseline design's equal_total_cycles_avg (a single number). "
            "Use the printed equal_total_cycles_avg from the baseline run. "
            "If set, __EQUAL__ row will include *_pct_baselineNorm."
        ),
    )
    args = ap.parse_args()

    root = Path(args.root)
    apps = ALL_APPS if args.apps.strip() == "all" else [a.strip() for a in args.apps.split(",") if a.strip()]

    per_app: Dict[str, RunStats] = {}
    all_states_seen = set(STATE_ORDER)

    # Time-weighted aggregate (sum of cycles)
    agg_breakdown: Dict[str, int] = {}
    agg_cycles = 0
    agg_insts = 0

    # Equal-weight aggregate (mean of per-app percentages)
    sum_pct_by_state: Dict[str, float] = {}
    n_apps_used = 0

    # Equal-weight total cycles scalar: average denom across apps
    sum_denoms = 0.0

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

        if not rs.commit_breakdown:
            print(f"Skipping {app}: no commit breakdown found in {stats_path} (partial stats?)")
            continue

        per_app[app] = rs
        all_states_seen.update(rs.commit_breakdown.keys())

        # Per-app table
        format_table(app, rs, STATE_ORDER)

        # Time-weighted totals
        add_dict_sum(agg_breakdown, rs.commit_breakdown)
        if rs.commit_cycleStateCycles is not None:
            agg_cycles += rs.commit_cycleStateCycles
        if rs.simInsts is not None:
            agg_insts += rs.simInsts

        # Equal-weight accumulation
        denom_i = float(get_denominator(rs))
        sum_denoms += denom_i

        # Add this app's % for each state present (missing states are treated as 0% implicitly)
        for st, cyc in rs.commit_breakdown.items():
            sum_pct_by_state[st] = sum_pct_by_state.get(st, 0.0) + pct(int(cyc), int(denom_i))

        n_apps_used += 1

    extras = sorted(all_states_seen - set(STATE_ORDER))
    final_state_order = STATE_ORDER + extras

    # Build time-weighted TOTAL
    agg = RunStats(
        run_index=-1,
        simInsts=agg_insts if agg_insts > 0 else None,
        commit_breakdown=agg_breakdown,
        commit_cycleStateCycles=agg_cycles if agg_cycles > 0 else None,
    )

    # Build equal-weight mean percentages
    mean_pct: Dict[str, float] = {}
    equal_total_cycles_avg: Optional[float] = None
    if n_apps_used > 0:
        for st in all_states_seen:
            mean_pct[st] = sum_pct_by_state.get(st, 0.0) / float(n_apps_used)
        equal_total_cycles_avg = sum_denoms / float(n_apps_used)

    if per_app:
        format_table("SUITE TOTAL (time-weighted; sum over apps)", agg, final_state_order)

        baseline_norm_pct = format_equal_weight_table(
            f"SUITE EQUAL-WEIGHT (mean of per-app %; N={n_apps_used})",
            mean_pct,
            final_state_order,
            equal_total_cycles_avg,
            args.baseline_equal_total_cycles,
        )
    else:
        print("\nNo completed apps parsed (all missing/empty/failed). CSV will still be written with header only.")
        baseline_norm_pct = {}

    # CSV
    base_cols = ["design", "app", "selected_run", "simInsts", "cycleStateCycles", "denom", "agg_mode"]
    cyc_cols = final_state_order
    pct_cols = [f"{s}_pct" for s in final_state_order]
    base_norm_cols = [f"{s}_pct_baselineNorm" for s in final_state_order]
    fields = base_cols + cyc_cols + pct_cols + base_norm_cols

    def row_for_cycles(appname: str, rs: RunStats, agg_mode: str) -> Dict[str, object]:
        denom = get_denominator(rs)
        row: Dict[str, object] = {
            "design": args.design,
            "app": appname,
            "selected_run": rs.run_index if rs.run_index >= 0 else "",
            "simInsts": rs.simInsts if rs.simInsts is not None else "",
            "cycleStateCycles": rs.commit_cycleStateCycles if rs.commit_cycleStateCycles is not None else "",
            "denom": denom,
            "agg_mode": agg_mode,
        }
        for s in final_state_order:
            cyc = rs.commit_breakdown.get(s, 0)
            row[s] = cyc
            row[f"{s}_pct"] = round(pct(int(cyc), int(denom)), 6)
            row[f"{s}_pct_baselineNorm"] = ""  # only for __EQUAL__
        return row

    def row_for_equal(appname: str) -> Dict[str, object]:
        row: Dict[str, object] = {
            "design": args.design,
            "app": appname,
            "selected_run": "",
            "simInsts": "",
            # Store the equal-weight scalar here so you can reuse it as baseline input later.
            "cycleStateCycles": round(equal_total_cycles_avg, 6) if equal_total_cycles_avg is not None else "",
            "denom": round(equal_total_cycles_avg, 6) if equal_total_cycles_avg is not None else "",
            "agg_mode": "equal_weight_mean_pct",
        }
        for s in final_state_order:
            row[s] = ""  # cycles not meaningful for equal-weight row
            row[f"{s}_pct"] = round(mean_pct.get(s, 0.0), 6)
            row[f"{s}_pct_baselineNorm"] = (
                round(baseline_norm_pct.get(s, 0.0), 6) if baseline_norm_pct else ""
            )
        return row

    csv_path = Path(args.csv_out)
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()

        # Per-app rows
        for app in apps:
            if app in per_app:
                w.writerow(row_for_cycles(app, per_app[app], agg_mode="per_app"))

        # Suite rows
        if per_app:
            w.writerow(row_for_cycles("__TOTAL__", agg, agg_mode="time_weighted_sum"))
            w.writerow(row_for_equal("__EQUAL__"))

    print(f"\nCSV written to: {csv_path.resolve()}")


if __name__ == "__main__":
    main()
