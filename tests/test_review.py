"""Tests for scripts/review.py: quote location and highlighting, stratified
sampling, the exact binomial interval, and the sheets on a synthetic run."""

import csv
import random
import sys

import pytest

import review
import schema


# --- Located ------------------------------------------------------------------------------

TEXT = "Twenty-four participants took part (12 female, 12 male), aged 19–34.\nAll were grad-\nuate students."


@pytest.mark.parametrize("quote, found", [
    ("aged 19-34", "aged 19–34"),
    ("TWENTY-FOUR PARTICIPANTS", "Twenty-four participants"),
    ("graduate students", "grad-\nuate students"),
])
def test_located_spans(quote, found):
    loc = review.Located(TEXT)
    [(a, b)] = loc.spans(quote)
    assert TEXT[a:b] == found


def test_located_pieces_and_missing():
    loc = review.Located(TEXT)
    assert [TEXT[a:b] for a, b in loc.spans("Twenty-four … aged 19")] == ["Twenty-four", "aged 19"]
    assert loc.spans("thirty participants") is None
    assert loc.spans("ab") is None
    assert "Not found" in loc.snippets("thirty participants")


def test_snippets_escape_and_mark():
    loc = review.Located("x < y and 24 participants & more")
    s = loc.snippets("24 participants")
    assert "<mark>24 participants</mark>" in s and "&lt;" in s and "&amp;" in s


def test_full_merges_overlapping_marks():
    loc = review.Located(TEXT)
    out = loc.full([("Total", "Twenty-four participants"), ("Female", "participants took part (12 female")])
    assert out.count("<mark") == 1 and 'title="Female; Total"' in out


# --- sampling and statistics -------------------------------------------------------------------

def test_stratified_sample_proportional():
    ids = [str(i) for i in range(1, 101)]
    stratum = lambda i: "a" if int(i) <= 70 else "b"            # noqa: E731
    s = review.stratified_sample(ids, stratum, 10, random.Random(0))
    assert len(s) == 10 and sum(stratum(i) == "a" for i in s) == 7
    assert s == review.stratified_sample(ids, stratum, 10, random.Random(0))      # reproducible
    assert review.stratified_sample(ids[:5], stratum, 10, random.Random(0)) == ids[:5]


def test_stratified_sample_largest_remainder():
    ids = [str(i) for i in range(1, 31)]
    stratum = lambda i: int(i) % 3                              # noqa: E731
    assert len(review.stratified_sample(ids, stratum, 10, random.Random(1))) == 10
    assert len(review.stratified_sample(ids, stratum, 11, random.Random(1))) == 11


@pytest.mark.parametrize("k, n, lo, hi", [
    (0, 40, 0.0, 0.0881),       # standard tables: 0/40 -> 0-8.81%
    (40, 40, 0.9119, 1.0),
    (5, 10, 0.1871, 0.8129),
    (1, 30, 0.00084, 0.1722),
])
def test_clopper_pearson(k, n, lo, hi):
    a, b = review.clopper_pearson(k, n)
    assert a == pytest.approx(lo, abs=2e-4) and b == pytest.approx(hi, abs=2e-4)


# --- sheets on a synthetic run ------------------------------------------------------------------

