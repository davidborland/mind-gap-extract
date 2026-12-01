"""Tests for scripts/check_consistency.py."""

import pytest

import check_consistency as cc
import schema


def row(sn="1", **cols):
    r = {c: schema.NA for c in schema.COLUMNS}
    r.update({"Article number": "1", "Study number": sn, "Has user study": "Yes", "Study type": "Main",
              "Total participants": "20", "Count basis": "Analyzed", "Female participants": "8",
              "Male participants": "12", "Gender reported as": "Counts", "Gender term": "gender"})
    r.update({k.replace("_", " "): v for k, v in cols.items()})
    return r


def checks(r):
    return {(c, s) for c, s, _ in cc.row_issues(r)}


def test_clean_row():
    assert cc.row_issues(row()) == []


@pytest.mark.parametrize("cols, expected", [
    ({"Male participants": "14"}, ("gender sum", "error")),
    ({"Male participants": "10"}, ("gender sum", "warning")),
    ({"Male participants": "10", "Non-binary participants": "2"}, None),
    ({"Recruited participants": "18"}, ("recruited", "error")),
    ({"Female participants": "8.5", "Male participants": "11.5"}, ("whole numbers", "error")),
    ({"Total participants": "twenty"}, ("whole numbers", "error")),
    ({"Min age": "19", "Max age": "34", "Mean age": "35.1"}, ("age order", "error")),
    ({"Min age": "40", "Max age": "34"}, ("age order", "error")),
    ({"Min age": "19", "Median age": "18"}, ("age order", "error")),
    ({"Max age": "120"}, ("age range", "warning")),
    ({"Age SD": "-1"}, ("age range", "error")),
    ({"Count basis": "NA"}, ("count basis", "error")),
    ({"Total participants": "NA", "Female participants": "NA", "Male participants": "NA",
      "Gender reported as": "NA", "Gender term": "NA"}, ("count basis", "warning")),
    ({"Gender term": "NA"}, ("gender fields", "error")),
    ({"Female participants": "NA", "Male participants": "NA"}, ("gender fields", "warning")),
])
def test_row_issues(cols, expected):
    found = checks(row(**cols))
    if expected is None:
        assert found == set()
    else:
        assert expected in found, found


def test_paper_issues_single_study():
    assert cc.paper_issues([row("0"), row("1")]) == []
    issues = cc.paper_issues([row("0", Total_participants="22"), row("1")])
    assert [i[1] for i in issues] == ["study 0 total"]


def test_paper_issues_multi_study():
    studies = [row("1"), row("2", Total_participants="30", Female_participants="10", Male_participants="20"),
               row("3", Study_type="Pilot", Total_participants="100")]
    assert cc.paper_issues([row("0", Total_participants="30"), *studies]) == []          # same people
    assert cc.paper_issues([row("0", Total_participants="50", Female_participants="18",
                                Male_participants="32"), *studies]) == []                # all different
    issues = cc.paper_issues([row("0", Total_participants="51", Female_participants="19"), *studies])
    assert {i[1] for i in issues} == {"study 0 total", "study 0 gender"}
    assert cc.paper_issues([row("0", Total_participants="29"), *studies])[0][1] == "study 0 total"


def test_paper_issues_skip_unknown_totals():
    assert cc.paper_issues([row("0", Total_participants="5"), row("1"), row("2", Total_participants="NA")]) == []


def test_check_skips_no_study_papers():
    no = {c: schema.NA for c in schema.COLUMNS} | {"Article number": "2", "Has user study": "No"}
    out = cc.check([no, row("0", Total_participants="21"), row("1")])
    assert {r["Article number"] for r in out} == {"1"}
    assert ("0", "study 0 total") in {(r["Study number"], r["Check"]) for r in out}
