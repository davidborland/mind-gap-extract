"""Automatic consistency checks on every row of a dataset.csv (validation step 4).

check_quotes.py checks that values are backed by the paper; this script checks
that the values agree with each other. Per study row:

    gender sum       female + male + the other gender columns vs. Total
                     participants: more than the total is an error; fewer is a
                     warning (Q37: recorded as given, Review flag set)
    recruited        Recruited participants below Total participants
    whole numbers    participant counts that aren't whole numbers
    age order        Min <= Mean <= Max and Min <= Median <= Max
    age range        ages outside 3-100, or Age SD negative
    count basis      Total participants given but Count basis NA, or the reverse
    gender fields    Gender reported as / Gender term NA while gender counts are
                     given, or given while there are none

Per paper (Study 0 against the study rows; only countable studies, i.e. not
pilots and not reused):

    study 0 total    one countable study: Study 0 equals it; several: Study 0
                     lies between the largest study and the sum of all of them
    study 0 gender   Study 0 gender counts at most the sum over the studies

Writes <out>/consistency_check.csv (Article number, Study number, Check,
Severity, Detail) and prints counts by check. Exit status 1 if any error.

    uv run scripts/check_consistency.py data/extraction/<run>/dataset.csv
"""

import argparse
import csv
import sys
from collections import Counter, defaultdict
from pathlib import Path

import schema

AGE_MIN, AGE_MAX = 3, 100
COUNT_FIELDS = ["Total participants", "Recruited participants"] + schema.GENDER_COUNT_FIELDS


def num(row, field):
    return schema.to_number(row.get(field))


def row_issues(row):
    """(check, severity, detail) for one study row (Study 0 included)."""
    out = []
    total = num(row, "Total participants")

    for f in COUNT_FIELDS:
        v = num(row, f)
        if not schema.is_na(row.get(f)) and (v is None or v != v.to_integral_value() or v < 0):
            out.append(("whole numbers", "error", f"{f} = {row[f]!r}"))

    genders = {f: num(row, f) for f in schema.GENDER_COUNT_FIELDS if num(row, f) is not None}
    if genders and total is not None:
        s = sum(genders.values())
        if s > total:
            out.append(("gender sum", "error", f"gender counts sum to {s}, more than the total {total}"))
        elif s < total:
            out.append(("gender sum", "warning", f"gender counts sum to {s} of {total}"))

    recruited = num(row, "Recruited participants")
    if recruited is not None and total is not None and recruited < total:
        out.append(("recruited", "error", f"recruited {recruited} < total {total}"))

    lo, hi = num(row, "Min age"), num(row, "Max age")
    for f in ("Mean age", "Median age"):
        v = num(row, f)
        if v is not None and ((lo is not None and v < lo) or (hi is not None and v > hi)):
            out.append(("age order", "error", f"{f} {v} outside {lo}-{hi}"))
    if lo is not None and hi is not None and lo > hi:
        out.append(("age order", "error", f"Min age {lo} > Max age {hi}"))
    for f in ("Min age", "Max age", "Mean age", "Median age"):
        v = num(row, f)
        if v is not None and not AGE_MIN <= v <= AGE_MAX:
            out.append(("age range", "warning", f"{f} = {v}"))
    sd = num(row, "Age SD")
    if sd is not None and sd < 0:
        out.append(("age range", "error", f"Age SD = {sd}"))

    if total is not None and schema.is_na(row.get("Count basis")):
        out.append(("count basis", "error", "Total participants given, Count basis NA"))
    if total is None and not schema.is_na(row.get("Count basis")):
        out.append(("count basis", "warning", f"Count basis {row['Count basis']} with no total"))

    for f in ("Gender reported as", "Gender term"):
        if genders and schema.is_na(row.get(f)):
            out.append(("gender fields", "error", f"gender counts given, {f} NA"))
        if not genders and not schema.is_na(row.get(f)):
            out.append(("gender fields", "warning", f"{f} = {row[f]} with no gender counts"))
    return out


def paper_issues(rows):
    """(study number, check, severity, detail) comparing Study 0 with the study rows."""
    s0 = next((r for r in rows if r["Study number"] == "0"), None)
    if s0 is None:
        return []
    countable = [r for r in rows if r["Study number"] not in ("0", schema.NA)
                 and r["Study type"] != "Pilot" and schema.is_na(r["Reused from"])]
    out = []
    totals = [num(r, "Total participants") for r in countable]
    t0 = num(s0, "Total participants")
    if t0 is not None and totals and None not in totals:
        if len(totals) == 1 and t0 != totals[0]:
            out.append(("0", "study 0 total", "error", f"Study 0 total {t0} != the only study's {totals[0]}"))
        elif len(totals) > 1 and not max(totals) <= t0 <= sum(totals):
            out.append(("0", "study 0 total", "error",
                        f"Study 0 total {t0} outside {max(totals)}-{sum(totals)} (largest study to sum)"))
    for f in schema.GENDER_COUNT_FIELDS:
        v0 = num(s0, f)
        vals = [num(r, f) for r in countable]
        if v0 is not None and vals and None not in vals and v0 > sum(vals):
            out.append(("0", "study 0 gender", "error", f"Study 0 {f} {v0} > sum over studies {sum(vals)}"))
    return out


def check(rows):
    results = []
    by_paper = defaultdict(list)
    for r in rows:
        by_paper[r["Article number"]].append(r)
        if r["Has user study"] == "Yes":
            for chk, sev, detail in row_issues(r):
                results.append({"Article number": r["Article number"], "Study number": r["Study number"],
                                "Check": chk, "Severity": sev, "Detail": detail})
    for an, prs in by_paper.items():
        for sn, chk, sev, detail in paper_issues(prs):
            results.append({"Article number": an, "Study number": sn, "Check": chk,
                            "Severity": sev, "Detail": detail})
    results.sort(key=lambda x: (int(x["Article number"]), x["Study number"]))
    return results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset", type=Path)
    ap.add_argument("--out", type=Path, help="output directory (default: next to the dataset)")
    args = ap.parse_args()
    with open(args.dataset, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    results = check(rows)
    out_dir = args.out or args.dataset.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / "consistency_check.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["Article number", "Study number", "Check", "Severity", "Detail"])
        w.writeheader()
        w.writerows(results)
    counts = Counter((r["Check"], r["Severity"]) for r in results)
    print(f"{len(rows)} rows checked; {len(results)} issues -> {out_dir / 'consistency_check.csv'}")
    for (chk, sev), n in sorted(counts.items()):
        print(f"  {chk:16s} {sev:8s} {n}")
    sys.exit(1 if any(r["Severity"] == "error" for r in results) else 0)


if __name__ == "__main__":
    main()
