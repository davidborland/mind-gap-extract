"""Builders for synthetic model output and paper records shared by the tests."""

import json

import extract

SYSTEM, SCHEMA, SHA = extract.load_prompt("extract_v1")
STUDY_KEYS = SCHEMA["properties"]["studies"]["items"]["required"]
PLAIN = ("study_number", "notes", "review_flag", "review_reason")


def f(value="NA", *quotes):
    return {"value": value, "quotes": list(quotes)}


def study(n=1, **fields):
    """A schema-valid studies[] entry: every field NA except those given.
    Field values are (value, quote, ...) tuples or a bare value."""
    s = {k: f() for k in STUDY_KEYS if k not in PLAIN}
    s.update(study_number=n, notes="NA", review_flag="No", review_reason="NA")
    s["study_type"] = f("Main")
    s["count_basis"] = f("Analyzed")
    for k, v in fields.items():
        if k in PLAIN:
            s[k] = v
        else:
            s[k] = f(*v) if isinstance(v, tuple) else f(v)
    return s


def paper_total(**fields):
    s = study(**fields)
    for k in ("study_number", "study_label", "study_type", "reused_from"):
        s.pop(k)
    return s


def output(has="Yes", studies=(), total=None, has_quotes=("participants took part",)):
    return {"study_inventory": "test",
            "has_user_study": f(has, *(has_quotes if has == "Yes" else ())),
            "studies": list(studies), "paper_total": total}


def paper(an="1001", **kw):
    p = {"article_number": an, "doi": f"10.1/{an}", "year": "2021", "venue": "IEEE VR",
         "type": "Conference", "title": f"Paper {an}", "first_author": "Ada Lovelace",
         "last_author": "Alan Turing", "n_authors": "3", "period": "2020+"}
    p.update(kw)
    return p


def metadata(author_terms=("virtual reality", "presence"), ieee_terms=()):
    terms = {}
    if author_terms:
        terms["author_terms"] = {"terms": list(author_terms)}
    if ieee_terms:
        terms["ieee_terms"] = {"terms": list(ieee_terms)}
    return {"index_terms": terms}


def response(an, out, status="ok", **kw):
    rec = {"article_number": an, "status": status, "output": out, "raw_text": json.dumps(out)}
    rec.update(kw)
    return rec
