"""Shared access to the paper list and the cached Xplore metadata.

The dataset is the union of two indexes:
    data/index.csv                  2020+ IEEE VR and ISMAR papers
    data/index_2015-2019_test.csv   IEEE VR 2015-2019 papers (previous paper's set)

Metadata (abstracts, keywords, authors) comes from the API responses cached
under data/raw/api/ by xplore.py; nothing here makes an API call.
"""

import csv
import json

import xplore

INDEXES = [
    ("2020+", xplore.DATA / "index.csv"),
    ("2015-2019", xplore.DATA / "index_2015-2019_test.csv"),
]
FULLTEXT = xplore.DATA / "fulltext"
TEXT = xplore.DATA / "text"


def load_papers():
    """All papers in the dataset, as index rows plus a 'period' field."""
    papers = []
    for period, path in INDEXES:
        with open(path, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                r["period"] = period
                papers.append(r)
    ids = [p["article_number"] for p in papers]
    if len(ids) != len(set(ids)):
        raise RuntimeError("an article number appears in more than one index")
    return papers


def load_metadata():
    """Cached Xplore records keyed by article number (str)."""
    records = {}
    for path in sorted(xplore.CACHE_DIR.glob("*.json")):
        response = json.loads(path.read_text(encoding="utf-8")).get("response", {})
        for a in response.get("articles", []):
            records[str(a["article_number"])] = a
    return records


def load_old_coding():
    """The previous paper's hand coding, as {article_number: [study rows]}.

    Reads data/IEEEVR2015-2019.xlsx (one row per study) and joins it to
    data/index_2015-2019_test.csv on year + normalized old title, the same key
    match_previous.py used. Invited papers are dropped. Papers in the index with
    no old coding (8798247, added later) are absent from the result.
    """
    import match_previous

    old = {}
    for r in match_previous.read_xlsx(match_previous.OLD):
        if r["type"] != "invited":
            old.setdefault((r["year"], match_previous.norm(r["title"])), []).append(r)
    coded = {}
    with open(match_previous.OUT, newline="", encoding="utf-8") as f:
        for p in csv.DictReader(f):
            rows = old.get((p["year"], match_previous.norm(p["old_title"])))
            if rows:
                coded[p["article_number"]] = sorted(rows, key=lambda r: int(r["study.number"] or 0))
    return coded
