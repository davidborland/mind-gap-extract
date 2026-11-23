"""Tests for scripts/check_quotes.py: quote matching, number extraction, the
"computed" check for counts the prompt allows the model to derive, and an
end-to-end run of main() on a synthetic paper."""

import csv
import sys
from decimal import Decimal

import pytest

import check_quotes as cq
import schema

D = Decimal


# --- numbers_in ---------------------------------------------------------------

@pytest.mark.parametrize("quote, expected", [
    ("24 participants (8 female)", {D(24), D(8)}),
    ("twelve women and eight men", {D(12), D(8)}),
    ("M=24.30, SD=3.1", {D("24.30"), D("3.1")}),
    ("a total of 1,024 respondents", {D(1024)}),
    ("no numbers here", set()),
])
def test_numbers_in(quote, expected):
    assert cq.numbers_in(quote) == expected


# --- PaperText.find -------------------------------------------------------------

PAPER = ("Twenty-four participants took part (12 female, 12 male), aged 19–34. "
         "Two were excluded due to sickness, leaving 22. "
         "All participants were graduate students.")


@pytest.mark.parametrize("quote, status", [
    ("aged 19-34", "exact"),                       # dash normalized
    ("TWENTY-FOUR PARTICIPANTS", "case"),
    ("grad-uate students", "loose"),               # hyphenation rejoined
    ("took part … leaving 22", "exact"),           # ellipsis pieces checked separately
    ("30 participants took part", "not found"),
    ("took part … leaving 23", "not found"),       # one bad piece fails the quote
])
def test_find(quote, status):
    assert cq.PaperText(PAPER).find(quote) == status


# --- computed_from ------------------------------------------------------------------

@pytest.mark.parametrize("field, value, quotes, expected", [
    # implied gender count: total minus the other count
    ("Male participants", "12", ["20 participants, 8 female"], True),
    ("Female participants", "8", ["20 participants, 12 male"], True),
    ("Male participants", "11", ["20 participants, 8 female"], False),
    # numbers spread over two quotes
    ("Male participants", "12", ["20 participants took part", "8 were female"], True),
    # all one gender
    ("Female participants", "0", ["12 participants, all male"], True),
    ("Female participants", "0", ["only men took part (n = 12)"], True),
    # 0 without "all"/"only" must not pass via n - n = 0
    ("Female participants", "0", ["12 participants"], False),
    # implied total: sum of counts, or recruited minus excluded
    ("Total participants", "20", ["twelve women and eight men"], True),
    ("Total participants", "20", ["10 women and 10 men"], True),
    ("Total participants", "30", ["12 women, 10 men and 8 non-binary participants"], True),
    ("Total participants", "22", ["24 took part", "2 were excluded"], True),
    ("Total participants", "21", ["24 took part", "2 were excluded"], False),
    # other fields are never computed
    ("Non-binary participants", "2", ["20 participants, 18 male or female"], False),
    ("Mean age", "5", ["aged 20 and 15"], False),
])
def test_computed_from(field, value, quotes, expected):
    assert cq.computed_from(field, value, quotes) is expected


# --- main() end to end -------------------------------------------------------------

TEXT = ("We recruited 24 participants; 2 were excluded, leaving 22 for analysis. "
        "Of these, 10 were female. Participants were aged 19-34 (M=24.30). "
        "In the online study, 45% of the 40 respondents were women.")


def run_main(tmp_path, monkeypatch, study_rows, quotes):
    """Write a dataset and quotes for article 123, run check_quotes, return its rows."""
    text_dir = tmp_path / "text"
    text_dir.mkdir()
    (text_dir / "123.txt").write_text(TEXT, encoding="utf-8")
    monkeypatch.setattr(cq.papers, "TEXT", text_dir)

    dataset = tmp_path / "dataset.csv"
    with open(dataset, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=schema.COLUMNS)
        w.writeheader()
        for i, fields in enumerate(study_rows, start=1):
            row = dict.fromkeys(schema.COLUMNS, schema.NA)
            row.update({"Article number": "123", "Has user study": "Yes", "Study number": str(i)})
            row.update(fields)
            w.writerow(row)
    with open(tmp_path / "dataset_quotes.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(schema.QUOTE_COLUMNS)
        for study, field, quote in quotes:
            w.writerow(["123", str(study), field, quote])

    monkeypatch.setattr(sys, "argv", ["check_quotes.py", str(dataset)])
    try:
        cq.main()
    except SystemExit:
        pass
    with open(tmp_path / "quote_check.csv", newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def details(results, field):
    return {(r["Quote"], r["Status"], r["Detail"]) for r in results if r["Field"] == field}


def test_main_classifies_values(tmp_path, monkeypatch):
    results = run_main(
        tmp_path, monkeypatch,
        study_rows=[
            {"Total participants": "22", "Female participants": "10", "Male participants": "12",
             "Mean age": "24.30", "Min age": "19", "Max age": "35"},
            {"Total participants": "40", "Female participants": "18",
             "Gender reported as": "Percentages"},
        ],
        quotes=[
            # value in one of two quotes: both pass
            (1, "Total participants", "We recruited 24 participants"),
            (1, "Total participants", "leaving 22 for analysis"),
            (1, "Female participants", "10 were female"),
            # 22 - 10 = 12, across two quotes
            (1, "Male participants", "leaving 22 for analysis"),
            (1, "Male participants", "10 were female"),
            (1, "Mean age", "(M=24.30)"),
            (1, "Min age", "aged 19-34"),
            (1, "Max age", "aged 19-34"),               # 35 is not there
            (2, "Total participants", "45% of the 40 respondents"),
            (2, "Female participants", "45% of the 40 respondents"),   # from percentage: exempt
        ])

    by_study = lambda s, f: details([r for r in results if r["Study number"] == s], f)
    assert by_study("1", "Total participants") == {
        ("We recruited 24 participants", "exact", ""), ("leaving 22 for analysis", "exact", "")}
    assert {d for _, _, d in by_study("1", "Male participants")} == {"computed"}
    assert by_study("1", "Female participants") == {("10 were female", "exact", "")}
    assert by_study("1", "Mean age") == {("(M=24.30)", "exact", "")}
    assert by_study("1", "Min age") == {("aged 19-34", "exact", "")}
    assert by_study("1", "Max age") == {("aged 19-34", "exact", "value not in quote")}
    assert by_study("2", "Female participants") == {("45% of the 40 respondents", "exact", "")}


def test_main_flags_missing_and_fabricated_quotes(tmp_path, monkeypatch):
    results = run_main(
        tmp_path, monkeypatch,
        study_rows=[{"Total participants": "22", "Female participants": "10"}],
        quotes=[(1, "Total participants", "We recruited 30 participants")])
    assert details(results, "Total participants") == {("We recruited 30 participants", "not found", "")}
    assert details(results, "Female participants") == {("", "no quote", "")}
