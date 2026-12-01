"""Review sheets for the manual steps of the validation design (PROCESS.md),
and scoring of the filled-in sheets.

Each sheet is a CSV to fill in (in a spreadsheet; it is the record) plus an
HTML page next to it for reading: every quote shown in context in the paper's
text, highlighted. Sheets are written to <run>/review/ and never overwritten
once they exist (--force to regenerate an unfilled sheet). Samples are drawn
with fixed seeds, so regenerating gives the same sample.

    adjudicate   Step 2: every old-vs-new disagreement left after automatic
                 sorting (a random 100 if there are more than 150), and the
                 spot-check of 30 random agreements. Needs compare_old.py's
                 output in <run>/compare_<split>/.
                 Verdicts: pipeline right / old right / rule difference /
                 ambiguous (spot-check: right / wrong).
    audit        Step 3: 40 papers from 2020+, stratified by venue and year,
                 10 of them papers the pipeline calls no-study. One line per
                 field per study row. Mark only wrong values ("wrong", with the
                 right value), then mark the paper's "(paper)" line "done" and
                 note anything missed (a study, a gender category); blanks on a
                 done paper count as right.
    rare-gender  Step 3: every row with a non-binary, prefer-not-to-say,
                 not-reported or other gender count (a random 100 if more).
                 Verdicts: right / wrong.
    queue        Step 4: the correction queue. Failed quote checks
                 (check_quotes.py), consistency errors and warnings
                 (check_consistency.py), model review flags and assembly
                 problems, one line each. Decisions go in Decision; fixes go in
                 config/corrections.csv.
    score        Reads the filled sheets and reports the validation figures
                 with 95% confidence intervals.

    uv run scripts/review.py adjudicate data/extraction/<run> [--split test]
    uv run scripts/review.py audit data/extraction/<run>
    uv run scripts/review.py rare-gender data/extraction/<run>
    uv run scripts/review.py queue data/extraction/<run>
    uv run scripts/review.py score data/extraction/<run> [--split test]
"""

import argparse
import csv
import html
import math
import random
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import papers
import schema

SEEDS = {"adjudicate": 1, "spotcheck": 2, "audit": 3, "rare-gender": 4}
ADJUDICATE_CAP, ADJUDICATE_SAMPLE = 150, 100
SPOTCHECK_N = 30
AUDIT_N, AUDIT_NO_STUDY = 40, 10
RARE_CAP = 100
RARE_FIELDS = ["Non-binary participants", "Prefer not to say", "Gender not reported", "Other gender"]
CONTEXT = 300           # characters of context either side of a quote

ADJ_VERDICTS = {"pipeline right", "old right", "rule difference", "ambiguous"}
RW_VERDICTS = {"right", "wrong"}

# Fields the audit checks, per row kind.
STUDY_FIELDS = ["Study label", "Study type", "Reused from", "Total participants", "Count basis",
                "Recruited participants", *schema.GENDER_COUNT_FIELDS, "Other descriptors",
                "Gender reported as", "Min age", "Max age", "Mean age", "Median age", "Age SD",
                "Age reported as", "Gender term"]
STUDY0_FIELDS = [f for f in STUDY_FIELDS if f not in ("Study label", "Study type", "Reused from")]


# ---------------------------------------------------------------- I/O

