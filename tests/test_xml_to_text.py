"""Tests for scripts/xml_to_text.py: LaTeX cleanup and conversion of a
synthetic full-text XML covering the block types the IEEE XML uses."""

import pytest

import xml_to_text as xt


@pytest.mark.parametrize("tex, expected", [
    ("$(N=21)$", "(N=21)"),
    (r"$M = 24.3 \pm 3.1$", "M = 24.3 ± 3.1"),
    (r"$\mathrm{SD}=2.5$", "SD=2.5"),
    (r"$\mathrm{\textit{M}}=5$", "M=5"),                  # nested wrappers
    (r"$p \lt 0.05$", "p < 0.05"),
    (r"$\chi^{2}(1)=4.2$", "χ^2(1)=4.2"),
    (r"$x_{i}$", "x_i"),
    (r"$$a \leq b$$", "a ≤ b"),
    (r"\[ \left( a \right) \]", "( a )"),
    (r"$50\%$", "50%"),
    (r"$x \in S \int$", r"x ∈ S \int"),                   # \in replaced, \int left alone
    (r"\begin{equation} y = 2 \tag{3} \end{equation}", "y = 2 (3)"),
])
def test_clean_tex(tex, expected):
    assert xt.clean_tex(tex) == expected


XML = """<?xml version="1.0" encoding="UTF-8"?>
<article><accessType>LOCKED</accessType><body>
<sec><label>1</label><title>Introduction</title>
  <p>We ran a study <xref>[11]</xref> with <inline-formula><tex-math>$N=24$</tex-math></inline-formula>
     participants.<fn><p>Footnote text.</p></fn></p>
  <sec><label>1.1</label><title>Scope</title><p>Nested section.</p></sec>
</sec>
<sec><label>2</label><title>Method</title>
  <p>See the table.
    <table-wrap><label>Table 1.</label><caption><p>Demographics</p></caption>
      <table><tr><th>Group</th><th>N</th></tr><tr><td>Female</td><td>10</td></tr></table>
      <table-wrap-foot><p>Ages in years.</p></table-wrap-foot>
    </table-wrap>
  </p>
  <fig><label>Fig. 3.</label><caption><p>The setup.</p></caption><graphic/></fig>
  <list><list-item><p>first</p></list-item><list-item><p>second</p></list-item></list>
  <disp-formula><tex-math>$$a=b$$</tex-math></disp-formula>
  <p>Line<break/>break.</p>
</sec>
<ack><p>Thanks.</p></ack>
<app><title>Questionnaire</title><p>Items.</p></app>
</body></article>
"""


@pytest.fixture
def converted(tmp_path):
    path = tmp_path / "1.xml"
    path.write_text(XML, encoding="utf-8")
    return xt.convert(path, "A  Title", "The\nabstract.")


def test_convert_text(converted):
    text, _ = converted
    lines = text.splitlines()
    assert lines[:5] == ["# A Title", "", "## Abstract", "", "The abstract."]
    for expected in [
        "## 1 Introduction",
        "We ran a study [11] with N=24 participants.",
        "[Footnote: Footnote text.]",
        "### 1.1 Scope",
        "## 2 Method",
        "See the table.",
        "Table 1: Demographics",
        "| Group | N |",
        "| Female | 10 |",
        "Ages in years.",
        "Fig. 3: The setup.",
        "- first",
        "- second",
        "a=b",
        "Line break.",
        "## Acknowledgments",
        "Thanks.",
        "## Appendix Questionnaire",
    ]:
        assert expected in lines, expected
    # The nested table comes right after its paragraph; the paragraph doesn't contain it.
    assert lines.index("Table 1: Demographics") == lines.index("See the table.") + 2
    assert "LOCKED" not in text
    assert "\n\n\n" not in text and text.endswith("\n") and not text.endswith("\n\n")


def test_convert_counts(converted):
    _, counts = converted
    assert counts == {"sections": 5, "tables": 1, "figures": 1, "appendix": 1}


def test_convert_is_deterministic(tmp_path):
    path = tmp_path / "1.xml"
    path.write_text(XML, encoding="utf-8")
    assert xt.convert(path, "T", "A") == xt.convert(path, "T", "A")


def test_convert_without_body_raises(tmp_path):
    path = tmp_path / "1.xml"
    path.write_text("<article><front/></article>", encoding="utf-8")
    with pytest.raises(ValueError):
        xt.convert(path, "T", "A")


def test_label_defaults(tmp_path):
    path = tmp_path / "1.xml"
    path.write_text("<article><body><fig><caption><p>No label.</p></caption></fig>"
                    "<table-wrap><table><tr><td>x</td></tr></table></table-wrap></body></article>")
    text, _ = xt.convert(path, "T", "")
    assert "Figure: No label." in text and "Table" in text and "| x |" in text
