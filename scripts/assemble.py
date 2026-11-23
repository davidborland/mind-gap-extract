"""Build dataset.csv and dataset_quotes.csv from a run's saved model responses.

Reads data/extraction/<run>/responses/<n>.json (written by extract.py), adds
the paper-level fields from the cached metadata, builds the Study 0 row, applies
the hand-maintained corrections file, and writes into the run directory:

    dataset.csv          one row per study (columns and NA rules: schema.py, PROCESS.md §3)
    dataset_quotes.csv   Article number, Study number, Field, Quote
    assembly_log.csv     papers without a valid response, structural problems
                         found while assembling, and every correction applied

No model calls; rerun freely.

Study 0 (PROCESS.md §3): the model's paper_total when it gave one; otherwise a
copy of the paper's only countable study (not a pilot, not reused). A paper
with two or more countable studies and no paper_total, or with none, gets an
all-NA Study 0 with Review flag set.

Corrections (config/corrections.csv, decided under Q39): one line per fix,
columns Article number, Study number (blank = every row of the paper), Field
(a dataset.csv column), Value, Reason, Who, Date. Applied last, so they win
over both the metadata and the model.

    uv run scripts/assemble.py data/extraction/<run>
"""

import argparse
import csv
import json
import sys
from pathlib import Path

import papers
import schema
import xplore

NA = schema.NA
CORRECTIONS = xplore.ROOT / "config" / "corrections.csv"
CORRECTION_COLUMNS = ["Article number", "Study number", "Field", "Value", "Reason", "Who", "Date"]

# Model output key -> dataset column, for the per-study fields with value + quotes.
FIELDS = {
    "study_label": "Study label", "study_type": "Study type", "reused_from": "Reused from",
    "total_participants": "Total participants", "count_basis": "Count basis",
    "recruited_participants": "Recruited participants",
    "female_participants": "Female participants", "male_participants": "Male participants",
    "non_binary_participants": "Non-binary participants", "prefer_not_to_say": "Prefer not to say",
    "gender_not_reported": "Gender not reported", "other_gender": "Other gender",
    "other_descriptors": "Other descriptors", "gender_reported_as": "Gender reported as",
    "min_age": "Min age", "max_age": "Max age", "mean_age": "Mean age",
    "median_age": "Median age", "age_sd": "Age SD", "age_reported_as": "Age reported as",
    "gender_term": "Gender term",
}
STUDY0_NA = ("Study label", "Study type", "Reused from")


def text(v):
    v = "" if v is None else str(v).strip()
    return v if v else NA


def paper_fields(p, md):
    terms = (md or {}).get("index_terms", {})

    def joined(kind):
        t = terms.get(kind, {}).get("terms", [])
        return "; ".join(t) if t else NA

    return {"Article number": p["article_number"], "DOI": text(p["doi"]), "Year": p["year"],
            "Venue": p["venue"], "Type": p["type"], "Title": p["title"],
            "First author": text(p["first_author"]), "Last author": text(p["last_author"]),
            "Total authors": text(p["n_authors"]),
            "Author keywords": joined("author_terms"), "IEEE terms": joined("ieee_terms")}


def notes_of(entry):
    parts = [] if schema.is_na(entry.get("notes")) else [entry["notes"].strip()]
    if entry.get("review_flag") == "Yes" and not schema.is_na(entry.get("review_reason")):
        parts.append(f"[Review: {entry['review_reason'].strip()}]")
    return " ".join(parts) or NA


def study_row(base, number, entry, quotes):
    """A dataset row from one studies[] or paper_total entry; quotes appended to `quotes`."""
    row = dict(base)
    row["Study number"] = str(number)
    for key, col in FIELDS.items():
        f = entry.get(key)
        if f is None:                       # paper_total has no label/type/reused_from
            row[col] = NA
            continue
        row[col] = text(f["value"])
        for q in f["quotes"]:
            if q and q.strip():
                quotes.append({"Article number": base["Article number"], "Study number": str(number),
                               "Field": col, "Quote": q})
    row["Notes"] = notes_of(entry)
    row["Review flag"] = "Yes" if entry.get("review_flag") == "Yes" else "No"
    return row


def flag(row, problem):
    row["Review flag"] = "Yes"
    row["Notes"] = (("" if schema.is_na(row["Notes"]) else row["Notes"] + " ") + f"[Assembly: {problem}]")


