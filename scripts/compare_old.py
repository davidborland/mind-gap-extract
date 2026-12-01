"""Compare the pipeline's output with the previous paper's hand coding (VR 2015-2019).

Implements step 2 of the validation design in PROCESS.md: automatic agreement
figures, plus an adjudication sheet listing every disagreement for a person to
settle. Uses the old-to-new column mapping in PROCESS.md ("Previous dataset").

Inputs:
    dataset.csv (+ dataset_quotes.csv next to it, if present)   the pipeline's output
    config/split_2015-2019.csv                                   which papers to score
    data/IEEEVR2015-2019.xlsx (via papers.load_old_coding)       the old coding

Comparison rules (fixed before scoring; see PROCESS.md):
    - Has user study: old = any row flagged as a study; new = "Has user study".
    - Number of studies: old = rows flagged as a study; new = study rows 1, 2, ...
      excluding Study type "Pilot" (the old coding didn't count pilots).
    - Study rows are compared field by field only where both sides have the same
      number of studies, matched in order. Other papers are listed separately.
    - Values agree when both are NA or they're numerically equal (24.30 = 24.3).
      Old "-", "?", "NA" and blank all mean NA.
    - First author: old surname found in the new name, ignoring spaces, hyphens,
      case and accents, allowing German transliteration (Bönsch = Boensch).
    - Total authors: old author.male + author.female.
    - Disagreements sorted automatically, without review:
        rule difference (recruited): new Total participants differs, but new
            Recruited participants equals the old value;
        rule difference (rounding): a gender count off by 1 where the new
            row says counts were computed from percentages.
      Everything else is "to adjudicate".

Outputs in --out (default: <dataset dir>/compare_<split>/):
    summary.txt          agreement figures (also printed)
    per_field.csv        agreement by field
    comparisons.csv      every comparison, agreements included (review.py draws
                         the agreement spot-check from it)
    adjudication.csv     one line per disagreement, with the quote, and blank
                         Adjudication / Adjudicator notes columns to fill in
                         (pipeline right / old right / rule difference / ambiguous)
    study_count_mismatches.csv

    uv run scripts/compare_old.py data/extraction/<run>/dataset.csv --split test
    uv run scripts/compare_old.py --self-test     # old coding vs itself: must agree 100%
"""

import argparse
import csv
import sys
from collections import Counter, defaultdict
from pathlib import Path

import papers
import schema
import xplore

SPLIT = xplore.ROOT / "config" / "split_2015-2019.csv"
OLD_NA = {"-", "?", "NA", ""}

# (old column, new column) for study-level fields.
STUDY_FIELDS = [
    ("total.participants", "Total participants"),
    ("females", "Female participants"),
    ("males", "Male participants"),
    ("age.min", "Min age"),
    ("age.max", "Max age"),
    ("age.avg", "Mean age"),
    ("age.SD", "Age SD"),
]


GERMAN = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss"})


def name_key(s):
    """Letters only, case and accents folded: "Nguyen-Vo" -> "nguyenvo"."""
    return "".join(c for c in schema.fold(s) if c.isalpha())


def surname_matches(old_surname, full_name):
    """Old surname found in the new name, ignoring spaces, hyphens, case and
    accents, and allowing German transliteration (Bönsch = Boensch)."""
    key = name_key(old_surname.split("_")[0])
    return bool(key) and (key in name_key(full_name) or key in name_key(full_name.translate(GERMAN)))


def old_value(v):
    v = (v or "").strip()
    return schema.NA if v in OLD_NA else v


def old_is_study(r):
    return r["human.subjects.study"] == "1"


def old_authors(r):
    try:
        return str(int(r["author.male"]) + int(r["author.female"]))
    except (TypeError, ValueError):
        return schema.NA