def write_csv(path, rows, fields):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def read(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


@pytest.fixture
def run(tmp_path, monkeypatch):
    """A run with 2020+ papers: 1..30 with one study, 31..45 with none."""
    text_dir = tmp_path / "text"
    text_dir.mkdir()
    monkeypatch.setattr(review.papers, "TEXT", text_dir)
    rows, quotes = [], []
    for i in range(1, 46):
        an = str(1000 + i)
        venue, year = ("IEEE VR", "2021") if i % 2 else ("ISMAR", "2023")
        base = {c: schema.NA for c in schema.COLUMNS} | {
            "Article number": an, "Venue": venue, "Year": year, "Title": f"P{i}", "Review flag": "No"}
        (text_dir / f"{an}.txt").write_text(f"# P{i}\n\nWe recruited 20 participants (2 non-binary).\n")
        if i > 30:
            rows.append(base | {"Has user study": "No"})
            continue
        study = base | {"Has user study": "Yes", "Total participants": "20", "Count basis": "Analyzed",
                        "Non-binary participants": "2" if i <= 3 else "NA"}
        rows += [study | {"Study number": "0"}, study | {"Study number": "1", "Study type": "Main"}]
        quotes.append({"Article number": an, "Study number": "1", "Field": "Total participants",
                       "Quote": "20 participants"})
    rows[1]["Review flag"] = "Yes"
    rows[1]["Notes"] = "[Review: check]"
    d = tmp_path / "run"
    d.mkdir()
    write_csv(d / "dataset.csv", rows, schema.COLUMNS)
    write_csv(d / "dataset_quotes.csv", quotes, schema.QUOTE_COLUMNS)
    return d


def cli(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["review.py", *map(str, args)])
    review.main()


def test_audit_sheet(run, monkeypatch):
    cli(monkeypatch, "audit", run)
    lines = read(run / "review" / "audit.csv")
    picked = {ln["Article number"] for ln in lines}
    assert len(picked) == 40
    assert sum(int(an) > 1030 for an in picked) == 10                 # no-study quota
    assert sum(ln["Field"] == "(paper)" for ln in lines) == 40
    total = next(ln for ln in lines if ln["Field"] == "Total participants" and ln["Study number"] == "1")
    assert total["Quotes"] == "20 participants"
    html_text = (run / "review" / "audit.html").read_text()
    assert "<mark" in html_text and "Full text" in html_text

    with pytest.raises(SystemExit, match="exists"):
        cli(monkeypatch, "audit", run)                                # never overwrites review work
    cli(monkeypatch, "audit", run, "--force")
    assert read(run / "review" / "audit.csv") == lines               # same seed, same sample


def test_audit_scoring(run, monkeypatch, capsys):
    cli(monkeypatch, "audit", run)
    path = run / "review" / "audit.csv"
    lines = read(path)
    first = lines[0]["Article number"]
    for ln in lines:
        if ln["Article number"] == first:
            if ln["Field"] == "(paper)":
                ln["Verdict"] = "done"
            if ln["Field"] == "Total participants" and ln["Study number"] == "1":
                ln["Verdict"], ln["Correct value"] = "wrong", "19"
    write_csv(path, lines, review.AUDIT_COLUMNS)
    cli(monkeypatch, "score", run)
    out = capsys.readouterr().out
    assert "1 of 40 papers done" in out
    assert "Total participants         right 1/2" in out              # Study 0 right, Study 1 wrong


def test_rare_gender_sheet(run, monkeypatch):
    cli(monkeypatch, "rare-gender", run)
    lines = read(run / "review" / "rare_gender.csv")
    assert [(ln["Article number"], ln["Study number"]) for ln in lines] == [
        (a, s) for a in ("1001", "1002", "1003") for s in ("0", "1")]
    assert all(ln["Field"] == "Non-binary participants" for ln in lines)


def test_queue_sheet(run, monkeypatch):
    write_csv(run / "quote_check.csv", [
        {"Article number": "1001", "Study number": "1", "Field": "Total participants", "Value": "20",
         "Quote": "21 participants", "Status": "not found", "Detail": ""},
        {"Article number": "1002", "Study number": "1", "Field": "Total participants", "Value": "20",
         "Quote": "20 participants", "Status": "exact", "Detail": ""}],
        ["Article number", "Study number", "Field", "Value", "Quote", "Status", "Detail"])
    write_csv(run / "consistency_check.csv", [
        {"Article number": "1004", "Study number": "1", "Check": "gender sum", "Severity": "error", "Detail": "x"}],
        ["Article number", "Study number", "Check", "Severity", "Detail"])
    cli(monkeypatch, "queue", run)
    lines = read(run / "review" / "queue.csv")
    assert [(ln["Article number"], ln["Source"]) for ln in lines] == [
        ("1001", "quote check"), ("1001", "review flag"), ("1004", "consistency (error)")]
    assert "Not found in the paper" in (run / "review" / "queue.html").read_text()


def test_adjudicate_and_score(run, monkeypatch, capsys):
    comp = run / "compare_test"
    comp.mkdir()
    comps = ([{"Article number": "1001", "Study number": "1", "Field": "Total participants",
               "Old": "20", "New": "20", "Outcome": "agree", "Quote": "20 participants"}] * 40
             + [{"Article number": "1002", "Study number": "1", "Field": "Total participants",
                 "Old": "22", "New": "20", "Outcome": "to adjudicate", "Quote": "20 participants"}] * 4
             + [{"Article number": "1003", "Study number": "1", "Field": "Total participants",
                 "Old": "22", "New": "20", "Outcome": "rule difference (recruited)", "Quote": ""}] * 2)
    write_csv(comp / "comparisons.csv", comps, list(comps[0]))
    cli(monkeypatch, "adjudicate", run)
    adj = read(run / "review" / "adjudicate_test.csv")
    assert len(adj) == 4 and len(read(run / "review" / "spotcheck_test.csv")) == 30
    for ln, v in zip(adj, ["pipeline right", "pipeline right", "old right", "rule difference"]):
        ln["Adjudication"] = v
    write_csv(run / "review" / "adjudicate_test.csv", adj, review.ADJ_FIELDS)
    cli(monkeypatch, "score", run)
    out = capsys.readouterr().out
    # (40 agree + 2 pipeline right) / (46 - 2 auto rule - 1 adjudicated rule) = 42/43
    assert "42/43 = 97.7%" in out
