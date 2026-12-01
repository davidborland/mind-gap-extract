"""Tests for scripts/assemble.py: rows from model output, the Study 0 rules,
quote rows, the corrections file, and build() end to end."""

import csv
import json

import pytest

import assemble
import extract
import schema
from helpers import SCHEMA, metadata, output, paper, paper_total, response, study


def rows_for(out, p=None, md=None):
    assert extract.validate(out, SCHEMA) == [], "fixture must be schema-valid"
    log = []
    rows, quotes = assemble.paper_rows(p or paper(), md if md is not None else metadata(), out, log)
    return rows, quotes, log


def by_study(rows):
    return {r["Study number"]: r for r in rows}


# --- paper-level fields ---------------------------------------------------------

def test_paper_fields_from_index_and_metadata():
    rows, _, _ = rows_for(output("No"), md=metadata(("VR", "gender"), ("Headphones",)))
    r = rows[0]
    assert list(r) == schema.COLUMNS
    assert r["Article number"] == "1001" and r["DOI"] == "10.1/1001" and r["Venue"] == "IEEE VR"
    assert r["Author keywords"] == "VR; gender"
    assert r["IEEE terms"] == "Headphones"


def test_missing_metadata_gives_na():
    rows, _, _ = rows_for(output("No"), p=paper(doi="", last_author=" "), md={})
    r = rows[0]
    assert r["DOI"] == "NA" and r["Last author"] == "NA"
    assert r["Author keywords"] == "NA" and r["IEEE terms"] == "NA"


# --- Has user study = No ------------------------------------------------------------

def test_no_study_gives_one_row():
    rows, quotes, log = rows_for(output("No"))
    assert len(rows) == 1
    r = rows[0]
    assert r["Has user study"] == "No" and r["Study number"] == "NA" and r["Review flag"] == "No"
    assert r["Total participants"] == "NA"
    assert quotes == [] and log == []


def test_no_study_with_studies_listed_is_flagged():
    rows, _, log = rows_for(output("No", [study(1, total_participants=("12", "12 people"))]))
    assert len(rows) == 1
    assert rows[0]["Review flag"] == "Yes" and "[Assembly:" in rows[0]["Notes"]
    assert rows[0]["Total participants"] == "NA"          # dropped, not copied
    assert log[0]["Kind"] == "problem"


def test_yes_without_studies_is_flagged():
    rows, _, log = rows_for(output("Yes", []))
    assert len(rows) == 1 and rows[0]["Review flag"] == "Yes"
    assert log[0]["Kind"] == "problem"


# --- Study 0 rules -------------------------------------------------------------------

def test_single_study_copied_to_study0_with_quotes():
    s = study(1, study_label=("Experiment", "Experiment"),
              total_participants=("24", "24 participants"),
              female_participants=("10", "10 female"))
    rows, quotes, log = rows_for(output("Yes", [s]))
    rows = by_study(rows)
    assert set(rows) == {"0", "1"}
    s0, s1 = rows["0"], rows["1"]
    assert s0["Total participants"] == "24" and s0["Female participants"] == "10"
    assert s0["Notes"] == "Copy of Study 1."
    for col in assemble.STUDY0_NA:
        assert s0[col] == "NA"
    assert s1["Study label"] == "Experiment" and s1["Study type"] == "Main"

    q0 = {(q["Field"], q["Quote"]) for q in quotes if q["Study number"] == "0"}
    assert q0 == {("Total participants", "24 participants"), ("Female participants", "10 female")}
    # The paper-level "Has user study" quote goes on study 1 only.
    assert [q["Study number"] for q in quotes if q["Field"] == "Has user study"] == ["1"]
    assert log == []


def test_pilot_and_reused_are_not_countable():
    studies = [study(1, study_type=("Pilot",), total_participants=("4", "4 pilot participants")),
               study(2, total_participants=("20", "20 participants")),
               study(3, reused_from=("Study 2", "same participants as Study 2"),
                     total_participants=("20", "20 participants"))]
    rows, _, log = rows_for(output("Yes", studies))
    s0 = by_study(rows)["0"]
    assert s0["Total participants"] == "20" and s0["Notes"] == "Copy of Study 2."
    assert log == []


def test_multi_study_uses_paper_total():
    studies = [study(1, total_participants=("12", "12 in study 1")),
               study(2, total_participants=("15", "15 in study 2"))]
    total = paper_total(total_participants=("27", "27 participants in total"))
    rows, quotes, log = rows_for(output("Yes", studies, total))
    s0 = by_study(rows)["0"]
    assert s0["Total participants"] == "27" and s0["Review flag"] == "No"
    assert s0["Study label"] == "NA" and s0["Study type"] == "NA"
    assert ("0", "Total participants", "27 participants in total") in {
        (q["Study number"], q["Field"], q["Quote"]) for q in quotes}
    assert log == []


def test_multi_study_without_paper_total_is_flagged():
    studies = [study(1, total_participants=("12",)), study(2, total_participants=("15",))]
    rows, _, log = rows_for(output("Yes", studies))
    s0 = by_study(rows)["0"]
    assert s0["Total participants"] == "NA" and s0["Review flag"] == "Yes"
    assert "several countable studies" in s0["Notes"]
    assert any(e["Detail"].startswith("Study 0") for e in log)