def load_csv(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write_sheet(path, rows, fields, force):
    if path.exists() and not force:
        sys.exit(f"{path} exists (it may hold review work); --force to overwrite")
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def need(path, hint):
    if not path.exists():
        sys.exit(f"{path} not found; run {hint} first")
    return path


class Run:
    def __init__(self, run_dir):
        self.dir = Path(run_dir)
        self.review = self.dir / "review"
        self.rows = load_csv(need(self.dir / "dataset.csv", "extract.py / assemble.py"))
        self.quotes = defaultdict(list)
        qpath = self.dir / "dataset_quotes.csv"
        if qpath.exists():
            for q in load_csv(qpath):
                self.quotes[(q["Article number"], q["Study number"], q["Field"])].append(q["Quote"])
        self.by_paper = defaultdict(list)
        for r in self.rows:
            self.by_paper[r["Article number"]].append(r)
        self._texts = {}

    def text(self, an):
        if an not in self._texts:
            path = papers.TEXT / f"{an}.txt"
            self._texts[an] = Located(path.read_text(encoding="utf-8") if path.exists() else "")
        return self._texts[an]

    def quotes_for(self, an, sn, field):
        return self.quotes.get((an, sn, field), [])


# ---------------------------------------------------------------- locating quotes

class Located:
    """A paper's text, with quotes located the way check_quotes.py matches them
    loosely (letters and digits only, case and accents folded), so a quote
    that passed the check can always be highlighted."""

    def __init__(self, text):
        self.text = text
        chars, pos = [], []
        for i, ch in enumerate(text):
            for c in schema.fold(ch):
                if c.isascii() and c.isalnum():
                    chars.append(c)
                    pos.append(i)
        self.norm, self.pos = "".join(chars), pos

    def spans(self, quote):
        """Character spans of the quote's pieces in the text; None if a piece isn't found."""
        out = []
        for piece in re.split(r"…|\.\.\.", quote):
            key = "".join(c for c in schema.fold(piece) if c.isascii() and c.isalnum())
            if len(key) < 3:
                continue
            k = self.norm.find(key)
            if k < 0:
                return None
            out.append((self.pos[k], self.pos[k + len(key) - 1] + 1))
        return out or None

    def snippets(self, quote):
        """HTML: each located piece with CONTEXT characters either side, highlighted."""
        spans = self.spans(quote)
        if not spans:
            return f'<p class="missing">Not found in the paper: “{html.escape(quote)}”</p>'
        parts = []
        for a, b in spans:
            lo, hi = max(0, a - CONTEXT), min(len(self.text), b + CONTEXT)
            parts.append('<p class="ctx">' + ("…" if lo else "") + html.escape(self.text[lo:a])
                         + "<mark>" + html.escape(self.text[a:b]) + "</mark>"
                         + html.escape(self.text[b:hi]) + ("…" if hi < len(self.text) else "") + "</p>")
        return "".join(parts)

    def full(self, labelled_quotes):
        """HTML: the whole text with every located quote highlighted (title = its fields)."""
        marks = defaultdict(set)
        for label, q in labelled_quotes:
            for a, b in self.spans(q) or []:
                marks[(a, b)].add(label)
        merged = []
        for (a, b), labels in sorted(marks.items()):
            if merged and a <= merged[-1][1]:
                pa, pb, pl = merged[-1]
                merged[-1] = (pa, max(pb, b), pl | labels)
            else:
                merged.append((a, b, set(labels)))
        out, at = [], 0
        for a, b, labels in merged:
            out.append(html.escape(self.text[at:a]))
            out.append(f'<mark title="{html.escape("; ".join(sorted(labels)))}">'
                       f"{html.escape(self.text[a:b])}</mark>")
            at = b
        out.append(html.escape(self.text[at:]))
        return '<pre class="paper">' + "".join(out) + "</pre>"


# ---------------------------------------------------------------- HTML

CSS = """
:root { --bg:#fbfbf9; --fg:#1d1d1b; --muted:#6b6b66; --line:#deded8; --card:#ffffff;
        --mark:#ffe58a; --bad:#b42318; --head:#f1f0ea; }
@media (prefers-color-scheme: dark) { :root { --bg:#161615; --fg:#ececea; --muted:#a3a39d;
        --line:#3a3a37; --card:#1f1f1d; --mark:#6b5a12; --bad:#ff8a7a; --head:#2a2a27; } }
body { background:var(--bg); color:var(--fg); font:15px/1.5 system-ui, sans-serif;
       max-width:1100px; margin:0 auto; padding:16px; }
h1 { font-size:1.4em; } h2 { font-size:1.1em; margin:0 0 .4em; }
.intro { color:var(--muted); }
section { background:var(--card); border:1px solid var(--line); border-radius:8px;
          padding:12px 16px; margin:16px 0; }
table { border-collapse:collapse; width:100%; font-size:.93em; }
th, td { text-align:left; vertical-align:top; padding:4px 8px; border-top:1px solid var(--line); }
th { background:var(--head); }
td.id { color:var(--muted); white-space:nowrap; }
.ctx { margin:.3em 0 .6em; font-size:.92em; }
.missing { color:var(--bad); }
mark { background:var(--mark); color:inherit; padding:0 1px; }
pre.paper { white-space:pre-wrap; font:13px/1.45 ui-monospace, monospace; max-height:70vh; overflow:auto; }
details summary { cursor:pointer; color:var(--muted); }
"""


def page(title, intro, sections):
    return (f"<!doctype html><html lang='en'><head><meta charset='utf-8'>"
            f"<meta name='viewport' content='width=device-width, initial-scale=1'>"
            f"<title>{html.escape(title)}</title><style>{CSS}</style></head><body>"
            f"<h1>{html.escape(title)}</h1><p class='intro'>{intro}</p>{''.join(sections)}</body></html>")


def section(heading, rows, columns, contexts="", extra=""):
    """A paper's block: a table of sheet lines (with their sheet line numbers) and quote contexts."""
    head = "".join(f"<th>{html.escape(c)}</th>" for c in ["Line", *columns])
    body = "".join("<tr><td class='id'>" + str(n) + "</td>"
                   + "".join(f"<td>{html.escape(str(r.get(c, '')))}</td>" for c in columns) + "</tr>"
                   for n, r in rows)
    return (f"<section><h2>{html.escape(heading)}</h2><table><tr>{head}</tr>{body}</table>"
            f"{contexts}{extra}</section>")


def write_html(path, title, intro, sections):
    path.write_text(page(title, intro, sections), encoding="utf-8")


def contexts_html(run, an, items):
    """Quote contexts for (label, quote) pairs."""
    out = []
    for label, q in items:
        out.append(f"<p><b>{html.escape(label)}</b></p>{run.text(an).snippets(q)}")
    return "".join(out)


def by_paper(lines):
    groups = defaultdict(list)
    for n, ln in enumerate(lines, 2):        # line 1 is the CSV header
        groups[ln["Article number"]].append((n, ln))
    return groups


def paper_heading(run, an):
    r = run.by_paper.get(an, [{}])[0]
    return f"{an} · {r.get('Venue', '')} {r.get('Year', '')} · {r.get('Title', '')}"


# ---------------------------------------------------------------- sampling and statistics

def stratified_sample(ids, stratum, n, rng):
    """n ids drawn proportionally from each stratum (largest remainder), sorted."""
    ids = sorted(ids, key=int)
    if n >= len(ids):
        return ids
    groups = defaultdict(list)
    for i in ids:
        groups[stratum(i)].append(i)
    quota = {g: n * len(m) / len(ids) for g, m in groups.items()}
    take = {g: int(q) for g, q in quota.items()}
    for g in sorted(groups, key=lambda g: (-(quota[g] - take[g]), str(g)))[:n - sum(take.values())]:
        take[g] += 1
    picked = []
    for g in sorted(groups, key=str):
        picked += rng.sample(groups[g], take[g])
    return sorted(picked, key=int)


def binom_cdf(k, n, p):
    if p <= 0:
        return 1.0
    if p >= 1:
        return 1.0 if k >= n else 0.0
    return sum(math.exp(math.lgamma(n + 1) - math.lgamma(i + 1) - math.lgamma(n - i + 1)
                        + i * math.log(p) + (n - i) * math.log1p(-p)) for i in range(k + 1))


def clopper_pearson(k, n, alpha=0.05):
    """Exact two-sided (1 - alpha) interval for a proportion k/n."""
    if n == 0:
        return (float("nan"), float("nan"))

    def solve(f):
        lo, hi = 0.0, 1.0
        for _ in range(60):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if f(mid) else (lo, mid)
        return (lo + hi) / 2

    lower = 0.0 if k == 0 else solve(lambda p: 1 - binom_cdf(k - 1, n, p) < alpha / 2)
    upper = 1.0 if k == n else solve(lambda p: binom_cdf(k, n, p) > alpha / 2)
    return lower, upper


def pct(k, n):
    if n == 0:
        return "n/a"
    lo, hi = clopper_pearson(k, n)
    return f"{k}/{n} = {100 * k / n:.1f}% (95% CI {100 * lo:.1f}-{100 * hi:.1f}%)"


# ---------------------------------------------------------------- adjudicate

ADJ_FIELDS = ["Article number", "Study number", "Field", "Old", "New", "Outcome", "Quote",
              "Adjudication", "Adjudicator notes"]
SPOT_FIELDS = ["Article number", "Study number", "Field", "Old", "New", "Quote", "Verdict", "Notes"]


def cmd_adjudicate(run, args):
    comps = load_csv(need(run.dir / f"compare_{args.split}" / "comparisons.csv",
                          f"compare_old.py {run.dir / 'dataset.csv'} --split {args.split}"))
    todo = [c for c in comps if c["Outcome"] == "to adjudicate"]
    sampled = len(todo) > ADJUDICATE_CAP
    if sampled:
        todo = sorted(random.Random(SEEDS["adjudicate"]).sample(todo, ADJUDICATE_SAMPLE),
                      key=lambda c: (int(c["Article number"]), c["Study number"], c["Field"]))
    agree = [c for c in comps if c["Outcome"] == "agree" and not schema.is_na(c["Old"])]
    spot = sorted(random.Random(SEEDS["spotcheck"]).sample(agree, min(SPOTCHECK_N, len(agree))),
                  key=lambda c: (int(c["Article number"]), c["Study number"], c["Field"]))

    adj_lines = [{k: c.get(k, "") for k in ADJ_FIELDS} for c in todo]
    spot_lines = [{k: c.get(k, "") for k in SPOT_FIELDS} for c in spot]
    adj_csv = run.review / f"adjudicate_{args.split}.csv"
    spot_csv = run.review / f"spotcheck_{args.split}.csv"
    write_sheet(adj_csv, adj_lines, ADJ_FIELDS, args.force)
    write_sheet(spot_csv, spot_lines, SPOT_FIELDS, args.force)

    for csv_path, lines, cols, title, intro in [
        (adj_csv, adj_lines, ["Study number", "Field", "Old", "New", "Outcome"],
         f"Adjudication ({args.split})",
         f"{len(lines_of(comps, 'to adjudicate'))} disagreements to adjudicate"
         + (f"; a random {ADJUDICATE_SAMPLE} shown (seed {SEEDS['adjudicate']})" if sampled else "")
         + ". Fill in Adjudication in the CSV: " + " / ".join(sorted(ADJ_VERDICTS)) + "."),
        (spot_csv, spot_lines, ["Study number", "Field", "Old", "New"], f"Agreement spot-check ({args.split})",
         f"{len(spot_lines)} random agreements with a value (seed {SEEDS['spotcheck']}). "
         "Fill in Verdict in the CSV: right / wrong."),
    ]:
        sections = []
        for an, group in by_paper(lines).items():
            ctx = contexts_html(run, an, [(f"Line {n}: {ln['Field']} (study {ln['Study number']})", q)
                                          for n, ln in group for q in ln["Quote"].split(" | ") if q])
            sections.append(section(paper_heading(run, an), group, cols, ctx))
        write_html(csv_path.with_suffix(".html"), title, html.escape(intro), sections)
        print(f"{len(lines)} lines -> {csv_path} (+ .html)")


def lines_of(comps, outcome):
    return [c for c in comps if c["Outcome"] == outcome]


# ---------------------------------------------------------------- audit

AUDIT_COLUMNS = ["Article number", "Study number", "Field", "Value", "Quotes", "Quote check",
                 "Verdict", "Correct value", "Notes"]


def quote_status(run):
    """(article, study, field) -> worst quote-check status, if check_quotes.py has run."""
    path = run.dir / "quote_check.csv"
    if not path.exists():
        return {}
    order = ["exact", "case", "loose", "derived", "computed", "value not in quote", "no quote", "not found"]
    worst = {}
    for r in load_csv(path):
        k = (r["Article number"], r["Study number"], r["Field"])
        s = r["Detail"] if r["Detail"] in order else r["Status"]
        if k not in worst or order.index(s) > order.index(worst[k]):
            worst[k] = s
    return worst


def cmd_audit(run, args):
    meta = {an: rs[0] for an, rs in run.by_paper.items()}
    recent = [an for an, r in meta.items() if r["Year"].isdigit() and int(r["Year"]) >= 2020]
    no_study = [an for an in recent if meta[an]["Has user study"] == "No"]
    with_study = [an for an in recent if meta[an]["Has user study"] == "Yes"]
    rng = random.Random(SEEDS["audit"])
    stratum = lambda an: (meta[an]["Venue"], meta[an]["Year"])      # noqa: E731
    n_no = min(AUDIT_NO_STUDY, len(no_study))
    picked = sorted(stratified_sample(no_study, stratum, n_no, rng)
                    + stratified_sample(with_study, stratum, AUDIT_N - n_no, rng), key=int)

    status = quote_status(run)
    lines = []
    for an in picked:
        rows = sorted(run.by_paper[an], key=lambda r: -1 if r["Study number"] == schema.NA else int(r["Study number"]))
        first = rows[0]
        lines.append({"Article number": an, "Study number": "paper", "Field": "(paper)", "Value": "",
                      "Notes": "mark Verdict 'done' when reviewed; note missed studies or categories here"})
        studies = [r for r in rows if r["Study number"] not in ("0", schema.NA)]
        hq = run.quotes_for(an, "1", "Has user study")
        lines.append({"Article number": an, "Study number": "paper", "Field": "Has user study",
                      "Value": first["Has user study"], "Quotes": " | ".join(hq)})
        if first["Has user study"] == "Yes":
            lines.append({"Article number": an, "Study number": "paper", "Field": "Number of studies",
                          "Value": str(len(studies))})
        for r in rows:
            sn = r["Study number"]
            if sn == schema.NA:
                continue
            for f in (STUDY0_FIELDS if sn == "0" else STUDY_FIELDS):
                lines.append({"Article number": an, "Study number": sn, "Field": f, "Value": r[f],
                              "Quotes": " | ".join(run.quotes_for(an, sn, f)),
                              "Quote check": status.get((an, sn, f), "")})
    lines = [{c: ln.get(c, "") for c in AUDIT_COLUMNS} for ln in lines]
    out = run.review / "audit.csv"
    write_sheet(out, lines, AUDIT_COLUMNS, args.force)

    sections = []
    for an, group in by_paper(lines).items():
        labelled = [(f"{ln['Field']} (study {ln['Study number']})", q)
                    for _, ln in group for q in ln["Quotes"].split(" | ") if q]
        notes = [f"Study {r['Study number']}: {r['Notes']}" for r in run.by_paper[an]
                 if not schema.is_na(r["Notes"])]
        extra = ("".join(f"<p class='intro'>{html.escape(n)}</p>" for n in notes)
                 + "<details><summary>Full text with every quote highlighted</summary>"
                 + run.text(an).full(labelled) + "</details>")
        sections.append(section(paper_heading(run, an), group,
                                ["Study number", "Field", "Value", "Quote check"], "", extra))
    write_html(out.with_suffix(".html"), "2020+ audit",
               html.escape(f"{len(picked)} papers from 2020+ ({n_no} the pipeline calls no-study), "
                           f"stratified by venue and year (seed {SEEDS['audit']}). Read each paper's participant "
                           "sections; in the CSV mark wrong values 'wrong' with the Correct value, then mark the "
                           "(paper) line 'done' and note anything missed. Blanks on a done paper count as right."),
               sections)
    print(f"{len(picked)} papers, {len(lines)} lines -> {out} (+ .html)")


# ---------------------------------------------------------------- rare gender

RARE_COLUMNS = ["Article number", "Study number", "Field", "Value", "Other descriptors", "Total participants",
                "Quotes", "Verdict", "Correct value", "Notes"]


def cmd_rare_gender(run, args):
    lines = []
    for r in run.rows:
        for f in RARE_FIELDS:
            v = schema.to_number(r[f])
            if v is not None and v > 0:
                lines.append({"Article number": r["Article number"], "Study number": r["Study number"],
                              "Field": f, "Value": r[f], "Other descriptors": r["Other descriptors"],
                              "Total participants": r["Total participants"],
                              "Quotes": " | ".join(run.quotes_for(r["Article number"], r["Study number"], f))})
    n_all = len(lines)
    if n_all > RARE_CAP:
        lines = random.Random(SEEDS["rare-gender"]).sample(lines, RARE_CAP)
    lines.sort(key=lambda ln: (int(ln["Article number"]), ln["Study number"], ln["Field"]))
    lines = [{c: ln.get(c, "") for c in RARE_COLUMNS} for ln in lines]
    out = run.review / "rare_gender.csv"
    write_sheet(out, lines, RARE_COLUMNS, args.force)
    sections = []
    for an, group in by_paper(lines).items():
        ctx = contexts_html(run, an, [(f"Line {n}: {ln['Field']} (study {ln['Study number']})", q)
                                      for n, ln in group for q in ln["Quotes"].split(" | ") if q])
        sections.append(section(paper_heading(run, an), group,
                                ["Study number", "Field", "Value", "Other descriptors", "Total participants"], ctx))
    write_html(out.with_suffix(".html"), "Rare gender categories",
               html.escape(f"{n_all} rows with a non-binary, prefer-not-to-say, not-reported or other gender count"
                           + (f"; a random {RARE_CAP} shown (seed {SEEDS['rare-gender']})" if n_all > RARE_CAP else "")
                           + ". Fill in Verdict in the CSV: right / wrong."), sections)
    print(f"{len(lines)} of {n_all} lines -> {out} (+ .html)")


# ---------------------------------------------------------------- queue

QUEUE_COLUMNS = ["Article number", "Study number", "Source", "Problem", "Field", "Value", "Quote",
                 "Decision", "Correction filed"]


def cmd_queue(run, args):
    lines = []
    for q in load_csv(need(run.dir / "quote_check.csv", f"check_quotes.py {run.dir / 'dataset.csv'}")):
        problem = q["Status"] if q["Status"] in ("not found", "no quote") else (
            q["Detail"] if q["Detail"] == "value not in quote" else None)
        if problem:
            lines.append({"Article number": q["Article number"], "Study number": q["Study number"],
                          "Source": "quote check", "Problem": problem, "Field": q["Field"],
                          "Value": q["Value"], "Quote": q["Quote"]})
    for c in load_csv(need(run.dir / "consistency_check.csv", f"check_consistency.py {run.dir / 'dataset.csv'}")):
        lines.append({"Article number": c["Article number"], "Study number": c["Study number"],
                      "Source": f"consistency ({c['Severity']})", "Problem": f"{c['Check']}: {c['Detail']}"})
    for r in run.rows:
        if r["Review flag"] == "Yes":
            lines.append({"Article number": r["Article number"], "Study number": r["Study number"],
                          "Source": "review flag", "Problem": r["Notes"]})
    log = run.dir / "assembly_log.csv"
    for e in load_csv(log) if log.exists() else []:
        if e["Kind"] in ("problem", "no valid response", "correction not applied"):
            lines.append({"Article number": e["Article number"], "Study number": "",
                          "Source": f"assembly ({e['Kind']})", "Problem": e["Detail"]})
    lines.sort(key=lambda ln: (int(ln["Article number"]), ln["Study number"], ln["Source"]))
    lines = [{c: ln.get(c, "") for c in QUEUE_COLUMNS} for ln in lines]
    out = run.review / "queue.csv"
    write_sheet(out, lines, QUEUE_COLUMNS, args.force)
    sections = []
    for an, group in by_paper(lines).items():
        ctx = contexts_html(run, an, [(f"Line {n}: {ln['Field']} (study {ln['Study number']})", ln["Quote"])
                                      for n, ln in group if ln["Quote"]])
        sections.append(section(paper_heading(run, an), group,
                                ["Study number", "Source", "Problem", "Field", "Value"], ctx))
    write_html(out.with_suffix(".html"), "Correction queue",
               html.escape(f"{len(lines)} items in {len(by_paper(lines))} papers. Record each decision in "
                           "Decision; file fixes in config/corrections.csv and mark Correction filed."),
               sections)
    print(f"{len(lines)} items -> {out} (+ .html); by source: "
          f"{dict(Counter(ln['Source'] for ln in lines))}")


# ---------------------------------------------------------------- score

def verdicts(lines, column, allowed, path):
    bad = [(n, ln[column]) for n, ln in enumerate(lines, 2) if ln[column].strip() and ln[column].strip() not in allowed]
    if bad:
        print(f"  {path.name}: unrecognized {column} on lines {bad[:5]} (allowed: {sorted(allowed)})")
    return Counter(ln[column].strip() for ln in lines)


def cmd_score(run, args):
    out = []
    comp_path = run.dir / f"compare_{args.split}" / "comparisons.csv"
    adj = run.review / f"adjudicate_{args.split}.csv"
    if comp_path.exists() and adj.exists():
        comps = load_csv(comp_path)
        oc = Counter(c["Outcome"] for c in comps)
        lines = load_csv(adj)
        v = verdicts(lines, "Adjudication", ADJ_VERDICTS, adj)
        done = sum(v[k] for k in ADJ_VERDICTS)
        n_todo = oc["to adjudicate"]
        out.append(f"Old-data comparison ({args.split}): {len(comps)} comparisons, {oc['agree']} agree, "
                   f"{n_todo} to adjudicate, {len(comps) - oc['agree'] - n_todo} sorted automatically as rule differences")
        out.append(f"  adjudicated {done} of {len(lines)} sheet lines: " + ", ".join(f"{k} {v[k]}" for k in sorted(ADJ_VERDICTS)))
        if done == len(lines) and done:
            scale = n_todo / done
            right = oc["agree"] + v["pipeline right"] * scale
            denom = len(comps) - (len(comps) - oc["agree"] - n_todo) - v["rule difference"] * scale
            out.append(f"  adjudicated accuracy (rule differences excluded): {right:.0f}/{denom:.0f} = "
                       f"{100 * right / denom:.1f}%" + (" (extrapolated from the sample)" if scale != 1 else ""))
            for k in sorted(ADJ_VERDICTS):
                out.append(f"  {k:16s} {pct(v[k], done)} of adjudicated disagreements")
        else:
            out.append("  (accuracy reported once every line is adjudicated)")
    spot = run.review / f"spotcheck_{args.split}.csv"
    if spot.exists():
        lines = load_csv(spot)
        v = verdicts(lines, "Verdict", RW_VERDICTS, spot)
        out.append(f"Agreement spot-check: right {pct(v['right'], v['right'] + v['wrong'])}; "
                   f"{len(lines) - v['right'] - v['wrong']} not yet marked")
    audit = run.review / "audit.csv"
    if audit.exists():
        lines = load_csv(audit)
        done = {ln["Article number"] for ln in lines if ln["Field"] == "(paper)" and ln["Verdict"].strip() == "done"}
        papers_all = {ln["Article number"] for ln in lines}
        checked = [ln for ln in lines if ln["Article number"] in done and ln["Field"] != "(paper)"]
        verdicts(checked, "Verdict", RW_VERDICTS, audit)
        per_field = defaultdict(Counter)
        for ln in checked:
            per_field[ln["Field"]]["wrong" if ln["Verdict"].strip() == "wrong" else "right"] += 1
        missed = [ln for ln in lines if ln["Article number"] in done and ln["Field"] == "(paper)"
                  and ln["Notes"].strip() and not ln["Notes"].startswith("mark Verdict")]
        out.append(f"2020+ audit: {len(done)} of {len(papers_all)} papers done; {len(missed)} with something missed noted")
        tot = Counter()
        for field in sorted(per_field):
            c = per_field[field]
            tot += c
            out.append(f"  {field:26s} right {pct(c['right'], c['right'] + c['wrong'])}")
        out.append(f"  {'all fields':26s} right {pct(tot['right'], tot['right'] + tot['wrong'])}")
    rare = run.review / "rare_gender.csv"
    if rare.exists():
        lines = load_csv(rare)
        v = verdicts(lines, "Verdict", RW_VERDICTS, rare)
        out.append(f"Rare gender rows: right {pct(v['right'], v['right'] + v['wrong'])}; "
                   f"{len(lines) - v['right'] - v['wrong']} not yet marked")
    queue = run.review / "queue.csv"
    if queue.exists():
        lines = load_csv(queue)
        out.append(f"Correction queue: {sum(bool(ln['Decision'].strip()) for ln in lines)} of {len(lines)} decided, "
                   f"{sum(bool(ln['Correction filed'].strip()) for ln in lines)} corrections filed")
    print("\n".join(out) if out else f"no review sheets in {run.review}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["adjudicate", "audit", "rare-gender", "queue", "score"])
    ap.add_argument("run_dir", type=Path, help="data/extraction/<run>")
    ap.add_argument("--split", default="test", choices=["tuning", "test"])
    ap.add_argument("--force", action="store_true", help="overwrite existing sheets")
    args = ap.parse_args()
    run = Run(args.run_dir)
    {"adjudicate": cmd_adjudicate, "audit": cmd_audit, "rare-gender": cmd_rare_gender,
     "queue": cmd_queue, "score": cmd_score}[args.command](run, args)


if __name__ == "__main__":
    main()
