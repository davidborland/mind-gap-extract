"""Tests for scripts/compare_old.py: name matching, kappa, and compare() on a
synthetic old coding, including the automatic rule-difference sorting."""

import math

import pytest

import compare_old as co
import schema


# --- helpers ---------------------------------------------------------------------------

@pytest.mark.parametrize("old, new, ok", [
    ("Nguyen-Vo", "Thinh Nguyen Vo", True),
    ("Boensch", "Andrea Bönsch", True),          # German transliteration of the new name
    ("Bonsch", "Andrea Bönsch", True),           # accents folded
    ("Bönsch", "Andrea Boensch", False),         # one direction only (old coding is ASCII)
    ("Müller", "Jan Muller", True),              # accents folded
    ("Steinicke_2", "Frank Steinicke", True),    # old disambiguation suffix
    ("Smith", "John Smyth", False),
    ("", "Anyone", False),
])
def test_surname_matches(old, new, ok):
    assert co.surname_matches(old, new) is ok


@pytest.mark.parametrize("v, expected", [("-", "NA"), ("?", "NA"), ("", "NA"), (None, "NA"),
                                         (" 24 ", "24"), ("NA", "NA")])
def test_old_value(v, expected):
    assert co.old_value(v) == expected


def test_old_authors():
    assert co.old_authors({"author.male": "3", "author.female": "2"}) == "5"
    assert co.old_authors({"author.male": "?", "author.female": "2"}) == "NA"


def test_kappa():
    assert co.kappa([("Yes", "Yes"), ("No", "No")]) == 1.0
    assert co.kappa([("Yes", "Yes")] * 3) == 1.0                       # one category only
    assert co.kappa([("Yes", "No"), ("No", "Yes")]) == pytest.approx(-1.0)
    assert math.isnan(co.kappa([]))
    # 8 agree out of 10, both raters 50/50 Yes -> po 0.8, pe 0.5
    pairs = [("Yes", "Yes")] * 4 + [("No", "No")] * 4 + [("Yes", "No"), ("No", "Yes")]
    assert co.kappa(pairs) == pytest.approx(0.6)


# --- compare() -----------------------------------------------------------------------------

def old_row(study=True, author="Lovelace", **vals):
    r = {"human.subjects.study": "1" if study else "0", "author": author,
         "author.male": "1", "author.female": "2"}
    r.update({oc: "-" for oc, _ in co.STUDY_FIELDS})
    r.update({k.replace("_", "."): v for k, v in vals.items()})
    return r


def new_row(an, study_number, has="Yes", **cols):
    r = {c: schema.NA for c in schema.COLUMNS}
    r.update({"Article number": an, "Study number": study_number, "Has user study": has,
              "First author": "Ada Lovelace", "Total authors": "3", "Study type": "Main"})
    r.update({k.replace("_", " "): v for k, v in cols.items()})
    return r


@pytest.fixture(autouse=True)
def no_index(monkeypatch):
    monkeypatch.setattr(co.papers, "load_papers", lambda: [])


def run(old, new, scored, quotes=None):
    split = [{"article_number": an, "split": "test"} for an in scored]
    lines, pairs, mismatch, missing = co.compare(new, quotes or {}, old, split, "test")
    return {(ln["Article number"], ln["Study number"], ln["Field"]): ln for ln in lines}, pairs, mismatch, missing


def test_agreement_and_disagreement():
    old = {"1": [old_row(total_participants="24", females="10", males="14", age_avg="25.3")]}
    new = [new_row("1", "0", Total_participants="24"),
           new_row("1", "1", Total_participants="24", Female_participants="10",
                   Male_participants="13", Mean_age="25.30")]
    lines, pairs, mismatch, missing = run(old, new, ["1"], {("1", "1", "Male participants"): ["13 men"]})
    assert pairs == [("Yes", "Yes")] and mismatch == [] and missing == []
    assert lines[("1", "1", "Total participants")]["Outcome"] == "agree"
    assert lines[("1", "1", "Mean age")]["Outcome"] == "agree"            # 25.3 == 25.30
    assert lines[("1", "1", "Min age")]["Outcome"] == "agree"             # both NA
    m = lines[("1", "1", "Male participants")]
    assert m["Outcome"] == "to adjudicate" and m["Quote"] == "13 men"
    assert lines[("1", "paper", "First author (surname)")]["Outcome"] == "agree"
    assert lines[("1", "paper", "Total authors")]["Outcome"] == "agree"
    assert lines[("1", "paper", "Number of studies")]["Outcome"] == "agree"