def test_only_pilots_is_flagged():
    rows, _, log = rows_for(output("Yes", [study(1, study_type=("Pilot",))]))
    s0 = by_study(rows)["0"]
    assert s0["Review flag"] == "Yes" and "no countable study" in s0["Notes"]


def test_paper_total_with_one_countable_study_is_logged():
    rows, _, log = rows_for(output("Yes", [study(1)], paper_total(total_participants=("9", "9"))))
    assert by_study(rows)["0"]["Total participants"] == "9"
    assert [e["Kind"] for e in log] == ["note"]


def test_studies_renumbered_in_model_order():
    rows, _, log = rows_for(output("Yes", [study(3), study(7)], paper_total()))
    assert sorted(by_study(rows)) == ["0", "1", "2"]
    assert len([e for e in log if "renumbered" in e["Detail"]]) == 2


def test_review_flag_and_notes():
    s = study(1, notes="Ages given for 20 of 24.", review_flag="Yes", review_reason="ages incomplete")
    rows, _, _ = rows_for(output("Yes", [s]))
    s1 = by_study(rows)["1"]
    assert s1["Review flag"] == "Yes"
    assert s1["Notes"] == "Ages given for 20 of 24. [Review: ages incomplete]"


def test_blank_quotes_dropped_and_blank_values_become_na():
    s = study(1, total_participants=("", "  ", "24 participants"))
    rows, quotes, _ = rows_for(output("Yes", [s]))
    assert by_study(rows)["1"]["Total participants"] == "NA"
    assert [q["Quote"] for q in quotes if q["Field"] == "Total participants" and q["Study number"] == "1"] \
        == ["24 participants"]


# --- corrections -----------------------------------------------------------------------

def write_corrections(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=assemble.CORRECTION_COLUMNS)
        w.writeheader()
        for r in rows:
            w.writerow({c: "" for c in assemble.CORRECTION_COLUMNS} | r)


@pytest.fixture
def corrections(tmp_path, monkeypatch):
    path = tmp_path / "corrections.csv"
    monkeypatch.setattr(assemble, "CORRECTIONS", path)
    return path


def test_corrections_applied(corrections):
    write_corrections(corrections, [
        {"Article number": "1001", "Field": "Last author", "Value": "Grace Hopper", "Reason": "metadata", "Who": "DB"},
        {"Article number": "1001", "Study number": "1", "Field": "Total participants", "Value": "25"},
        {"Article number": "9999", "Field": "DOI", "Value": "x"},
    ])
    rows, _, _ = rows_for(output("Yes", [study(1, total_participants=("24", "24"))]))
    log = []
    assemble.apply_corrections(rows, log)
    rows = by_study(rows)
    assert rows["0"]["Last author"] == rows["1"]["Last author"] == "Grace Hopper"   # blank study = all rows
    assert rows["1"]["Total participants"] == "25" and rows["0"]["Total participants"] == "24"
    kinds = [e["Kind"] for e in log]
    assert kinds.count("correction") == 3 and kinds.count("correction not applied") == 1


def test_corrections_unknown_field_exits(corrections):
    write_corrections(corrections, [{"Article number": "1001", "Field": "Participants", "Value": "3"}])
    with pytest.raises(SystemExit):
        assemble.load_corrections()


def test_corrections_blank_lines_ignored_and_missing_file_ok(corrections):
    assert assemble.load_corrections() == []
    write_corrections(corrections, [{}])
    assert assemble.load_corrections() == []


# --- build() end to end ----------------------------------------------------------------

def test_build(tmp_path, monkeypatch, corrections):
    p1, p2, p3 = paper("1001"), paper("1002"), paper("1003")
    monkeypatch.setattr(assemble.papers, "load_papers", lambda: [p1, p2, p3])
    monkeypatch.setattr(assemble.papers, "load_metadata", lambda: {"1001": metadata()})
    run = tmp_path / "run"
    (run / "responses").mkdir(parents=True)
    recs = [response("1002", output("No")),
            response("1001", output("Yes", [study(1, total_participants=("24", "24 participants"))])),
            response("1003", None, status="error", error="RuntimeError: stopped: max_tokens")]
    for rec in recs:
        (run / "responses" / f"{rec['article_number']}.json").write_text(json.dumps(rec))

    assemble.build(run)

    with open(run / "dataset.csv", newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert [(r["Article number"], r["Study number"]) for r in rows] == \
        [("1001", "0"), ("1001", "1"), ("1002", "NA")]
    assert list(rows[0]) == schema.COLUMNS
    with open(run / "dataset_quotes.csv", newline="", encoding="utf-8") as f:
        quotes = list(csv.DictReader(f))
    assert list(quotes[0]) == schema.QUOTE_COLUMNS
    assert [q["Study number"] for q in quotes] == ["0", "1", "1"]     # sorted by study
    with open(run / "assembly_log.csv", newline="", encoding="utf-8") as f:
        log = list(csv.DictReader(f))
    assert log == [{"Article number": "1003", "Kind": "no valid response",
                    "Detail": "RuntimeError: stopped: max_tokens"}]
