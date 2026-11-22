"""Convert each paper's full-text XML into clean text for extraction.

Reads data/fulltext/<article_number>.xml for every paper in the dataset (see
papers.py) and writes data/text/<article_number>.txt:

    # <title>                       (from the cached metadata)
    ## Abstract                     (from the cached metadata; the XML has none)
    ## 1 Introduction               (section headings keep their numbers)
    ...paragraphs...
    Table 2: <caption>
    | cell | cell |                 (one line per table row)
    Figure 3: <caption>             (images themselves are dropped)

Inline math is kept as lightly cleaned LaTeX, because papers often put
statistics there ("$(N=21)$" becomes "(N=21)"). Display equations are kept on
their own lines. Citations keep their visible text ("[11]").

The text files are what the model reads and what extracted quotes are checked
against, so this script must stay deterministic: same XML in, same text out.
Also writes data/text/manifest.csv with per-paper sizes and counts.

    uv run scripts/xml_to_text.py
"""

import csv
import re
import sys
import xml.etree.ElementTree as ET

import papers

# Elements whose content is dropped entirely.
DROP = {"accessType", "graphic", "inline-graphic", "alternatives", "label", "title", "caption"}
# Inline elements rendered as their text.
# Block elements that the XML often nests inside <p>. They are left out of the
# paragraph's text and emitted as their own blocks right after it.
NESTED_BLOCKS = {"fig", "table-wrap", "list", "fn", "disp-quote", "algorithm",
                 "def-list", "boxed-text", "statement"}

TEX_MACROS = {
    r"\pm": "±", r"\times": "×", r"\leq": "≤", r"\le": "≤", r"\geq": "≥", r"\ge": "≥",
    r"\approx": "≈", r"\sim": "~", r"\neq": "≠", r"\cdot": "·", r"\%": "%",
    r"\alpha": "α", r"\beta": "β", r"\chi": "χ", r"\eta": "η", r"\mu": "μ",
    r"\sigma": "σ", r"\rho": "ρ", r"\tau": "τ", r"\kappa": "κ", r"\omega": "ω",
    r"\lt": "<", r"\gt": ">", r"\ast": "*", r"\prime": "′", r"\vert": "|",
    r"\Vert": "‖", r"\in": "∈", r"\rightarrow": "→", r"\Delta": "Δ", r"\delta": "δ",
    r"\theta": "θ", r"\lambda": "λ", r"\pi": "π", r"\phi": "φ", r"\gamma": "γ",
    r"\varepsilon": "ε", r"\epsilon": "ε",
    r"\circ": "°", r"\degree": "°", r"\ldots": "...", r"\dots": "...",
}
TEX_WRAPPERS = re.compile(
    r"\\(?:mathrm|text|textit|textbf|textrm|mathit|mathbf|mathsf|mathbb|mathcal|mathscr|operatorname|emph|mbox|boldsymbol|bm)\s*\{([^{}]*)\}")
TEX_SPACING = re.compile(r"\\[,;:! ]|~|\\quad|\\qquad")
TEX_SIZING = re.compile(r"\\(?:left|right|big|Big|bigg|Bigg)(?![a-zA-Z])")


def clean_tex(tex):
    """Make LaTeX math readable as plain text, keeping its content."""
    s = tex.strip()
    if s.startswith("$$") and s.endswith("$$"):
        s = s[2:-2]
    elif s.startswith("$") and s.endswith("$"):
        s = s[1:-1]
    elif s.startswith(r"\[") and s.endswith(r"\]"):
        s = s[2:-2]
    s = re.sub(r"\\(?:begin|end)\{[a-z*]+\}", " ", s)
    s = re.sub(r"\\tag\{([^{}]*)\}", r" (\1)", s)
    s = re.sub(r"\\bf(?![a-zA-Z])", "", s)
    for _ in range(3):  # nested wrappers, e.g. \mathrm{\textit{M}}
        s = TEX_WRAPPERS.sub(r"\1", s)
    s = TEX_SPACING.sub(" ", s)
    s = TEX_SIZING.sub("", s)
    for macro in sorted(TEX_MACROS, key=len, reverse=True):
        s = re.sub(re.escape(macro) + r"(?![a-zA-Z])", TEX_MACROS[macro], s)
    s = re.sub(r"\^\{([^{}]*)\}", r"^\1", s)
    s = re.sub(r"_\{([^{}]*)\}", r"_\1", s)
    s = s.replace("{", "").replace("}", "")
    return re.sub(r"\s+", " ", s).strip()


def squash(s):
    return re.sub(r"\s+", " ", s).strip()


def inline(el):
    """Text of an element and everything inside it, as one line."""
    parts = [el.text or ""]
    for child in el:
        tag = child.tag
        if tag == "inline-formula" or tag == "disp-formula":
            tex = child.find("tex-math")
            parts.append(" " + clean_tex(tex.text or "") + " " if tex is not None else "")
        elif tag == "tex-math":
            parts.append(clean_tex(child.text or ""))
        elif tag in DROP or tag in NESTED_BLOCKS:
            pass  # nested blocks are emitted after the paragraph by Writer.block()
        elif tag == "break":
            parts.append(" ")
        else:
            parts.append(inline(child))
        parts.append(child.tail or "")
    return squash("".join(parts))