def paper_rows(p, md, out, log):
    """dataset rows and quote rows for one paper's model output."""
    an = p["article_number"]
    base = {c: NA for c in schema.COLUMNS}
    base.update(paper_fields(p, md))
    has = out["has_user_study"]["value"]
    base["Has user study"] = has
    studies = out["studies"]
    rows, quotes = [], []

    if has == "No":
        row = dict(base, **{"Study number": NA, "Review flag": "No"})
        if studies:
            flag(row, f"Has user study No but {len(studies)} studies listed (dropped)")
            log.append({"Article number": an, "Kind": "problem",
                        "Detail": "Has user study No but studies listed"})
        return [row], quotes

    for q in out["has_user_study"]["quotes"]:
        quotes.append({"Article number": an, "Study number": "1", "Field": "Has user study", "Quote": q})
    if not studies:
        row = dict(base, **{"Study number": NA})
        flag(row, "Has user study Yes but no studies listed")
        log.append({"Article number": an, "Kind": "problem", "Detail": "Has user study Yes, no studies"})
        return [row], quotes

    study_rows = []
    for i, s in enumerate(studies, 1):
        r = study_row(base, i, s, quotes)
        if s["study_number"] != i:
            log.append({"Article number": an, "Kind": "note",
                        "Detail": f"model numbered study {i} as {s['study_number']}; renumbered"})
        study_rows.append(r)

    countable = [r for r in study_rows if r["Study type"] != "Pilot" and schema.is_na(r["Reused from"])]
    if out["paper_total"] is not None:
        s0 = study_row(base, 0, out["paper_total"], quotes)
        if len(countable) < 2:
            log.append({"Article number": an, "Kind": "note",
                        "Detail": f"paper_total given with {len(countable)} countable studies; used as given"})
    elif len(countable) == 1:
        src = countable[0]
        s0 = dict(src, **{"Study number": "0", "Notes": f"Copy of Study {src['Study number']}."})
        for q in [q for q in quotes if q["Study number"] == src["Study number"]
                  and q["Field"] not in STUDY0_NA + ("Has user study",)]:
            quotes.append(dict(q, **{"Study number": "0"}))
    else:
        s0 = dict(base, **{"Study number": "0", "Review flag": "No"})
        problem = ("no paper_total for several countable studies" if countable
                   else "no countable study (only pilots or reused studies)")
        flag(s0, problem)
        log.append({"Article number": an, "Kind": "problem", "Detail": f"Study 0: {problem}"})
    for col in STUDY0_NA:
        s0[col] = NA
    rows = [s0] + study_rows
    return rows, quotes


def load_corrections():
    if not CORRECTIONS.exists():
        return []
    with open(CORRECTIONS, newline="", encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if any((v or "").strip() for v in r.values())]
    bad = [r for r in rows if r["Field"] not in schema.COLUMNS]
    if bad:
        sys.exit(f"{CORRECTIONS}: unknown Field in {[(r['Article number'], r['Field']) for r in bad]}")
    return rows


def apply_corrections(rows, log):
    for c in load_corrections():
        an, sn = c["Article number"].strip(), (c["Study number"] or "").strip()
        targets = [r for r in rows if r["Article number"] == an and (not sn or r["Study number"] == sn)]
        if not targets:
            log.append({"Article number": an, "Kind": "correction not applied",
                        "Detail": f"no row for study {sn or 'any'} ({c['Field']})"})
            continue
        for r in targets:
            old = r[c["Field"]]
            r[c["Field"]] = text(c["Value"])
            log.append({"Article number": an, "Kind": "correction",
                        "Detail": f"study {r['Study number']}: {c['Field']} {old!r} -> {r[c['Field']]!r} "
                                  f"({c['Reason']}; {c['Who']} {c['Date']})"})


def study_sort_key(r):
    sn = r["Study number"]
    return (int(r["Article number"]), -1 if sn == NA else int(sn))


def write_csv(path, rows, fields):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def build(run_dir):
    run_dir = Path(run_dir)
    all_papers = {p["article_number"]: p for p in papers.load_papers()}
    metadata = papers.load_metadata()
    rows, quotes, log = [], [], []
    n_ok = 0
    for path in sorted((run_dir / "responses").glob("*.json"), key=lambda p: int(p.stem)):
        rec = json.loads(path.read_text(encoding="utf-8"))
        an = rec["article_number"]
        if rec.get("status") != "ok":
            log.append({"Article number": an, "Kind": "no valid response",
                        "Detail": rec.get("error") or "; ".join(rec.get("schema_errors", []))[:500]})
            continue
        r, q = paper_rows(all_papers[an], metadata.get(an), rec["output"], log)
        rows += r
        quotes += q
        n_ok += 1
    apply_corrections(rows, log)
    rows.sort(key=study_sort_key)
    quotes.sort(key=lambda q: (int(q["Article number"]), -1 if q["Study number"] == NA else int(q["Study number"])))

    write_csv(run_dir / "dataset.csv", rows, schema.COLUMNS)
    write_csv(run_dir / "dataset_quotes.csv", quotes, schema.QUOTE_COLUMNS)
    write_csv(run_dir / "assembly_log.csv", log, ["Article number", "Kind", "Detail"])
    kinds = {}
    for entry in log:
        kinds[entry["Kind"]] = kinds.get(entry["Kind"], 0) + 1
    flagged = sum(r["Review flag"] == "Yes" for r in rows)
    print(f"Assembled {n_ok} papers -> {len(rows)} rows ({flagged} flagged for review), "
          f"{len(quotes)} quotes; log: {kinds or 'empty'}\n-> {run_dir / 'dataset.csv'}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir", type=Path, help="data/extraction/<run>")
    build(ap.parse_args().run_dir)


if __name__ == "__main__":
    main()
