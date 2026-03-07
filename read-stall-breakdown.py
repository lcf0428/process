#!/usr/bin/env python3
import argparse
import csv
import math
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

# Geomean view excludes "total"
GEOMEAN_STATE_ORDER = [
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


def get_denominator(rs: RunStats) -> int:
    if rs.commit_cycleStateCycles is not None and rs.commit_cycleStateCycles > 0:
        return rs.commit_cycleStateCycles
    if rs.commit_breakdown.get("total", 0) > 0:
        return rs.commit_breakdown["total"]
    s = sum(int(v) for v in rs.commit_breakdown.values())
    return s if s > 0 else 1


def pct(cycles: float, denom: float) -> float:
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


def format_float_table(title: str, values: Dict[str, float], state_order: List[str], denom: float) -> None:
    print(f"\n== {title} ==")
    print(f"{'State':<20}{'Cycles':>20}{'Percent':>12}")
    print("-" * 52)

    for s in state_order:
        if s in values:
            cyc = values[s]
            print(f"{s:<20}{cyc:>20.3f}{pct(cyc, denom):>11.2f}%")

    extras = sorted(set(values.keys()) - set(state_order))
    for s in extras:
        cyc = values[s]
        print(f"{s:<20}{cyc:>20.3f}{pct(cyc, denom):>11.2f}%")


def format_equal_weight_table(
    title: str,
    mean_pct: Dict[str, float],
    state_order: List[str],
    equal_total_cycles_avg: Optional[float],
    baseline_equal_total_cycles: Optional[float],
) -> Dict[str, float]:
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


def geomean(values: List[float]) -> float:
    if not values:
        return 0.0
    return math.exp(sum(math.log(v + 1.0) for v in values) / len(values)) - 1.0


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
            "Baseline design's equal_total_cycles_avg. "
            "If set, __EQUAL__ row will include *_pct_baselineNorm."
        ),
    )
    ap.add_argument(
        "--silent",
        action="store_true",
        help="Do not print per-application statistics (only print suite summaries).",
    )
    args = ap.parse_args()

    root = Path(args.root)
    apps = ALL_APPS if args.apps.strip() == "all" else [a.strip() for a in args.apps.split(",") if a.strip()]

    per_app: Dict[str, RunStats] = {}
    all_states_seen = set(STATE_ORDER)

    agg_breakdown: Dict[str, int] = {}
    agg_cycles = 0
    agg_insts = 0

    sum_pct_by_state: Dict[str, float] = {}
    n_apps_used = 0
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

        if not args.silent:
            format_table(app, rs, STATE_ORDER)

        add_dict_sum(agg_breakdown, rs.commit_breakdown)
        if rs.commit_cycleStateCycles is not None:
            agg_cycles += rs.commit_cycleStateCycles
        if rs.simInsts is not None:
            agg_insts += rs.simInsts

        denom_i = float(get_denominator(rs))
        sum_denoms += denom_i

        for st, cyc in rs.commit_breakdown.items():
            sum_pct_by_state[st] = sum_pct_by_state.get(st, 0.0) + pct(int(cyc), int(denom_i))

        n_apps_used += 1

    extras = sorted(all_states_seen - set(STATE_ORDER))
    final_state_order = STATE_ORDER + extras

    geomean_extras = [s for s in extras if s != "total"]
    final_geomean_state_order = GEOMEAN_STATE_ORDER + geomean_extras

    agg = RunStats(
        run_index=-1,
        simInsts=agg_insts if agg_insts > 0 else None,
        commit_breakdown=agg_breakdown,
        commit_cycleStateCycles=agg_cycles if agg_cycles > 0 else None,
    )

    mean_pct: Dict[str, float] = {}
    equal_total_cycles_avg: Optional[float] = None
    if n_apps_used > 0:
        for st in all_states_seen:
            mean_pct[st] = sum_pct_by_state.get(st, 0.0) / float(n_apps_used)
        equal_total_cycles_avg = sum_denoms / float(n_apps_used)

    geo_cycles: Dict[str, float] = {}
    geo_denom = 0.0
    if n_apps_used > 0:
        for st in final_geomean_state_order:
            vals = []
            for app in apps:
                if app in per_app:
                    vals.append(float(per_app[app].commit_breakdown.get(st, 0)))
            geo_cycles[st] = geomean(vals)
        geo_denom = sum(geo_cycles.values())

    if per_app:
        format_table("SUITE TOTAL (time-weighted; sum over apps)", agg, final_state_order)

        baseline_norm_pct = format_equal_weight_table(
            f"SUITE EQUAL-WEIGHT (mean of per-app %; N={n_apps_used})",
            mean_pct,
            final_state_order,
            equal_total_cycles_avg,
            args.baseline_equal_total_cycles,
        )

        format_float_table(
            f"SUITE GEOMEAN-CYCLES (geomean of raw cycles; N={n_apps_used}; excludes total)",
            geo_cycles,
            final_geomean_state_order,
            geo_denom,
        )
    else:
        print("\nNo completed apps parsed (all missing/empty/failed). CSV will still be written with header only.")
        baseline_norm_pct = {}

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
            row[f"{s}_pct_baselineNorm"] = ""
        return row

    def row_for_equal(appname: str) -> Dict[str, object]:
        row: Dict[str, object] = {
            "design": args.design,
            "app": appname,
            "selected_run": "",
            "simInsts": "",
            "cycleStateCycles": round(equal_total_cycles_avg, 6) if equal_total_cycles_avg is not None else "",
            "denom": round(equal_total_cycles_avg, 6) if equal_total_cycles_avg is not None else "",
            "agg_mode": "equal_weight_mean_pct",
        }
        for s in final_state_order:
            row[s] = ""
            row[f"{s}_pct"] = round(mean_pct.get(s, 0.0), 6)
            row[f"{s}_pct_baselineNorm"] = (
                round(baseline_norm_pct.get(s, 0.0), 6) if baseline_norm_pct else ""
            )
        return row

    def row_for_geomean(appname: str) -> Dict[str, object]:
        row: Dict[str, object] = {
            "design": args.design,
            "app": appname,
            "selected_run": "",
            "simInsts": "",
            "cycleStateCycles": round(geo_denom, 6) if geo_denom > 0 else "",
            "denom": round(geo_denom, 6) if geo_denom > 0 else "",
            "agg_mode": "geomean_raw_cycles",
        }
        for s in final_state_order:
            if s == "total":
                row[s] = ""
                row[f"{s}_pct"] = ""
                row[f"{s}_pct_baselineNorm"] = ""
            else:
                cyc = geo_cycles.get(s, 0.0)
                row[s] = round(cyc, 6)
                row[f"{s}_pct"] = round(pct(cyc, geo_denom), 6) if geo_denom > 0 else ""
                row[f"{s}_pct_baselineNorm"] = ""
        return row

    csv_path = Path(args.csv_out)
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()

        for app in apps:
            if app in per_app:
                w.writerow(row_for_cycles(app, per_app[app], agg_mode="per_app"))

        if per_app:
            w.writerow(row_for_cycles("__TOTAL__", agg, agg_mode="time_weighted_sum"))
            w.writerow(row_for_equal("__EQUAL__"))
            w.writerow(row_for_geomean("__GEOMEAN__"))

    # Separate geomean-only CSV
    geomean_csv_path = csv_path.parent / f"geomean_{args.design}.csv"
    with geomean_csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["stall_reason", "cycles", "percent"])
        w.writeheader()
        for s in final_geomean_state_order:
            w.writerow({
                "stall_reason": s,
                "cycles": round(geo_cycles.get(s, 0.0), 6),
                "percent": round(pct(geo_cycles.get(s, 0.0), geo_denom), 6) if geo_denom > 0 else "",
            })

    print(f"\nCSV written to: {csv_path.resolve()}")
    print(f"Geomean CSV written to: {geomean_csv_path.resolve()}")


if __name__ == "__main__":
    main()
