"""Check that every extracted value is backed by a passage that really is in the paper.

Reads the pipeline's dataset.csv and dataset_quotes.csv (formats in schema.py)
and each paper's data/text/<article_number>.txt (from xml_to_text.py), the same
text the model read. For each quote:

    exact       found as is (after Unicode/dash/whitespace normalization)
    case        found ignoring case and accents
    loose       found comparing letters and digits only (e.g. the model
                rejoined a hyphenated line break: "grad-uate" -> "graduate")
    not found   not in the paper: the value is unsupported

Passages joined with "…" or "..." are checked piece by piece. exact, case and
loose all count as verified; loose is reported so it can be looked at.

It also checks, per study row:
    - numeric values (participants, ages) have a quote, and the number appears
      in one of the field's quotes. If it doesn't, a value the prompt allows
      to be computed is checked against the quoted numbers and marked
      "computed": a female/male count that is the difference of two quoted
      numbers ("20 participants, 8 female" -> male 12) or 0 with "all"/"only"
      in the quote; a total that is the sum or difference of quoted numbers
      ("12 women and 8 men" -> 20; "24 took part, 2 excluded" -> 22). Anything
      else is "value not in quote", a warning (gender counts from percentages
      are exempt);
    - verbatim fields (Study label, Other descriptors, Age reported as) appear
      in the paper themselves;
    - Study 0 values may lack a quote (they're often totals or copies), which
      is reported as "derived", not a failure.

Writes <out>/quote_check.csv (one line per checked value) and prints a summary
by field. Exit status 1 if any value is not found or lacks a required quote.

    uv run scripts/check_quotes.py data/extraction/<run>/dataset.csv
"""

import argparse
import csv
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import papers
import schema

NUMBER_WORDS = {w: str(i) for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen "
    "fourteen fifteen sixteen seventeen eighteen nineteen twenty".split())}
NUMBER_WORDS.update({"thirty": "30", "forty": "40", "fifty": "50", "sixty": "60"})


def alnum(s):
    return re.sub(r"[^0-9a-z]", "", schema.fold(s))


class PaperText:
    """A paper's text in the three normalized forms used for matching."""

    def __init__(self, text):
        self.exact = schema.normalize(text)
        self.case = schema.fold(text)
        self.loose = alnum(text)

    def find(self, quote):
        pieces = [p for p in re.split(r"…|\.\.\.", quote) if len(alnum(p)) >= 3]
        if not pieces:
            return "not found"
        levels = []
        for p in pieces:
            if schema.normalize(p) in self.exact:
                levels.append(0)
            elif schema.fold(p) in self.case:
                levels.append(1)
            elif alnum(p) in self.loose:
                levels.append(2)
            else:
                return "not found"
        return ["exact", "case", "loose"][max(levels)]


def numbers_in(quote):
    """Numbers appearing in a quote, as Decimals, including small number words."""
    s = schema.fold(quote)
    for word, digits in NUMBER_WORDS.items():
        s = re.sub(rf"\b{word}\b", digits, s)
    s = re.sub(r"(\d),(\d{3})\b", r"\1\2", s)      # thousands separator: 1,024 -> 1024
    return {schema.to_number(t) for t in re.findall(r"\d+(?:\.\d+)?|\.\d+", s)}


def computed_from(field, value, qs):
    """Whether value is a count the prompt allows to be computed from the quoted numbers."""
    v = schema.to_number(value)
    nums = set().union(*(numbers_in(q) for q in qs))
    if field in ("Female participants", "Male participants"):
        if v == 0 and re.search(r"\b(all|only|exclusively|solely)\b", schema.fold(" ".join(qs))):
            return True
        return any(a - b == v for a in nums for b in nums if a != b)
    if field == "Total participants":
        if any((a - b == v and a != b) or a + b == v for a in nums for b in nums):
            return True
        return any(a + b + c == v for a in nums for b in nums for c in nums)
    return False


