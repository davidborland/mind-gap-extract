"""Split the IEEE VR 2015-2019 papers into tuning and test sets.

The previous paper's hand coding is the reference for validation (PROCESS.md,
"Validation design"). About 40 papers are used to tune the extraction prompt;
the rest are held out and scored once, after the prompt is frozen.

Papers are grouped by study structure in the old coding (no study / one study /
several studies). The tuning set oversamples the harder groups (TUNING below).
Within each group, papers are spread across year and type by systematic
sampling: shuffle with a fixed seed, sort by (year, type, shuffled position),
then take evenly spaced papers. Papers with no old coding can't be scored and
are marked "unscored".

Writes config/split_2015-2019.csv, which is kept in git so the split never
changes. Rerunning reproduces it exactly; the script refuses to overwrite a
different existing split unless --force is given.

    uv run scripts/make_split.py
"""

import argparse
import csv
import random
import sys
from collections import Counter

import papers
import xplore

SEED = 20261122
TUNING = {"multi": 14, "no-study": 8, "single": 18}   # 40 papers
OUT = xplore.ROOT / "config" / "split_2015-2019.csv"
FIELDS = ["article_number", "year", "type", "structure", "old_studies", "split"]


def structure(rows):
    # Count only rows flagged as a study. A few old papers mix flags, e.g.
    # 7064856 (study 1 flagged 0, study 2 flagged 1) and 8797876 (two studies
    # plus a stray no-study row); duplicated no-study rows (7223330, 8797983)
    # count as no study.
    n = sum(r["human.subjects.study"] == "1" for r in rows)
    if n == 0:
        return "no-study", 0
    return ("single" if n == 1 else "multi"), n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="overwrite a different existing split")
    args = ap.parse_args()

    old = papers.load_old_coding()
    rows = []
    for p in papers.load_papers():
        if p["period"] != "2015-2019":
            continue
        an = p["article_number"]
        if an in old:
            group, n = structure(old[an])
        else:
            group, n = "none", ""
        rows.append({"article_number": an, "year": p["year"], "type": p["type"],
                     "structure": group, "old_studies": n,
                     "split": "unscored" if group == "none" else "test"})

    rng = random.Random(SEED)
    for group, k in TUNING.items():
        members = [r for r in rows if r["structure"] == group]
        members.sort(key=lambda r: int(r["article_number"]))   # fixed order before shuffling
        order = list(range(len(members)))
        rng.shuffle(order)
        ranked = sorted(zip(order, members), key=lambda x: (x[1]["year"], x[1]["type"], x[0]))
        step = len(ranked) / k
        for i in range(k):
            ranked[int(i * step + step / 2)][1]["split"] = "tuning"

    rows.sort(key=lambda r: (r["year"], r["type"], int(r["article_number"])))
    text_rows = [[str(r[f]) for f in FIELDS] for r in rows]
    if OUT.exists() and not args.force:
        with open(OUT, newline="", encoding="utf-8") as f:
            existing = list(csv.reader(f))[1:]
        if existing != text_rows:
            sys.exit(f"{OUT.relative_to(xplore.ROOT)} exists and differs; use --force to overwrite")
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(FIELDS)
        w.writerows(text_rows)

    print(f"{len(rows)} papers -> {OUT.relative_to(xplore.ROOT)}")
    counts = Counter((r["split"], r["structure"]) for r in rows)
    for split in ("tuning", "test", "unscored"):
        n = sum(v for (s, _), v in counts.items() if s == split)
        detail = ", ".join(f"{g} {counts[(split, g)]}" for g in ("single", "multi", "no-study", "none")
                           if counts[(split, g)])
        print(f"  {split:9s} {n:3d}  ({detail})")
    print("  tuning by year/type: " + ", ".join(
        f"{y} {t[0]} {n}" for (y, t), n in sorted(Counter(
            (r["year"], r["type"]) for r in rows if r["split"] == "tuning").items())))


if __name__ == "__main__":
    main()
