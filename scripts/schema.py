"""The delivered dataset's columns (PROCESS.md §3) and helpers shared by the
pipeline's checking and comparison scripts.

The extraction pipeline produces two files:

    dataset.csv          one row per study, columns = COLUMNS below
    dataset_quotes.csv   one row per (article, study, field) with the exact
                         passage the value came from: QUOTE_COLUMNS below

Every missing value is the literal string "NA" (never blank, never 0).
"""

import re
import unicodedata
from decimal import Decimal, InvalidOperation

NA = "NA"

COLUMNS = [
    "Article number", "DOI", "Year", "Venue", "Type", "Title",
    "First author", "Last author", "Total authors",
    "Author keywords", "IEEE terms",
    "Has user study", "Study number", "Study label", "Study type", "Reused from",
    "Total participants", "Count basis", "Recruited participants",
    "Female participants", "Male participants", "Non-binary participants",
    "Prefer not to say", "Gender not reported", "Other gender", "Other descriptors",
    "Gender reported as",
    "Min age", "Max age", "Mean age", "Median age", "Age SD", "Age reported as",
    "Gender term", "Notes", "Review flag",
]

QUOTE_COLUMNS = ["Article number", "Study number", "Field", "Quote"]

# Fields taken from the metadata, never from the paper.
METADATA_FIELDS = {"Article number", "DOI", "Year", "Venue", "Type", "Title",
                   "First author", "Last author", "Total authors",
                   "Author keywords", "IEEE terms"}
# Numbers read from the paper: each needs a quote containing it.
NUMERIC_FIELDS = ["Total participants", "Recruited participants",
                  "Female participants", "Male participants", "Non-binary participants",
                  "Prefer not to say", "Gender not reported", "Other gender",
                  "Min age", "Max age", "Mean age", "Median age", "Age SD"]
GENDER_COUNT_FIELDS = ["Female participants", "Male participants", "Non-binary participants",
                       "Prefer not to say", "Gender not reported", "Other gender"]
# Text copied verbatim from the paper: the value itself must appear in the paper.
VERBATIM_FIELDS = ["Study label", "Other descriptors", "Age reported as"]
# Judgments the model makes; a quote is welcome but not required.
JUDGMENT_FIELDS = ["Has user study", "Study type", "Count basis", "Gender reported as",
                   "Gender term", "Reused from"]


def is_na(v):
    return v is None or str(v).strip() in ("", NA)


def to_number(v):
    """Decimal for a numeric string ("24.30" -> 24.30), else None."""
    if is_na(v):
        return None
    s = str(v).strip().replace(",", "").replace("−", "-")
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def same_value(a, b):
    """Values agree: both NA, numerically equal, or equal as normalized text."""
    if is_na(a) and is_na(b):
        return True
    if is_na(a) or is_na(b):
        return False
    na, nb = to_number(a), to_number(b)
    if na is not None and nb is not None:
        return na == nb
    return fold(a) == fold(b)


DASHES = dict.fromkeys(map(ord, "‐‑‒–—―−"), "-")
QUOTES = {ord("‘"): "'", ord("’"): "'", ord("‚"): "'", ord("“"): '"', ord("”"): '"', ord("„"): '"'}


def normalize(s):
    """Unicode, dash, quote and whitespace normalization, case kept."""
    s = unicodedata.normalize("NFKC", str(s)).replace("­", "")
    s = s.translate(DASHES).translate(QUOTES)
    return re.sub(r"\s+", " ", s).strip()


def fold(s):
    """normalize() plus case folding and accent removal, for loose comparisons."""
    s = unicodedata.normalize("NFKD", normalize(s))
    return "".join(c for c in s if not unicodedata.combining(c)).casefold()