def load_csv(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset", type=Path, help="dataset.csv; dataset_quotes.csv must sit next to it")
    ap.add_argument("--out", type=Path, help="output directory (default: next to the dataset)")
    args = ap.parse_args()
    quotes_path = args.dataset.with_name("dataset_quotes.csv")
    out_dir = args.out or args.dataset.parent
    out_dir.mkdir(parents=True, exist_ok=True)

    rows = load_csv(args.dataset)
    quotes = defaultdict(list)
    for q in load_csv(quotes_path):
        quotes[(q["Article number"], q["Study number"], q["Field"])].append(q["Quote"])

    texts = {}

    def text_for(an):
        if an not in texts:
            texts[an] = PaperText((papers.TEXT / f"{an}.txt").read_text(encoding="utf-8"))
        return texts[an]

    results = []

    def record(row, field, value, quote, status, detail=""):
        results.append({"Article number": row["Article number"], "Study number": row["Study number"],
                        "Field": field, "Value": value, "Quote": quote,
                        "Status": status, "Detail": detail})

    seen_quote_keys = set()
    for row in rows:
        an, sn = row["Article number"], row["Study number"]
        paper = text_for(an)
        study0 = sn == "0"

        if row["Has user study"] == "Yes" and sn in ("1", "NA"):
            qs = quotes.get((an, sn, "Has user study"), [])
            seen_quote_keys.add((an, sn, "Has user study"))
            for q in qs:
                record(row, "Has user study", "Yes", q, paper.find(q))

        for field in schema.NUMERIC_FIELDS + schema.JUDGMENT_FIELDS:
            if field == "Has user study":
                continue
            value = row.get(field, schema.NA)
            key = (an, sn, field)
            qs = quotes.get(key, [])
            seen_quote_keys.add(key)
            if schema.is_na(value):
                continue
            if not qs:
                if field in schema.NUMERIC_FIELDS:
                    record(row, field, value, "", "derived" if study0 else "no quote")
                continue
            value_detail = ""
            if field in schema.NUMERIC_FIELDS:
                from_pct = (field in schema.GENDER_COUNT_FIELDS
                            and row.get("Gender reported as") in ("Percentages", "Both"))
                if not from_pct and not any(schema.to_number(value) in numbers_in(q) for q in qs):
                    value_detail = "computed" if computed_from(field, value, qs) else "value not in quote"
            for q in qs:
                status = paper.find(q)
                record(row, field, value, q, status, value_detail if status != "not found" else "")

        for field in schema.VERBATIM_FIELDS:
            value = row.get(field, schema.NA)
            seen_quote_keys.add((an, sn, field))
            if not schema.is_na(value):
                record(row, field, value, value, paper.find(value))

    orphans = [k for k in quotes if k not in seen_quote_keys]

    with open(out_dir / "quote_check.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(results[0]) if results else ["Status"])
        w.writeheader()
        w.writerows(results)

    by_field = defaultdict(Counter)
    for r in results:
        by_field[r["Field"]][r["Status"]] += 1
        if r["Detail"]:
            by_field[r["Field"]][r["Detail"]] += 1
    statuses = ["exact", "case", "loose", "not found", "no quote", "derived", "computed", "value not in quote"]
    print(f"{len(results)} values checked in {len(texts)} papers -> {out_dir / 'quote_check.csv'}")
    print(f"{'field':26s}" + "".join(f"{s:>19s}" for s in statuses))
    for field in sorted(by_field):
        print(f"{field:26s}" + "".join(f"{by_field[field][s]:19d}" for s in statuses))
    total = Counter(r["Status"] for r in results)
    checked = sum(total[s] for s in ("exact", "case", "loose", "not found"))
    if checked:
        ok = total["exact"] + total["case"] + total["loose"]
        print(f"verified: {ok} of {checked} quotes ({100 * ok / checked:.1f}%)")
    if orphans:
        print(f"{len(orphans)} quote(s) for fields/rows not in the dataset, e.g. {orphans[0]}")
    failed = total["not found"] + total["no quote"]
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