def test_rule_differences_sorted_automatically():
    old = {"1": [old_row(total_participants="30", females="10", males="20")]}
    new = [new_row("1", "1", Total_participants="28", Recruited_participants="30",
                   Female_participants="11", Male_participants="17", Gender_reported_as="Percentages")]
    lines, *_ = run(old, new, ["1"])
    assert lines[("1", "1", "Total participants")]["Outcome"] == "rule difference (recruited)"
    assert lines[("1", "1", "Female participants")]["Outcome"] == "rule difference (rounding)"
    assert lines[("1", "1", "Male participants")]["Outcome"] == "to adjudicate"    # off by 3


def test_rounding_needs_percentages():
    old = {"1": [old_row(females="10")]}
    new = [new_row("1", "1", Female_participants="11", Gender_reported_as="Counts")]
    lines, *_ = run(old, new, ["1"])
    assert lines[("1", "1", "Female participants")]["Outcome"] == "to adjudicate"


def test_pilots_excluded_and_count_mismatch_listed():
    old = {"1": [old_row(total_participants="12"), old_row(total_participants="20")],
           "2": [old_row(total_participants="8")]}
    new = [new_row("1", "0"), new_row("1", "1", Study_type="Pilot", Total_participants="3"),
           new_row("1", "2", Total_participants="12"), new_row("1", "3", Total_participants="20"),
           new_row("2", "0"), new_row("2", "1", Total_participants="8"), new_row("2", "2", Total_participants="8")]
    lines, _, mismatch, _ = run(old, new, ["1", "2"])
    assert lines[("1", "paper", "Number of studies")]["Outcome"] == "agree"
    assert lines[("1", "2", "Total participants")]["Old"] == "12"          # pilot skipped in matching
    assert lines[("2", "paper", "Number of studies")]["Outcome"] == "to adjudicate"
    assert [m["Article number"] for m in mismatch] == ["2"]
    assert not any(k[0] == "2" and k[1] not in ("paper",) for k in lines)  # no field comparison


def test_has_user_study_disagreement_and_missing():
    old = {"1": [old_row(study=False)], "2": [old_row()], "3": [old_row()]}
    new = [new_row("1", "0"), new_row("1", "1"), new_row("2", "NA", has="No")]
    lines, pairs, _, missing = run(old, new, ["1", "2", "3"])
    assert sorted(pairs) == [("No", "Yes"), ("Yes", "No")]
    assert missing == ["3"]
    assert ("1", "paper", "Number of studies") not in lines            # skipped when either side says No


def test_unscored_papers_ignored():
    old = {"1": [old_row()], "2": [old_row()]}
    new = [new_row("1", "1"), new_row("2", "1")]
    split = [{"article_number": "1", "split": "test"}, {"article_number": "2", "split": "tuning"}]
    lines, pairs, _, _ = co.compare(new, {}, old, split, "test")
    assert {ln["Article number"] for ln in lines} == {"1"}


def test_first_author_mismatch_reports_new_name():
    old = {"1": [old_row(author="Babbage")]}
    lines, *_ = run(old, [new_row("1", "1")], ["1"])
    ln = lines[("1", "paper", "First author (surname)")]
    assert ln["Outcome"] == "to adjudicate" and ln["New"] == "Ada Lovelace"


def test_old_as_dataset_round_trips():
    old = {"1": [old_row(total_participants="24", females="10")], "2": [old_row(study=False)]}
    meta = {an: {"year": "2017", "type": "Conference", "title": "T", "first_author": "Ada Lovelace",
                 "n_authors": "3"} for an in old}
    new = co.old_as_dataset(old, meta)
    lines, pairs, mismatch, _ = run(old, new, ["1", "2"])
    assert all(ln["Outcome"] == "agree" for ln in lines.values())
    assert sorted(pairs) == [("No", "No"), ("Yes", "Yes")] and mismatch == []