def load_csv(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def kappa(pairs):
    """Cohen's kappa for a list of (a, b) category pairs."""
    n = len(pairs)
    if n == 0:
        return float("nan")
    po = sum(a == b for a, b in pairs) / n
    ca, cb = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / n / n
    return (po - pe) / (1 - pe) if pe < 1 else 1.0


def old_as_dataset(old, meta_rows):
    """The old coding rewritten in the new schema (for --self-test)."""
    rows = []
    for an, olds in old.items():
        p = meta_rows[an]
        base = {c: schema.NA for c in schema.COLUMNS}
        base.update({"Article number": an, "Year": p["year"], "Type": p["type"],
                     "Title": p["title"], "First author": p["first_author"],
                     "Total authors": p["n_authors"], "Review flag": "No"})
        studies = [r for r in olds if old_is_study(r)]
        if not studies:
            rows.append(dict(base, **{"Has user study": "No"}))
            continue
        for i, r in enumerate(studies, 1):
            row = dict(base, **{"Has user study": "Yes", "Study number": str(i), "Study type": "Main"})
            for oc, nc in STUDY_FIELDS:
                row[nc] = old_value(r[oc])
            rows.append(row)
    return rows


def compare(new_rows, quotes, old, split_rows, split_name):
    scored = {r["article_number"] for r in split_rows if r["split"] == split_name}
    new_by_paper = defaultdict(list)
    for r in new_rows:
        new_by_paper[r["Article number"]].append(r)
    meta = {p["article_number"]: p for p in papers.load_papers()}

    missing = sorted(an for an in scored if an not in new_by_paper)
    lines = []          # (field, old, new, outcome, context)
    has_study_pairs, count_mismatch = [], []

    def add(an, study, field, ov, nv, row=None):
        if schema.same_value(ov, nv):
            outcome = "agree"
        else:
            outcome = "to adjudicate"
            if row is not None and field == "Total participants" and schema.same_value(
                    ov, row.get("Recruited participants")):
                outcome = "rule difference (recruited)"
            elif (row is not None and field in schema.GENDER_COUNT_FIELDS
                  and row.get("Gender reported as") in ("Percentages", "Both")
                  and None not in (schema.to_number(ov), schema.to_number(nv))
                  and abs(schema.to_number(ov) - schema.to_number(nv)) <= 1):
                outcome = "rule difference (rounding)"
        lines.append({"Article number": an, "Study number": study, "Field": field,
                      "Old": ov, "New": nv, "Outcome": outcome,
                      "Quote": " | ".join(quotes.get((an, study, field), []))})

    for an in sorted(scored - set(missing), key=int):
        olds, news = old[an], new_by_paper[an]
        old_studies = [r for r in olds if old_is_study(r)]
        new_has = news[0]["Has user study"]
        old_has = "Yes" if old_studies else "No"
        has_study_pairs.append((old_has, new_has))
        add(an, "paper", "Has user study", old_has, new_has)

        # Paper-level metadata fields.
        first = news[0]["First author"]
        add(an, "paper", "First author (surname)", olds[0]["author"],
            olds[0]["author"] if surname_matches(olds[0]["author"], first) else first)
        add(an, "paper", "Total authors", old_authors(olds[0]), news[0]["Total authors"])

        if old_has == "No" or new_has == "No":
            continue
        new_studies = sorted(
            (r for r in news if r["Study number"] not in ("0", "NA") and r["Study type"] != "Pilot"),
            key=lambda r: int(r["Study number"]))
        add(an, "paper", "Number of studies", str(len(old_studies)), str(len(new_studies)))
        if len(old_studies) != len(new_studies):
            count_mismatch.append({"Article number": an, "Old studies": len(old_studies),
                                   "New studies (excl. pilots)": len(new_studies),
                                   "Old totals": "; ".join(old_value(r["total.participants"]) for r in old_studies),
                                   "New totals": "; ".join(r["Total participants"] for r in new_studies)})
            continue
        for o, n in zip(old_studies, new_studies):
            for oc, nc in STUDY_FIELDS:
                add(an, n["Study number"], nc, old_value(o[oc]), n[nc], n)
    return lines, has_study_pairs, count_mismatch, missing


def write_csv(path, rows, fields=None):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields or (list(rows[0]) if rows else ["empty"]))
        w.writeheader()
        w.writerows(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset", nargs="?", type=Path, help="the pipeline's dataset.csv")
    ap.add_argument("--split", default="test", choices=["tuning", "test"])
    ap.add_argument("--out", type=Path)
    ap.add_argument("--self-test", action="store_true",
                    help="compare the old coding, rewritten in the new schema, against itself")
    args = ap.parse_args()

    old = papers.load_old_coding()
    split_rows = load_csv(SPLIT)
    quotes = defaultdict(list)
    if args.self_test:
        meta = {p["article_number"]: p for p in papers.load_papers()}
        new_rows = old_as_dataset(old, meta)
        out = args.out or xplore.DATA / "validation" / f"selftest_{args.split}"
    elif args.dataset:
        new_rows = load_csv(args.dataset)
        qpath = args.dataset.with_name("dataset_quotes.csv")
        if qpath.exists():
            for q in load_csv(qpath):
                quotes[(q["Article number"], q["Study number"], q["Field"])].append(q["Quote"])
        out = args.out or args.dataset.parent / f"compare_{args.split}"
    else:
        ap.error("give a dataset.csv or --self-test")
    out.mkdir(parents=True, exist_ok=True)

    lines, pairs, mismatches, missing = compare(new_rows, quotes, old, split_rows, args.split)

    per_field = defaultdict(Counter)
    for ln in lines:
        per_field[ln["Field"]][ln["Outcome"]] += 1
    outcomes = ["agree", "rule difference (recruited)", "rule difference (rounding)", "to adjudicate"]
    field_rows = []
    for field, c in per_field.items():
        n = sum(c.values())
        field_rows.append({"Field": field, "Compared": n, **{o: c[o] for o in outcomes},
                           "Agreement %": f"{100 * c['agree'] / n:.1f}"})
    write_csv(out / "per_field.csv", field_rows, ["Field", "Compared", *outcomes, "Agreement %"])
    write_csv(out / "comparisons.csv", lines,
              ["Article number", "Study number", "Field", "Old", "New", "Outcome", "Quote"])

    adjud = [dict(ln, **{"Adjudication": "", "Adjudicator notes": ""})
             for ln in lines if ln["Outcome"] != "agree"]
    write_csv(out / "adjudication.csv", adjud,
              ["Article number", "Study number", "Field", "Old", "New", "Outcome", "Quote",
               "Adjudication", "Adjudicator notes"])
    write_csv(out / "study_count_mismatches.csv", mismatches,
              ["Article number", "Old studies", "New studies (excl. pilots)", "Old totals", "New totals"])

    n_scored = sum(r["split"] == args.split for r in split_rows)
    conf = Counter(pairs)
    summary = [
        f"Split: {args.split} ({n_scored} papers; {len(missing)} missing from the dataset)",
        f"Has user study: agreement {100 * sum(a == b for a, b in pairs) / max(len(pairs), 1):.1f}%, "
        f"kappa {kappa(pairs):.3f}",
        f"  old Yes/new Yes {conf[('Yes', 'Yes')]}, old Yes/new No {conf[('Yes', 'No')]}, "
        f"old No/new Yes {conf[('No', 'Yes')]}, old No/new No {conf[('No', 'No')]}",
        f"Papers with a different number of studies: {len(mismatches)} (not compared field by field)",
        "",
        f"{'Field':28s}{'n':>6s}{'agree':>8s}{'recruit':>9s}{'round':>7s}{'adjud.':>8s}{'agree %':>9s}",
    ]
    for fr in field_rows:
        summary.append(f"{fr['Field']:28s}{fr['Compared']:6d}{fr['agree']:8d}"
                       f"{fr['rule difference (recruited)']:9d}{fr['rule difference (rounding)']:7d}"
                       f"{fr['to adjudicate']:8d}{fr['Agreement %']:>9s}")
    total = Counter(ln["Outcome"] for ln in lines)
    summary += ["", f"All comparisons: {len(lines)}; agree {total['agree']}; "
                f"sorted automatically {total['rule difference (recruited)'] + total['rule difference (rounding)']}; "
                f"to adjudicate {total['to adjudicate']}"]
    if missing:
        summary.append(f"Missing papers: {', '.join(missing[:10])}{' ...' if len(missing) > 10 else ''}")
    text = "\n".join(summary) + "\n"
    (out / "summary.txt").write_text(text, encoding="utf-8")
    print(text + f"-> {out}")


if __name__ == "__main__":
    main()