def heading_text(el):
    label = el.find("label")
    title = el.find("title")
    bits = [inline(x) for x in (label, title) if x is not None]
    return " ".join(b for b in bits if b)


def label_text(el, default):
    """A figure/table label without its trailing punctuation ("Fig. 3." -> "Fig. 3")."""
    lab = el.find("label")
    text = inline(lab).rstrip(" .:") if lab is not None else ""
    return text or default


def caption_text(el):
    cap = el.find("caption")
    if cap is None:
        return ""
    return " ".join(t for t in (inline(c) for c in cap) if t) or inline(cap)


class Writer:
    def __init__(self):
        self.lines = []
        self.counts = {"sections": 0, "tables": 0, "figures": 0, "appendix": 0}

    def para(self, text):
        if text:
            self.lines.append(text)
            self.lines.append("")

    def block(self, el, depth):
        tag = el.tag
        if tag in ("sec", "app", "ack"):
            head = heading_text(el)
            if tag == "ack" and not head:
                head = "Acknowledgments"
            if tag == "app":
                self.counts["appendix"] += 1
                head = head if head.lower().startswith("appendix") else f"Appendix {head}".strip()
            self.counts["sections"] += 1
            self.para("#" * min(depth + 1, 6) + " " + head if head else "")
            for child in el:
                self.block(child, depth + 1)
        elif tag == "p":
            self.para(inline(el))
            for child in el:
                if child.tag in NESTED_BLOCKS:
                    self.block(child, depth)
        elif tag == "fn":
            self.para("[Footnote: " + inline_children(el) + "]")
        elif tag == "disp-formula":
            tex = el.find("tex-math")
            self.para(clean_tex(tex.text or "") if tex is not None else "")
        elif tag == "list":
            for item in el.findall("list-item"):
                self.lines.append("- " + inline_children(item))
            self.lines.append("")
        elif tag == "fig":
            self.counts["figures"] += 1
            label = label_text(el, "Figure")
            self.para(f"{label}: {caption_text(el)}".strip())
        elif tag == "table-wrap":
            self.counts["tables"] += 1
            label = label_text(el, "Table")
            self.lines.append(f"{label}: {caption_text(el)}".strip())
            for tr in el.iter("tr"):
                cells = [inline_children(c) for c in tr if c.tag in ("td", "th")]
                self.lines.append("| " + " | ".join(cells) + " |")
            for foot in el.findall("table-wrap-foot"):
                self.lines.append(inline_children(foot))
            self.lines.append("")
        elif tag in ("algorithm",):
            label = label_text(el, "Algorithm")
            self.lines.append(f"{label}: {caption_text(el)}".strip())
            for item in el.iter("alg-item"):
                self.lines.append(inline_children(item))
            self.lines.append("")
        elif tag == "def-list":
            for item in el.findall("def-item"):
                term = item.find("term")
                d = item.find("def")
                self.lines.append(f"{inline(term) if term is not None else ''}: "
                                  f"{inline_children(d) if d is not None else ''}")
            self.lines.append("")
        elif tag in DROP:
            pass
        elif tag in ("disp-quote", "boxed-text", "statement", "notes", "body", "table-wrap-foot"):
            for child in el:
                self.block(child, depth)
        else:
            # Anything unexpected at block level: keep its text rather than lose it.
            self.para(inline(el))


def inline_children(el):
    """Inline text of an element whose children may be paragraphs."""
    if el is None:
        return ""
    kids = [c for c in el if c.tag == "p"]
    if not kids:
        return inline(el)
    return " ".join(t for t in (inline(c) for c in kids) if t)


def convert(xml_path, title, abstract):
    root = ET.parse(xml_path).getroot()
    body = root.find("body")
    if body is None:
        raise ValueError("no <body>")
    w = Writer()
    w.para("# " + squash(title))
    w.para("## Abstract")
    w.para(squash(abstract))
    for child in body:
        w.block(child, 1)
    text = "\n".join(w.lines).rstrip() + "\n"
    return re.sub(r"\n{3,}", "\n\n", text), w.counts


def main():
    paper_list = papers.load_papers()
    meta = papers.load_metadata()
    papers.TEXT.mkdir(parents=True, exist_ok=True)
    manifest, failures = [], []
    for p in paper_list:
        an = p["article_number"]
        xml_path = papers.FULLTEXT / f"{an}.xml"
        record = meta.get(an, {})
        try:
            text, counts = convert(xml_path, record.get("title") or p["title"],
                                   record.get("abstract", ""))
        except (OSError, ET.ParseError, ValueError) as e:
            failures.append((an, str(e)))
            continue
        (papers.TEXT / f"{an}.txt").write_text(text, encoding="utf-8")
        manifest.append({"article_number": an, "period": p["period"], "chars": len(text),
                         "has_abstract": bool(record.get("abstract")), **counts})

    with open(papers.TEXT / "manifest.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(manifest[0]))
        w.writeheader()
        w.writerows(manifest)

    sizes = sorted(m["chars"] for m in manifest)
    print(f"{len(manifest)} of {len(paper_list)} papers converted -> data/text/")
    print(f"chars: median {sizes[len(sizes) // 2]}, max {sizes[-1]}, total {sum(sizes)}")
    print(f"missing abstract: {sum(not m['has_abstract'] for m in manifest)}")
    for an, err in failures:
        print(f"FAILED {an}: {err}")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
