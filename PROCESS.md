# Process: Extracting Participant-Demographics Data from IEEE VR & ISMAR Papers

## Goal

Build a structured dataset covering every paper published at/through **IEEE VR** (conference track + journal track) and **ISMAR** (conference track + journal track) **from 2020 onward**, plus IEEE VR 2015–2019 (the previous paper's period, re-extracted), extracting bibliographic info plus user-study participant demographics (counts, gender breakdown, age stats). The end goal is to analyze reporting practices and representation (e.g., gender balance, age range) in VR/AR human-subjects research over time.

## 1. Scope & Sources

**Time range: IEEE VR 2015–present; ISMAR 2020–present** *(decided 2026-10-15)*. The 2015–2019 rows cover IEEE VR only, the same papers as the previous paper's hand-coded dataset (326 papers; see "Previous dataset" in §2), re-extracted with the new pipeline. They also serve as the test set. ISMAR 2015–2019 is not included. ISMAR 2026 is added once its volumes appear on Xplore (see Q32). As of 2026-12-01, its journal-track papers are on Xplore as early access, and its conference proceedings aren't there yet.

| Venue | Conference track | Journal track |
|---|---|---|
| **IEEE VR** | IEEE Conference on Virtual Reality and 3D User Interfaces, proceedings papers | Papers accepted via the VR journal track, published in **IEEE TVCG** (Transactions on Visualization and Computer Graphics), presented at IEEE VR |
| **ISMAR** | ISMAR proceedings | Papers accepted via the ISMAR journal track, published in **IEEE TVCG**, presented at ISMAR |

Both venues route their "journal track" through TVCG, so `Type` can't be read from the outlet name alone. It is determined by the volume: each conference's journal-track papers are published together in a dedicated TVCG special issue (see §2, step 1), and regular TVCG issues are out of scope even when they contain VR/AR papers. Adjunct, workshop, poster and abstract volumes (ISMAR-Adjunct, IEEE VR Abstracts & Workshops) are also out of scope.

**Primary sources for retrieval:**
- [IEEE Xplore](https://ieeexplore.ieee.org/) — canonical source for conference proceedings and TVCG; has an API and per-issue/per-conference browse pages.
- [dblp](https://dblp.org/) — clean, structured bibliographic listings per venue/year (`dblp.org/db/conf/vr/`, `dblp.org/db/conf/ismar/`, `dblp.org/db/journals/tvcg/`). **As of 2026-09-24, all of dblp (HTML pages, XML exports and the search API) sits behind an automated bot challenge**, so it can't be scripted. It's still usable in a browser for manual spot-checks.
- Conference program PDFs / TOCs — needed to determine conference-vs-journal-track split for a given year, and to get final author order and presentation format.
- The IEEE Xplore Full-Text API: each paper's body as XML, the source for study details (participants, demographics). This replaced the original plan of downloading PDFs (see §2, step 3).

## 2. Retrieval Process

> **Note on IEEE Xplore access (confirmed):** the institution has approved IEEE Xplore API access for this project, with these terms:
> - **200 API calls per day, max 25 records per call** (~5,000 metadata records/day). The key itself reports limits of 210 calls/day and 10 calls/second; the scripts cap at 200 per rolling 24 hours to leave a margin.
> - The Metadata API returns **metadata only**. Full text comes from the separate Full-Text API (step 3), which needs its own access token but no subscribed network. The daily limit was later raised to 1,000 calls (the scripts stop at 990).
>
> The keys are stored in `.env` (`IEEE_XPLORE_API_KEY`, `IEEE_XPLORE_FT_ACCESS_TOKEN`), which is gitignored and must never be committed.

1. **Build the paper index per venue/year** using the IEEE Xplore Metadata API (`https://ieeexploreapi.ieee.org/api/v1/search/articles`). This happens in two parts.

   **1a. Identify the in-scope volumes** *(done 2026-09-24, 46 API calls; `scripts/discover_volumes.py`)*. Every in-scope volume has an Xplore ID that the API can filter on exactly:
   - *Conference track*: the main proceedings' `publication_number`. A plain `publication_title` search returns a mix of main, adjunct and workshop volumes, and the adjunct/workshop records often crowd the main proceedings out of the first page. A boolean query that excludes them finds the main volume reliably, e.g. `querytext=("Publication Title":"Mixed and Augmented Reality" NOT "Publication Title":Adjunct)` with `publication_year`.
   - *Journal track*: the TVCG special issue's `is_number` (issue ID). The API ignores an `issue` parameter, but `is_number` works as a filter. Special issues were found by searching TVCG (`publication_number=2945`) per year. Each ISMAR special issue was then confirmed by its guest-editor message ("Message from the ISMAR 20XX … Program Chairs and TVCG Guest Editors"). VR special issues were identified by issue 5 dominating VR-related results every year.

   The results are in `config/volumes.json`: 26 volumes, summarized below. ISMAR 2026 isn't included yet: rerun discovery once its volumes are on Xplore (as of 2026-12-01 only the journal track is, as early access).

   | Venue | Conference track | Journal track (TVCG) |
   |---|---|---|
   | IEEE VR 2020–2026 | Main proceedings, 7 volumes | Issue 5 each year (vol. 26–32) |
   | ISMAR 2020–2025 | Main proceedings, 6 volumes | Issue 12 in 2020 (vol. 26); issue 11 in 2021–2025 (vol. 27–31) |

   **1b. Fetch every paper in each volume** *(done 2026-09-24, 103 API calls; `scripts/fetch_metadata.py`)*. Each volume's filter is queried in pages of 25, sorted by article number so page boundaries stay stable across runs, and the unique record count is checked against the API's reported total. The 2,320 raw records are then classified by these rules, applied in order and each checked by hand against the records it catches:
   1. **No authors → excluded** (279): committee lists, sponsor pages, tables of contents, author indexes, award citations, keynote abstracts.
   2. **Roman-numeral page numbers → excluded** (49): IEEE paginates front matter this way, e.g. chairs' messages and awards that list their signers as authors.
   3. **Front-matter title pattern → excluded** (8), e.g. "Message from…", "Keynote Speaker…". If such a record is paper-length (4+ pages), it's flagged for review instead, so a real paper whose title happens to begin "Introducing…" or "Welcome…" isn't lost. Four such papers were caught this way in an earlier version of the rule.
   4. **1–2 pages → excluded** (4): award citations and a short invited piece. The shortest real paper is 5 pages.

   **Result: 1,980 papers** in `data/index.csv` (all 2,320 records with status and reason are in `data/index_all.csv`). No papers are left for review; none is missing page numbers, authors or a `pdf_url`; there are no duplicate article numbers or DOIs; paper lengths run 5–14 pages. 109 papers are open access (CC BY or `OPEN_ACCESS`), and the other 1,871 are `LOCKED`, i.e. subscription access is needed for the PDF.

   | Papers | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
   |---|---|---|---|---|---|---|---|
   | IEEE VR conference | 104 | 92 | 90 | 69 | 101 | 75 | 68 |
   | IEEE VR journal | 29 | 25 | 29 | 61 | 79 | 136 | 160 |
   | ISMAR conference | 69 | 56 | 93 | 128 | 133 | 157 | — |
   | ISMAR journal | 18 | 24 | 35 | 45 | 44 | 60 | — |

   **Completeness check:** since dblp can't be scripted (§1), compare each volume's paper count against its Xplore table-of-contents page or the conference program.

   *Fallback (manual)*: run a scoped search on IEEE Xplore per venue/year and use "Export Results" (CSV/BibTeX/RIS, up to 2000 records per export); share the export file for processing.
2. **Classify Type (conference/journal)** from the volume each paper came from (conference proceedings → `Conference`; TVCG special issue → `Journal`). No per-paper disambiguation is needed.
3. **Retrieve full text** *(done 2026-10-09)* with `scripts/fetch_fulltext.py`: each paper's body as XML from the IEEE Full-Text API, saved to `data/fulltext/<article_number>.xml` (2,306 papers, including VR 2015–2019). The XML holds the article body (sections, tables, captions, footnotes, appendices) but no abstract, author block or reference list, so the abstract comes from the cached metadata. `scripts/xml_to_text.py` then turns each XML into `data/text/<article_number>.txt`, the text the model reads and that quotes are checked against (§4).

   *History:* the original plan was to download PDFs (`scripts/download_pdfs.py`). PDF access is IP-based, and no network we tried (home connection with UNC VPN, the UNC Full-Tunnel and Library VPN groups, a RENCI server) was recognized as part of UNC's subscription, so only the 109 open-access PDFs were downloaded (`data/pdfs/`). They're kept for the author checks (Q39). The Full-Text API, found on 2026-10-02, needs no subscribed network.
4. **Screen for a user study** and 5. **extract demographics**: one model call per paper on the whole text (implementation below).
6. **Validate**: see "Validation design" (adopted 2026-11-22) below.

### Implementation of steps 4–6 *(planned 2026-09-24 for PDFs; rewritten 2026-12-01 for the pipeline as built)*

Every step is a script; the only manual work is the review described under "Validation design". Each script is described in §4.

1. **Text**: `xml_to_text.py` converts each paper's XML into plain text (title, abstract, numbered section headings, tables one row per line, figure captions, footnotes, appendices).
2. **Extraction**: `extract.py` sends each paper's whole text to a model on Azure with the versioned instructions in `prompts/` (decided 2026-11-22: Azure, whole paper, no keyword pre-filtering). The answer must match a JSON schema: whether the paper has a user study, then one entry per study with every §3 field as a value plus the **exact quotes** it came from, and a paper-level total. Every response is saved with its token usage, so a run can be audited and reassembled without new calls.
3. **Assembly**: `assemble.py` builds `dataset.csv` (one row per study plus Study 0, §3) and `dataset_quotes.csv`, adds the paper-level fields from the metadata, and applies `config/corrections.csv`.
4. **Automatic checks on every row**: `check_quotes.py` checks each quote really is in the paper and contains the value it supports. `check_consistency.py` checks the values against each other: gender counts against the total, recruited ≥ analyzed, min ≤ mean/median ≤ max, plausible ages, Study 0 against the study rows. Author checks (Q39) are still to be built.
5. **Retry**: rows that fail get one automatic retry with a stronger model *(still to be built)*.
6. **Review and corrections**: `review.py queue` lists what still fails, plus rows the model flagged. A person decides each one and records fixes in `config/corrections.csv`, which the next assembly applies.

Still open: the model choice (Q21), waiting on the Azure endpoint.

**Counting rules** *(decided 2026-10-13 and 2026-10-15; details in §3)*. These change the numbers, so they belong in the methods:
1. **Multiple studies in one paper**: one row per study, with a Study number column. A separate study means **new participants**; one group doing "two experiments" is one study with two blocks. Each paper with a user study also gets a **Study 0** row: the paper-level total of unique participants it reports, with combined demographics (a copy of Study 1 for single-study papers).
2. **Recruited vs. analyzed participants**: record the analyzed count where possible, with exclusions in the notes, and a Count basis column (recruited / analyzed / unknown) saying which one the row holds. When the paper states both, the recruited count also goes in Recruited participants *(2026-11-22)*.
3. **Pilot, expert-only and crowdsourced studies**: recorded, with a Study type column so they can be filtered. Pilots are not counted as studies in the analysis (the old coding didn't count them).
4. **Gender vs. sex wording**: record the paper's own term (gender / sex / unclear) in a column, per the terminology rule below.
5. **Reused studies** *(decided 2026-10-15; refined 2026-11-23)*: a study the paper reuses from earlier work is recorded as a study row with the Reused from column set, so reuse can be filtered and counted. A paper whose only data is reused still has `Has user study: Yes`. Participants already counted in another paper in the dataset are not counted again; whether the source is in the dataset is checked by hand (see §3 rules).
6. **Informal feedback** *(decided 2026-10-15)* counts as a user study, Study type `Informal`.

### Proposed validation design *(proposed 2026-10-12; superseded 2026-11-22 by the validation design below, kept for the record)*

A cheaper alternative to the 10% second-reader check in item 5 above. A 10% check means hand-coding ~200 papers. The design below should take the equivalent of ~50–80 papers' worth of effort and give a finer-grained result: accuracy per field, separate precision and recall, and a measured error rate among values the models agreed on.

Since all 1,980 papers now have full-text XML, the ~20 tuning papers no longer need to be open-access. A sample stratified by venue and year represents the whole set better. Test samples are drawn so they don't include any tuning papers.

**Option A: agreement across different LLMs.** Run the extraction twice, either with models from different families (e.g., Claude plus GPT or Gemini) or with one model and two differently worded prompts. Each field then sorts into one of two groups:
- *Agree*: probably right, but not certainly. Models make correlated mistakes, such as misreading the same ambiguous sentence or missing the same second study.
- *Disagree*: all go to human review. This is error **correction**, not error **measurement**.

To turn this into an accuracy figure, review every disagreement plus a small random sample of agreements:
overall error = P(agree) × error rate among agreements + P(disagree) × error rate among disagreements.
The agreement sample is what keeps the estimate honest. Inter-model agreement (kappa) is also worth reporting in its own right. The costs are a second extraction run and reviewing the disagreements; that queue's size is unknown until the pilot runs.

**Option B: sample fields, not papers.** Because every extracted value comes with its exact quote, checking a single field is quick: read the quote and confirm the value. That takes ~20–30 seconds, versus several minutes to code a whole paper, so (paper, field) pairs can be sampled across many papers. The catch is that quote checks catch **wrong values** but not **missed values**. Examples are a second study that was never extracted, or an "other/non-binary" count reported as absent. Measuring misses means reading the paper's participant section. So the check splits in two:
- *Precision* (is each extracted value correct?): many cheap, quote-based checks.
- *Recall* (did it miss anything?): fewer, but each reads the full participant passage.

`Has user study = No` needs its own small sample, because a wrongly screened-out paper has no quotes to check.

**Option C: stop early as accuracy converges.** Annotate in random order and track each field's accuracy with a confidence interval. Stop once the interval is narrow enough. Reference points:
- *0 errors in n checks*: the 95% upper bound on the error rate is ~3/n (the "rule of three"). 60 clean checks put error at ≤5%, and 100 put it at ≤3%.
- *~97% accuracy*: ±5 points needs ~45 checks, and ±3 points needs ~125.

So if extraction turns out accurate, a field can stop at 40–60 checks. The stopping rule must be written down before starting, e.g., "minimum 30, stop when the 95% Wilson half-width ≤ 5 points, maximum 100." Deciding when to stop by watching the results as they come in biases the estimate.

**Other options.**
- *Oversample the hard cases with weights.* Errors will cluster in multi-study papers, recruited-vs-analyzed mismatches and unusual gender wording. Oversampling those strata and reweighting gives the population estimate while finding more errors per hour of review.
- *Blind vs. assisted review.* Reviewing with the LLM's answer visible is faster but anchors the reviewer toward agreeing. The ~20 blind tuning papers partly cover this. A further ~10–15 blind papers in the test set would show whether assisted review inflates agreement.
- *A second human on a small subset.* If reviewers ask about human–human reliability, ~20 papers coded by a colleague gives a kappa to compare against.

**Recommended combined design.**
1. *Tuning*: ~20 papers, hand-coded blind, as in item 5 above.
2. *Full run with two model families*, plus the automatic checks in item 4. A human reviews the disagreements and check failures. This fixes errors but isn't counted toward accuracy.
3. *Accuracy audit*, with the stopping rule written down beforehand:
   - field-level quote checks on a random sample, stratified by agree/disagree, with the stopping rule above (expect ~40–80 checks per key field)
   - ~30 papers read in full for recall
   - ~30 "No user study" papers skimmed
4. *Report* human–LLM accuracy with confidence intervals for each field, inter-model kappa, and the agree/disagree breakdown.

**To decide:** whether to adopt this in place of the 10% second-reader check; which second model family (or second prompt) to use; the stopping rule's thresholds; and which fields count as "key" for the per-field audit.

### Validation design *(adopted 2026-11-22; replaces the 2026-10-12 design)*

Goal: as little manual review as possible, with the old hand-coded data carrying most of the argument. The claim to support is "the pipeline reproduces careful human coding", shown on the 2015–2019 papers, plus a small check that it holds for 2020+ papers and the new fields.

**What changes from the 2026-10-12 design.**
- *The old coding replaces the second model.* Agreement between the pipeline and an independent human coding is stronger evidence than agreement between two models, which make correlated mistakes. So there is no second extraction run over all 2,306 papers, and no disagreement queue from it.
- *No new blind hand-coding for tuning.* Tuning uses old-data papers, compared against the old coding.
- *No second human coder.* The old coding is the independent human reference.
- *Fixed, small audit sizes* instead of per-field stopping rules.

**1. Tuning (old data).** ~40 of the 326 VR 2015–2019 papers, stratified by year and type, oversampling multi-study and no-study papers. Run the pipeline, compare with the old coding, read the disagreements, adjust the prompt, repeat. Then **freeze** the prompt, model and comparison rules, and write them down before step 2. A handful of 2020+ papers are also looked at while tuning, for the new fields only; they are not used in any reported figure.

**2. Main test (old data, mostly automatic).** Run the frozen pipeline on the remaining ~286 papers (~320 study rows, ~2,000 field comparisons). A script compares it with the old coding using the column mapping below and reports, with no manual work:
- *Has user study*: agreement, kappa, and how many papers each side calls no-study.
- *Number of studies per paper*: exact agreement. Papers whose study counts differ are reported separately and their study rows not compared field by field.
- *Per field* (Total, Female, Male, Min/Max/Mean age, Age SD, First author, Total authors): exact agreement, counting NA-vs-NA as agreement and NA-vs-value as disagreement. Comparison rules are fixed in advance, e.g. numbers compared after normalising formatting (24.30 = 24.3), surnames after removing accents.

Then the one manual step on old data: **adjudicate the disagreements**. Each one is shown with the old value, the new value and the pipeline's quote, and gets one of: pipeline right, old coding right, rule difference (e.g., recruited vs. analyzed), or ambiguous paper. At ~30–60 seconds each, 100–200 disagreements is 1–3 hours. Two ways to cut this further:
- *Automatic rule-difference sorting* (decided 2026-11-22). The extraction also records the recruited count when a paper gives one (Recruited participants, §3), so any disagreement where the old value equals the recruited count is sorted as "rule difference" by code, without review. Same for gender counts derived from percentages (rounding).
- *Cap with a random sample.* If there are more than ~150 disagreements, adjudicate a random 100 and extrapolate, with a confidence interval.

Reported: raw agreement with the old coding (no manual input), and adjudicated accuracy (pipeline right ÷ comparisons, rule differences excluded or reported separately). A by-product is an error rate for the old coding, which the follow-up paper can mention.

Agreements are taken as correct without review: a human coder and the model independently arriving at the same value is unlikely to be a shared error. *Decided 2026-11-22:* spot-check 30 random agreements to back this up (~15 minutes).

**3. 2020+ audit (manual, small).** What the old data can't show: the new fields, and whether accuracy holds on newer papers and on ISMAR.
- ~40 papers from 2020+, stratified by venue and year, including ~10 the pipeline marks as no-study. For each, read the participant section next to the pipeline's output (quotes visible) and mark each field right or wrong, and note anything missed (a study, a gender category). ~3–5 minutes each, so ~2–3 hours.
- *Every row with a non-binary, prefer-not-to-say, not-reported or other gender count* (quote check only, ~20 seconds each). These are rare and central to the representation analysis, so checking all of them is cheap and removes doubt. If there are more than ~100, check a random 100.
- Fields checked here only: Study type, Count basis, Gender term, Gender reported as, Age reported as, Median age, the extra gender columns, Study 0 totals, Reused from. With 40 papers the result is reported as accuracy with a confidence interval (e.g., 0 errors in 40 → error rate under ~7.5%); the paper says these fields are validated on a smaller sample.

**4. Automatic checks on everything** (all 2,306 papers): quote present in the paper, gender counts sum to the total, min ≤ mean ≤ max, Study 0 consistent with the study rows, author checks (Q39). Failures first get **one automatic retry with a stronger model**; only rows that still fail, plus rows the model itself flags, go to the review file for a person to fix through the corrections file. This is error correction, not validation; its size is unknown until the pilot. The report gives the share of values with a verified quote and the number of corrections made.

**Effort estimate.** Old-data adjudication 1–3 h; 2020+ audit 2–3 h; rare-gender check under 1 h; optional agreement spot-check 15 min. Total ~4–7 hours, plus the review queue from step 4. The 2026-10-12 design was ~50–80 papers' worth of review plus a disagreement queue across all papers.

**Methods-section wording, roughly:** "We validated the pipeline against the hand-coded data from [previous paper] (IEEE VR 2015–2019, N = 286 held-out papers): agreement on user-study presence was X% (κ = Y), and per-field agreement ranged from A% to B%. Of the disagreements, C% were errors in the earlier coding, D% differences in counting rules and E% pipeline errors. Fields not in the earlier coding, and papers from 2020 onward, were checked by hand on a stratified sample of 40 papers (accuracy F–G%)."

**Decisions needed.**
1. ~~Adopt this in place of the 2026-10-12 design (Q25)?~~ *Adopted 2026-11-22.* This also answers Q26 (no second model), Q27 (fixed sample sizes instead of a stopping rule), Q29 (no blind review) and Q30 (no second human coder).
2. ~~Tuning/test split: ~40 / ~286 (Q8)?~~ *Yes (2026-11-22).*
3. ~~Record the recruited count as well as the analyzed count?~~ *Yes (2026-11-22): Recruited participants column added to §3.*
4. ~~2020+ audit size: ~40 papers (Q31)?~~ *Yes (2026-11-22).*
5. ~~Do the optional 30-agreement spot-check?~~ *Yes (2026-11-22).*
6. Key fields (Q28): every old-data field is compared automatically, so "key" only matters for the 2020+ audit, which checks all fields anyway.

### Previous dataset as a test set *(proposed 2026-10-13; adopted, see Q3 and the validation design)*

*Decided 2026-10-15: the re-extracted 2015–2019 data is part of the dataset, not only a test set (Q3).*

`data/IEEEVR2015-2019.xlsx` holds the hand-coded data from the previous paper, which this one follows up. It covers IEEE VR only, 2015–2019: 356 papers in 471 rows, already one row per study with a study number. 70 papers have no user study, and 80 have more than one study (53 with 2, 19 with 3, 8 with 4). By type there are 267 conference, 108 TVCG and 31 "invited" papers (TVCG regular-issue papers presented at VR). *Decided 2026-10-13: the invited papers are dropped*, matching the 2020+ scope, which leaves 325 papers (the per-type study counts above still include them).

The proposal is to fetch these papers' full text, run the new pipeline on them, and compare the output with the old coding. That replaces most of the hand-coding in the validation design above. About 300 papers would be held out for testing, which also measures missed studies (the multi-study papers), the user-study screen (the no-study papers) and missed values.

Caveats:
- **The old labels aren't ground truth.** Disagreements are settled by hand, and some will turn out to be errors in the old coding. Results are reported as agreement with adjudication; as a side benefit, this measures the old dataset's error rate.
- **The counting rules have to match** the old conventions, or the comparison mostly turns up rule differences. Known old conventions (user, 2026-10-13): counts are unknown but probably recruited; a separate study meant new participants; pilots weren't counted; `males`/`females` covered binary categories only, and the only other category in the whole dataset was non-binary. The new Count basis column will show how often recruited and analyzed differ.
- **Study rows have to line up.** Old rows have only a study number. A different number of rows for a paper flags a disagreement about how the paper divides into studies.
- **Older papers may report differently,** and the old data has no columns for gender categories beyond male and female (non-binary was the only other category the old papers reported). A small audit on 2020+ data is still needed, aimed mostly at the new gender columns.
- **Tuning and test papers must stay separate.** Split by paper, stratified by year, type and single vs. multi-study.

Data notes:
- Missing values use three codes, `-`, `?` and `NA`, which all mean NA. Papers with no study have total participants `0`, which is also read as NA. The new extraction uses only `NA`.
- 6 rows have males + females ≠ total. Left for the comparison to sort out.
- A few papers mix the human-subjects flag across their rows (found 2026-11-22): 7064856 has study 1 flagged no-study and study 2 flagged as a study with 1 participant; 8797876 has two studies (6 and 19 participants, both numbered 1) plus a stray no-study row; 7223330 and 8797983 have two no-study rows each. The split counts only rows flagged as studies; the comparison script will treat these the same way and list them for adjudication.
- Titles have been altered (underscores for commas, doubled or missing spaces, dropped punctuation), so matching them to Xplore needs fuzzy matching.

Schema mapping (old column → new column; agreed 2026-10-15). The comparison script uses this table.

| Old column | New column | Notes |
|---|---|---|
| `year` | Year | |
| `type` | Type | `conference` → Conference, `tvcg` → Journal; `invited` rows dropped |
| `author` | First author | Old holds the surname only; compare surnames |
| `title` | Title | Old titles are altered; compare fuzzily, as in `match_previous.py` |
| `author.male` + `author.female` | Total authors | The sum is the author count. Author gender itself is dropped |
| `human.subjects.study` | Has user study | `1` → Yes, `0` → No |
| `study.number` | Study number | Old numbering starts at 1 with no Study 0, and no-study papers have `1` (two have `2`). Compare against new rows 1, 2, … only |
| `total.participants` | Total participants | Old `0` on no-study papers = NA. Old counts are probably recruited: where they differ from Total participants but equal Recruited participants, the comparison sorts it as a rule difference |
| `females` | Female participants | |
| `males` | Male participants | |
| (none) | Non-binary participants | The old data has one non-binary participant in the whole dataset and no column for it. With so few, the gender comparison uses female and male only |
| `age.min`, `age.max` | Min age, Max age | |
| `age.avg` | Mean age | |
| `age.SD` | Age SD | |
| `first.author.gender`, `session`, `category` | (dropped) | Keywords replace session and category (decided 2026-10-13), and are collected for the 2015–2019 papers too |

New-schema fields with no old counterpart (can't be compared): Last author, DOI, keywords, Prefer not to say, Gender not reported, Other gender, Other descriptors, Median age, Age reported as, Gender reported as, Study 0 rows, Study label, Study type, Reused from, Count basis, Gender term.

Fetching cost:
- **Metadata:** ~40–50 API calls to discover and list the VR 2015–2019 volumes (5 conference proceedings, 5 TVCG issues).
- **Full text:** ~325 calls, within one day's cap (invited papers dropped, so no title searches needed).

### Open questions *(compiled 2026-10-13; answers from the user 2026-10-13 and 2026-10-15 in italics)*

**A. Previous dataset (2015–2019)**
1. What does each missing-value code mean: `-`, `?` and `NA`? *All mean NA. The new extraction uses only NA.*
2. Should the 31 "invited" papers be kept or dropped? The 2020+ scope excludes this kind of paper. *Dropped.*
3. Should the re-extracted 2015–2019 data become part of the follow-up's dataset, or only serve as a test set? *Include it (2026-10-15). Goal and §1 updated: the 2015–2019 rows cover IEEE VR only.*
4. What conventions did the old coding use? *Answered:*
   - recruited or analyzed counts: *unknown, but probably recruited. Analyzed is preferred; the new extraction adds a Count basis column (recruited / analyzed / unknown).*
   - what counted as a separate study: *new participants.*
   - whether pilot studies were counted: *no.*
   - whether `males`/`females` covered only binary categories: *yes. The only other category reported in the whole dataset was non-binary.*
   - why papers with no study have total `0`: *treat it as NA.*
5. Should the 6 rows where males + females ≠ total be investigated now, or left for the comparison to sort out? *Left for the comparison.*
6. Was the old dataset complete for VR 2015–2019? This can be checked against Xplore's paper counts (2017 conference, with 23 papers, looks low). *To check. This happens naturally when the VR 2015–2019 metadata is fetched.* Checked 2026-10-13 against `data/index_2015-2019.csv` (fetched with `config/volumes_2015-2019.json`): all 325 old non-invited papers were found on Xplore. Journal counts match exactly every year. The conference volumes hold more because they include short papers (2015) and workshop papers (2019, pages ~1400+), which the old coding left out. That's consistent with a full-papers-only scope, not missing data. Six conference papers weren't in the old data; a collaborator checked them on 2026-10-13. Only one was a real omission: 2019 article 8798247, "Immersive Spatial Audio Reproduction…", which is **added** (326 papers). The three 2015 papers (7223465–7223467) are workshop papers, and the two 2018 ones (8446227, 8446583) are 2-page posters with bad page data on Xplore. All five stay out. Two 2019 records added to the volume later (9044162, 9044164) are probably workshop papers. One more 2018 record passes the automatic filters: 8446264, "The 2018 VGTC Virtual Reality Career Award" (front matter; Xplore `access_type` EPHEMERA, but it has an author and a normal page range). It also stays out. So `index_2015-2019.csv` (404 records) is only an intermediate step, and `index_2015-2019_test.csv` (326) is the 2015–2019 paper list. 8798247 has no old coding to compare against. It has no formal study, only "verbal feedback on four test scenes from two experienced and two untrained subjects", which raises the edge case below.
7. Should the old `category` field (14 topics) be kept for comparing topics across the two periods, and the 2020+ papers mapped onto it? Or drop topics and use keywords only? *Keywords only, collected for the new analysis.*
8. How many papers for tuning and how many held out for testing? Suggested: ~30–40 tuning papers (oversampling multi-study ones) and ~300 held out. *To discuss further.* Revisit later (2026-11-22). *Decided 2026-11-22: ~40 tuning / ~286 test, as in the validation design.*

**B. Counting rules** (these change the numbers)

9. Recruited or analyzed participants? *Analyzed, with exclusions in notes, plus the Count basis column.*
10. How should pilot, expert-only and crowdsourced studies be handled? *Add a Study type column.* (Pilots are recorded but, as in the old coding, not counted as studies in the analysis.)
11. Gender vs. sex wording? *A column recording the paper's own term (gender / sex / unclear).*
12. Should there be a paper-level participant total, and if so, how are studies with overlapping participants handled? *Yes: a Study 0 row holding the total number of unique participants the paper reports.*
13. When demographics are reported only for all studies combined, should they be copied onto each study's row (the current draft rule), or left as **NA** with a flag? *NA with a flag.*
14. What counts as a separate study? For example, one participant group doing two experiments, or a study a paper reuses from earlier work. *A separate study has new participants. One group doing "two experiments" is one experiment with two blocks.*
    - *Reused studies (2026-10-15): participants already counted in this dataset must not be counted twice; participants not counted before are included.* Rule added to §3 (Reused from column). Finding the source paper: the full-text XML has in-text citation numbers (`<xref ref-type="bibr" rid="ref11">`) but **no reference list**, so a citation can't be resolved to a paper from the XML alone. Proposed: (1) extraction marks any study the paper says it reuses, with the quote; (2) a script lists candidate source papers in the index, i.e. earlier papers sharing an author, with title similarity; (3) a person confirms the source from the paper's reference list on Xplore. Reuse should be rare, so step 3 is a small manual job. A further automatic check catches unflagged reuse: two papers in the index that share an author and report identical N and demographics are flagged for review.
    - *Prompt review (2026-11-23): a paper whose only data is a reused study has `Has user study: Yes`, with Reused from set. Every reused study is kept and flagged, left out of Study 0 at assembly, and checked by hand; reuse is counted and reported.*
    - *Informal feedback counts as a user study, Study type `Informal` (2026-10-15).* So 8798247 is `Has user study: Yes`, Study type `Informal`, N = 4.

**Follow-ups raised by these answers** *(all confirmed 2026-10-15)*:
- **Combined demographics go on Study 0.** When a paper reports demographics only for all studies combined, they go on the Study 0 row, and the per-study rows get NA with a flag. This follows from 12 and 13.
- **Pilots and Study 0.** Study 0 excludes pilot participants, to match the old coding. Otherwise a paper's total would mix counted and uncounted studies.
- **Single-study papers get a Study 0 row too**, duplicating Study 1, so every paper with a study has a total on the same row number.
- **When Count basis is "unknown".** Many papers give one N and never mention exclusions. Proposed: record that as unknown rather than assuming analyzed, so the column measures how often papers make this clear.

**C. Schema**

15. The rules above imply columns the schema doesn't have yet: study kind, gender/sex term, notes and a review flag. Should they be added? *Yes, as needed; added to §3 below, along with Count basis.*
16. Keywords: author terms, IEEE terms, or both? Both are already in the cached metadata (`author_terms`, `ieee_terms`). *Both, as two columns.*
17. Should Article number stay as the paper identifier? DOI is the alternative. *Both, as two columns.*
18. How should Other participants be split? It currently adds non-binary, undisclosed and prefer-not-to-say together. Should those be counted separately? *A separate column for each, plus a catch-all for anything that doesn't match.* Added to §3 as Non-binary, Prefer not to say, Gender not reported and Other gender, with Other descriptors keeping the catch-all's labels verbatim. The old dataset has only non-binary, so only that column can be compared.
19. Should age values stay exactly as reported, or be converted to a single format (e.g., a median reported where a mean is expected, or only a range)? *To discuss further.* The user asked how a median or a range could become a mean. It can't, exactly; it can only be estimated. Meta-analyses use published formulas for this: Hozo et al. (2005) and Wan et al. (2014) estimate mean and SD from the median plus range or interquartile range, assuming a roughly symmetric distribution. Ages of convenience samples are usually right-skewed (many students, a few older participants), so these estimates run low. Proposed: extraction stores exactly what's reported, with a Median age column so a median never lands in Mean age. Any estimate is made later in the analysis, labelled as estimated, with a sensitivity check that leaves those papers out. *Decided 2026-10-15 (answer to 38 governs): record age in the existing columns (Min, Max, Mean, Median, SD), plus an Age reported as column saying which forms the paper gave. Converting between forms is left to the analysis.*

**D. Extraction pipeline**

20. Should extraction run as a script calling the Claude API (recommended) or through subagents? Running it through the API needs an API key in `.env`. *Decided 2026-11-22: a script calling models on Azure (Microsoft Foundry for Claude).* All final processing is done by code and model calls on Azure, including the author checks (Q39); ad-hoc checks run during planning are exploratory only. Foundry can host batch deployments (the user has used them before; batch typically gives a ~50% discount, so cost estimates at list price are an upper bound). Anthropic's own documentation lists its Message Batches API as unavailable on Foundry, so whether batch covers Claude models, or only some model families, is to be checked against the model list when the deployment is set up. Claude on Foundry has no server-side refusal fallbacks (the SDK's client-side fallback middleware is used instead). Structured outputs and prompt caching work. The user will supply the Foundry endpoint and key (not yet available as of 2026-11-22).
21. Which model(s), and what budget? Current pricing still needs checking. *Under discussion 2026-11-22; deferred.* Candidates should include non-Anthropic models available on Azure, not only Claude. Choose by a pilot on the tuning papers: field-level accuracy against the reference coding vs. cost per paper. A model from another family is also a natural second model for the agreement check (Q26).
    - *Candidate list (compiled 2026-12-01, before the Azure account exists).* Prices are per million input / output tokens. Anthropic prices are Anthropic's list rates, which Foundry also charges; the rest come from third-party pricing blogs that partly disagree, so all names and prices are to be confirmed against the actual Foundry catalog and Microsoft's pricing page.

      | Model | Maker | Price (in / out) | Role |
      |---|---|---|---|
      | GPT-6.1 Sol | OpenAI | $2 / $10 | Main candidate (`azure-openai` provider) |
      | GPT-6 Astra | OpenAI | $10 / $50 | Stronger option / retry model |
      | GPT-6 Luna | OpenAI | $0.10 / $0.50 | Cheap baseline |
      | GPT-5.6 Terra, GPT-5.5 | OpenAI | ~$2 / $12, $5 / $30 | Previous generation; fallback if newer models aren't in the region |
      | Claude Sonnet 5.5 | Anthropic | $2 / $10 | Main candidate (`foundry-claude` provider) |
      | Claude Opus 5.5 | Anthropic | $4 / $20 | Stronger option / retry model |
      | Claude Haiku 5.5 | Anthropic | $0.10 / $0.50 | Cheap baseline |
      | Claude Fable 5.2 | Anthropic | $8 / $40 | Most capable; retry step at most |
      | MAI-Thinking-1 | Microsoft | unknown | Include if it supports strict JSON-schema output |
      | Grok 4.1 Fast, Mistral Large, Llama, DeepSeek | xAI, Mistral, Meta, DeepSeek | Grok ~$0.20 / $0.50; Mistral Large ~$0.50 / $1.50 | Only if they enforce a JSON schema strictly (unconfirmed) |

      Full-run cost estimate: ~30M input tokens of paper text plus ~5–12M output tokens (thinking included), so ~$100–200 for the $2 / $10 models and ~$220–350 for Opus 5.5. Azure reportedly offers OpenAI models a batch/Flex tier at half price; Claude on Foundry has no batch option as far as known.

      Proposed tuning comparison (~$15–25 on the 40 tuning papers): GPT-6.1 Sol and Claude Sonnet 5.5 as the main same-price pair, GPT-6 Astra or Claude Opus 5.5 as the stronger option, GPT-6 Luna or Claude Haiku 5.5 as a cheap baseline, and MAI-Thinking-1 if it qualifies. Choose on agreement with the old coding and quote fidelity first, then cost.

      Selection criteria beyond cost: strict JSON-schema output (required); quote fidelity (`check_quotes.py` verified share); rates of invalid output, refusals and truncation; room for long outputs on multi-study papers; a pinned model version that stays available through the paper's review, and its retirement date; per-minute token quotas and batch availability; and whether the model runs on Microsoft's servers or its maker's (to check against the IEEE Full-Text API terms).

      To check once the account exists: which of these the deployment offers, strict-schema support, quotas, and hosting.
22. Should the abstract be passed to the model too? The XML has no abstract, but the cached metadata does, and abstracts often state N. *Yes (2026-11-22).*
23. Should the step-by-step plan above (steps 1–2) be rewritten to work from `data/fulltext/*.xml`? It still describes converting PDFs with PyMuPDF. *Yes, work from the XML (2026-11-22).* *Plan rewritten 2026-12-01 (§2, steps 3–6).* Size measured 2026-11-22: 2,306 files; with markup stripped, median ~51K characters (~13K tokens), max ~72K; ~116M characters in all (~30–40M tokens).
24. Should the keyword search that narrows each paper to its participant passages stay, or should the model read the whole paper? *Decided 2026-11-22: the model reads the whole paper (cleaned text from the XML, keeping section headings, tables and captions, dropping math markup) plus the abstract. Keyword search is used only for checking: each extracted value carries a quote, and code confirms the quote appears in the paper.*

**E. Validation**

25. Adopt the proposed validation design in place of the 10% second-reader check? *Superseded: the revised validation design was adopted instead (2026-11-22).*
26. What second model family or second prompt for the agreement check? *Not needed: no second model under the adopted design (2026-11-22).*
27. What stopping-rule thresholds? Suggested: minimum 30 checks, stop when the 95% interval is within ±5 points, maximum 100. *Not needed: fixed sample sizes under the adopted design (2026-11-22).*
28. Which fields count as key for the per-field audit? *Moot: all old-data fields are compared automatically, and the 2020+ audit checks every field (2026-11-22).*
29. Should part of the test set be reviewed blind, without the model's answer visible? If so, how many papers? *No (2026-11-22).*
30. Will a second human code ~20 papers so human–human agreement can be reported? *No; the old coding serves as the independent human reference (2026-11-22).*
31. How big should the 2020+ audit be? It's needed for the new gender columns and for differences in reporting since 2019. *Decided 2026-11-22: ~40 papers plus every row with a non-binary/other gender count (capped at a random 100).*

**F. Scope and housekeeping**

32. When ISMAR 2026 appears on Xplore, should it be added (rerun discovery)? Or freeze the dataset at a cutoff date? *Add it when available (2026-10-15).* The risk is timing: the conference proceedings can take weeks to months after the conference to appear on Xplore, while the TVCG special issue usually appears around the conference. Still to decide: a last date to wait until, after which ISMAR 2026 is left out (or only its journal track kept) and the methods say so. *Status 2026-12-01:* the journal-track papers are on Xplore as early access; the conference proceedings aren't yet.
33. Should the untracked dotfiles in the repo root (`.bashrc`, `.profile`, `.claude/` etc.) be deleted or gitignored? *Resolved 2026-11-22: sandbox artifacts, no action.* They are empty placeholders (`/dev/null` device nodes) that the Claude Code sandbox mounts over config paths; they exist only inside the sandbox, and `git status` outside it is clean.
34. Should the full-text API's coverage of 2015-era papers be confirmed with a small test fetch before committing to the plan? *Resolved: all 326 VR 2015–2019 papers were fetched (checked 2026-11-22).*
35. `data/` is gitignored, so `data/IEEEVR2015-2019.xlsx` isn't in git or in the 2026-10-09 backup. Should it be backed up separately? *Resolved 2026-11-22: already covered. The 2026-10-14 backup (`mind-gap-backup-2026-10-14.tgz`) contains it, along with the 2015–2019 indexes and all 2,306 full-text XMLs.*

**G. Data capture and format** *(raised 2026-10-14; answered 2026-10-15)*

36. Counts computed from percentages that aren't whole numbers (e.g., 37.5% of 22 = 8.25)? *Round to the nearest whole number, and record whether the paper gave counts or percentages* (Gender reported as column, §3).
37. Gender counts that don't add up to Total participants? *Record the numbers as given and set Review flag.*
38. Ages in other forms ("over 18", "18–25" brackets, age groups with counts)? *Keep the Min, Max, Mean, Median and SD columns, and add Age reported as. Analyze further after extraction.* This answer governs where it differs from the answer to 19. Rule added to §3: every form goes into the five columns (e.g., "over 18" → Min age 18; brackets → Min/Max from the lowest and highest bracket ends), and Age reported as holds the paper's age text verbatim, so the analysis can separate the forms. *(2026-10-15: verbatim text rather than a list of form categories.)*
39. Where do First/Last author and keywords come from? *User's guess: the paper is more accurate than the metadata.* **Decided 2026-11-22: metadata, with automatic checks and a corrections list.** The full-text XML holds only the article body, with no title block or author list, so the paper's own author list is available only from PDFs, which we have for 109 of 1,980 papers. Keywords exist only in the metadata.
    - *Check against the old data (2026-11-22).* The 325 matched VR 2015–2019 papers were compared on First author (surname) and Total authors. Of 7 first-author mismatches, 5 are formatting (Bönsch/Boensch, Weißker/Weisseker, and comma artifacts like `Wang_ Bin` in the old data), 1 is an old-data typo ("Wagner Fihlo"), and 1 looks like a metadata error: 7383334 has "Matias Volante" where the old data has "Volonte". Of 8 author-count mismatches, 5 have no count in the old data, 1 is a metadata error (7504686 lists the affiliation "German Aerospace Center" as an author: 7 instead of 6), and 2 are unresolved (8797989: old 7, metadata 5; 8642443: old 7, metadata 6). So the metadata is wrong on roughly 2 of 325 papers, about as often as the old hand coding.
    - *Automatic checks (pipeline steps, run as code with model calls on Azure; decided 2026-11-22).* (1) Institution-as-author: a regex pre-filter on institution words (Center, University, Institute, Laboratory, Department, etc.) picks candidates, and a model call decides whether each is a person or an organization, since the regex alone gives false positives. An exploratory run on 2026-11-22 (regex only, not part of the pipeline) found 4 candidates in 2,306 papers: 1 real (7504686, "German Aerospace Center"), 3 false positives (the person "Evan G. Center"). (2) For the 109 papers with PDFs, compare First author, Last author and Total authors against the PDF's title block and flag differences. Needs a PDF text library (PyMuPDF) added to the project.
    - *Corrections (decided 2026-11-22).* The pipeline flags problems (author checks, failed automatic checks, review flags) into a review file. A person records each decision in a versioned corrections file (article number, field, corrected value, reason, who and when), and the pipeline reads that file and applies it when the CSV is assembled; the cached metadata stays untouched. Every applied correction is logged, so the output can be traced back to it. First entries to review: 7504686 (drop "German Aerospace Center"), 7383334 (Volante vs. Volonte), 8797989 and 8642443 (author counts).
40. Delivered file format? *One CSV with all the data. Keywords as given, `;`-separated. Mean values exactly as reported, keeping decimals.* Proposed details: UTF-8, numbers written as text exactly as printed (so 24.30 stays 24.30). Checked 2026-10-15: 32 of the 188,872 cached keyword strings, on about ten papers, contain a `;` themselves, all garbled ACM classification strings. They're kept as given.
41. A written old-to-new column mapping? *Yes, though it matters little: the old data has only one participant who was neither male nor female.* Added under "Previous dataset" above.

All questions except 21 are answered (as of 2026-11-22). Still open: 21 (model choice, deferred until the Azure endpoint exists; include non-Anthropic models) and the ISMAR 2026 wait date in 32.

## 3. Data Schema

Delivered as **one UTF-8 CSV** holding every venue and year. One row per study, so a paper with several studies has several rows, plus a **Study 0** row per paper holding the paper-level total of unique participants and the combined demographics. Study 0 leaves out pilots and reused studies already counted elsewhere in the dataset (at assembly it leaves out every reused study; ones whose source turns out to be outside the dataset are added back by correction). A single-study paper gets a Study 0 row too, a copy of Study 1. The paper-level fields (Article number through Total authors) repeat on each of its rows. A paper with no user study gets a single row, with `Has user study: No` and Study number **NA**. Article number plus Study number identifies a row.

| Field | Notes |
|---|---|
| Article number | IEEE Xplore article number (`article_number` in `data/index.csv`); identifies the paper and links rows from the same paper |
| DOI | From the cached metadata |
| Year | Publication year (conference presentation year for journal-track papers, to keep it aligned with the venue-year the paper "belongs to") |
| Venue | `IEEE VR` or `ISMAR` — which conference the paper belongs to, regardless of track |
| Type | `Conference` or `Journal` |
| Title | Full paper title |
| First author | From the cached metadata, with corrections applied (see Q39) |
| Last author | From the cached metadata (senior/PI author by convention, if distinguishable from "second author" in a 2-author paper) |
| Total authors | Integer count |
| Author keywords | `author_terms` from the cached metadata, semicolon-separated, each term as given |
| IEEE terms | `ieee_terms` from the cached metadata, semicolon-separated, each term as given |
| Has user study | `Yes` / `No` — whether the paper involved human participants |
| Study number | 0 for the paper-level total row; 1, 2, … in the order the paper presents its studies; **NA** for a paper with no user study |
| Study label | The paper's own name for the study, copied verbatim (e.g., "Study 2", "Experiment 1", "Pilot study"); **NA** if the paper doesn't name it, for Study 0, or if there is no user study |
| Study type | e.g., `Main`, `Pilot`, `Expert`, `Crowdsourced`, `Informal` (informal feedback sessions; the list isn't fixed and may grow in the pilot); **NA** for Study 0 or no study |
| Reused from | For a study the paper reuses from earlier work: the citation as the paper gives it (`uncited` if it gives none), replaced by the source paper's Article number once a person confirms the source is in this dataset. **NA** for a new study, Study 0, or no study |
| Total participants | Integer, for this study (unique participants for the whole paper on Study 0); **NA** if no study or count not reported |
| Count basis | `Recruited`, `Analyzed` or `Unknown`: which count Total participants holds. `Unknown` when the paper gives one N without saying which |
| Recruited participants | Integer: the number recruited, when the paper states it separately from the analyzed count (e.g., "30 recruited, 2 excluded"); otherwise **NA**. Lets the comparison with the old coding, which probably used recruited counts, sort recruited-vs-analyzed differences automatically *(added 2026-11-22)* |
| Female participants | As reported by authors' own terminology; **NA** if not reported |
| Male participants | As reported by authors' own terminology; **NA** if not reported |
| Non-binary participants | **NA** if not reported |
| Prefer not to say | Participants who declined to give gender/sex; **NA** if not reported |
| Gender not reported | Participants the paper says gave no answer or whose gender is unknown (as distinct from declining); **NA** if not reported |
| Other gender | Catch-all for any other category (e.g., "other," "genderqueer"); **NA** if not reported |
| Other descriptors | The authors' own labels for the Other gender count, copied verbatim; **NA** if none |
| Gender reported as | `Counts` or `Percentages` (counts were computed and rounded), or `Both`; **NA** if no gender/sex data reported |
| Min age | Lower end of the ages reported (range, lower bound, or lowest bracket); Age reported as shows which; **NA** if not reported |
| Max age | Upper end of the ages reported (range or highest bracket); Age reported as shows which; **NA** if not reported |
| Mean age | As reported, decimals kept exactly as printed; **NA** if not reported (never a median) |
| Median age | As reported; **NA** if not reported |
| Age SD | As reported, decimals kept exactly as printed; **NA** if not reported |
| Age reported as | The paper's age text for this study, copied verbatim (e.g., "aged 18–35 (M = 24.3, SD = 3.1)", "all participants were over 18"). If age appears in more than one place, the passages are joined with ` … `. **NA** if age not reported |
| Gender term | The paper's own wording: `gender`, `sex` or `unclear`; **NA** if no gender/sex data reported |
| Notes | Free text: exclusions, derivations (e.g., counts computed from percentages), anything unusual |
| Review flag | `Yes` when the row needs human review (e.g., demographics reported only for all studies combined, gender counts that don't add up to Total participants, failed automatic checks); otherwise `No` |

Any field the paper does not report gets the literal string **NA** — never a blank cell and never `0` (a blank/0 is ambiguous between "not reported" and "reported as zero"). This applies to every field above except Article number, Year, Venue, Type, Title, First/Last author, and Total authors, which always come from the metadata. The participant and age fields describe the row's own study, not the whole paper.

### Extraction rules / edge cases
- **Use authors' own terminology** for gender categories rather than normalizing; keep a separate "descriptors" field to preserve nuance (some papers use "sex," some "gender," some conflate the two — note this ambiguity in a comments column if needed).
- **Missing data stays missing** — do not infer or estimate; mark it **NA** rather than guessing. NA means *not reported*: a value the paper gives but that is unclear is recorded as the best reading, with a note and Review flag *(decided 2026-11-23)*. Implied gender counts are filled in *(decided 2026-11-23)*: "all male" → Female 0; total plus one of female/male with no other category mentioned → the other is the difference ("20 participants, 8 female" → Male 12), noted but not flagged. Non-binary and other categories are never computed by subtraction. If a paper reports total N and % female but not raw counts, compute raw counts, round to the nearest whole number, set Gender reported as to `Percentages` and note the derivation; if age is reported only as a range (no mean/SD) or only as mean (no range), fill in only what's given and mark the rest **NA**.
- **Gender counts that don't add up**: if female + male + the other gender columns ≠ Total participants, record the numbers as given and set Review flag.
- **Age in other forms**: fill the Min, Max, Mean, Median and SD columns from whatever the paper gives, and copy the paper's age text into Age reported as so the analysis can tell the forms apart. "Aged 19–34" → Min 19, Max 34. "Over 18" → Min 18, Max **NA**. Age groups ("12 aged 18–25, 8 aged 26–35") → Min 18, Max 35.
- **Informal feedback** (e.g., a few people trying the system and commenting) counts as a user study: `Has user study: Yes`, Study type `Informal`, with whatever N the paper gives.
- **Reused studies** *(refined 2026-11-23)*: when a paper reports a study from earlier work (its authors' own or someone else's), record it as a study row with Reused from set to the citation as given, and set Review flag. This holds even when the reused study is the paper's only data: `Has user study: Yes`. (Analyzing a public dataset not tied to a specific earlier study is still not a user study.) The extraction can't tell whether the source is in this dataset, so **every reused study is left out of Study 0** at assembly. A person then checks each one by hand (see Q14): if the source is in the dataset, Reused from is corrected to its Article number and Study 0 stays as is; if not, the study is added back into Study 0 through `config/corrections.csv`. The number of reused studies is reported.
- **Multiple studies in one paper**: one row per study, numbered in the order the paper presents them, with the paper's own name for each study in Study label (so an unnumbered pilot before "Study 1" is Study number 1, Study label "Pilot study", Study type `Pilot`). A separate study has **new participants**: one group doing "two experiments" is one study with two blocks, even if the paper calls them Experiment 1 and 2. Study 0 holds the paper's total of unique participants, leaving out pilots and reused studies already counted; don't add studies together to get it unless the paper says the participants were different people. A single-study paper's Study 0 copies Study 1 (unless that study is a pilot). If demographics are reported only for all studies combined, put them on Study 0, leave the study rows' demographics **NA** and flag them for review.
- **Recruited vs. analyzed**: record the analyzed count when the paper gives it, note exclusions in Notes, and set Count basis to say which count the row holds. If the paper also states a separate recruited count, put it in Recruited participants.
- **Within-subjects/between-subjects or multiple conditions**: participant count = unique individuals, not condition-participation instances.
- **No demographics reported at all** but a study clearly involved human participants: still mark `Has user study: Yes`, fill total N if available, mark gender/age fields **NA** rather than `0`.

## 4. Tooling

All scripts are Python (run so far with 3.12.3; `pyproject.toml` requires ≥3.12) using the standard library plus `requests`, `anthropic` and `openai` (the model SDKs), with dependencies managed by uv in `pyproject.toml` and `uv.lock`. They live in `scripts/`. Run them with `uv run scripts/<name>.py`.

| Script / file | Status | Purpose |
|---|---|---|
| `scripts/xplore.py` | Done | Shared API client. Reads the key from `.env`, caches every successful response in `data/raw/api/` (keyed by the query parameters, so a query is never paid for twice), logs call times in `data/api_calls.json`, stops at 200 calls per rolling 24 hours, and spaces calls ≥0.5 s apart. Also usable as a one-off probe: `uv run scripts/xplore.py publication_number=9583730`. |
| `scripts/discover_volumes.py` | Done | Step 1a: lists candidate volumes per venue/year with hit counts. Only needed again when new volumes appear (e.g. ISMAR 2026). |
| `config/volumes.json` | Done | The reviewed list of 26 in-scope volumes and their Xplore filters (gitignored; the volumes are summarized in §2). |
| `scripts/fetch_metadata.py` | Done | Step 1b: pages through each volume, filters out front matter, writes `data/index.csv` (papers) and `data/index_all.csv` (all records with status/reason). Rerunning is free once responses are cached. |
| `scripts/download_pdfs.py` | Superseded by `fetch_fulltext.py` | Step 3 history: throttled, resumable PDF download. Got the 109 open-access PDFs; subscription papers were blocked by IP-based access. The PDFs are kept for the author checks (Q39). |
| `scripts/fetch_fulltext.py` | Done 2026-10-09 (all 2,306 papers) | Full-text XML via the IEEE Full-Text API, using the access token `IEEE_XPLORE_FT_ACCESS_TOKEN` in `.env`. It needs no entitled network. It POSTs `/auth/token` (form body, as in IEEE's Python SDK) to get a 15-minute `cltoken` (refreshed every 10 min or on "Token Expired"), then GETs `/search/document/<n>/fulltext?format=xml`, which returns the article `<body>` (sections, tables, captions; no abstract or references). Saves `data/fulltext/<n>.xml`, skips papers already fetched, shares the 200/day call budget with `xplore.py`, backs off and retries (1, 2, 4, 8 min) on "Over Qps" and 5xx errors, and logs to `data/logs/fulltext.csv` and `fulltext_run.log`. `--limit N` caps a run. Open-access papers go first. `--index` picks a different paper list (e.g., the 2015–2019 test set). |
| `scripts/match_previous.py` | Done 2026-10-13 | Matches the previous paper's hand-coded VR 2015–2019 papers (`data/IEEEVR2015-2019.xlsx`, invited papers dropped) to the Xplore records from `fetch_metadata.py --volumes config/volumes_2015-2019.json --out index_2015-2019`, matching titles fuzzily and one-to-one, and adds the confirmed omission 8798247. Writes `data/index_2015-2019_test.csv` (326 papers, with old title, old type and match score). This, not `index_2015-2019.csv`, is the 2015–2019 paper list (see Q6). Full text for all 326 was fetched by 2026-10-14. |
| `scripts/papers.py` | Done 2026-11-22 | Shared helpers for later steps: the dataset's paper list (`data/index.csv` + `data/index_2015-2019_test.csv`, 2,306 papers, with a `period` field), the cached Xplore metadata keyed by article number (abstracts, keywords, authors; no API calls), and the old hand coding joined to article numbers. |
| `scripts/xml_to_text.py` | Done 2026-11-22 | Converts `data/fulltext/<n>.xml` to `data/text/<n>.txt`, the text the model reads and quotes are checked against. Title and abstract come from the cached metadata; section headings keep their numbers; tables become one `\| cell \| cell \|` line per row under "Table N: caption"; figures become "Figure N: caption"; footnotes, lists and appendices are kept; inline LaTeX is lightly cleaned and kept, since statistics often sit there (`$(\mathrm{N}=10$` → `(N=10`); citations keep their visible text. Deterministic (checked by rerunning). Also writes `data/text/manifest.csv` (size, section/table/figure counts per paper). Result 2026-11-22: all 2,306 converted, all with abstracts; median ~52K characters, max ~74K, ~118M in all. |
| `config/split_2015-2019.csv` / `scripts/make_split.py` | Done 2026-11-22 | The tuning/test split of the 326 VR 2015–2019 papers (Q8), kept in git. Groups papers by study structure in the old coding and oversamples the harder groups for tuning: 40 tuning (18 single-study, 14 multi-study, 8 no-study), 285 test (177 / 58 / 50), and 8798247 "unscored" (no old coding). Within each group, papers are spread across year and type by seeded systematic sampling. Rerunning reproduces the file exactly; the script refuses to overwrite a different split without `--force`. |
| `scripts/schema.py` | Done 2026-11-22 | The pipeline's output contract and shared helpers. The extraction step must write two files: `dataset.csv` (one row per study, the §3 columns in order, `NA` for missing) and `dataset_quotes.csv` (long format: Article number, Study number, Field, Quote; one line per passage, several allowed per field). The paper-level "Has user study" quote goes on Study number 1. Also defines which fields are numeric (need a quote containing the number), verbatim (must appear in the paper themselves: Study label, Other descriptors, Age reported as) and judgments (quote optional), and the value comparison used everywhere (both NA, or numerically equal so 24.30 = 24.3, or equal text after normalization). |
| `scripts/check_quotes.py` | Done 2026-11-22 | Automatic check on every result (validation step 4). Looks for each quote in `data/text/<n>.txt`: `exact` (after Unicode/dash/whitespace normalization), `case` (ignoring case and accents), `loose` (letters and digits only, e.g. the model rejoined "grad-uate"), or `not found`. Passages joined with "…" are checked piece by piece. Also: numeric values without a quote (`no quote`, or `derived` on Study 0 rows, which are often totals), numbers missing from their quotes (warning `value not in quote`; skipped for gender counts computed from percentages; number words up to twenty are recognized). Since 2026-11-23 a missing number that the prompt allows to be computed is checked against the quoted numbers instead and marked `computed`: a female/male count equal to the difference of two quoted numbers, or 0 with "all"/"only" in the quote; a total equal to the sum or difference of quoted numbers. A value that appears in any of the field's quotes now passes on all of them, and verbatim fields checked against the paper directly. Writes `quote_check.csv` next to the dataset; exits 1 if any value is `not found` or lacks a required quote. Tested 2026-11-22 on hand-made rows for 10049626 (exact, case, loose, ellipsis, fabricated quote and fabricated Study label all classified correctly). |
| `tests/` | Updated 2026-12-01 | pytest suite, run with `uv run pytest` (pytest is a dev dependency; `scripts/` is on the test path; `tests/helpers.py` builds schema-valid synthetic model output). Covers `check_quotes.py`, `check_consistency.py`, `xml_to_text.py` (LaTeX cleanup, every block type, determinism), `extract.py` (local schema check, per-paper errors and stop reasons, resume, refusal of changed settings or an edited prompt, both API providers against a mock HTTP server), `assemble.py` (Study 0 rules, quotes, corrections, end-to-end build), `compare_old.py` (name matching, kappa, rule-difference sorting, pilots, study-count mismatches) and `review.py` (quote highlighting, sampling, exact confidence intervals, every sheet and the scoring). Fetch and discovery scripts, which call the IEEE APIs, have no tests. |
| `scripts/compare_old.py` | Done 2026-11-22 | Validation step 2: compares a `dataset.csv` with the old coding for the papers in one split (`--split tuning` or `test`). Reports Has user study agreement and kappa, number of studies per paper (pilots excluded, as in the old coding), and per-field agreement for Total, Female, Male, Min/Max/Mean age, Age SD, First author (surname; ignores spaces, hyphens, accents, allows Bönsch = Boensch) and Total authors. Study rows are compared in order, only where both sides have the same number of studies; other papers go to `study_count_mismatches.csv`. Sorts two kinds of disagreement automatically: `rule difference (recruited)` (old value = new Recruited participants) and `rule difference (rounding)` (gender count off by 1, computed from percentages). Writes `summary.txt`, `per_field.csv` and `adjudication.csv` (every disagreement with its quote and blank Adjudication / notes columns). `--self-test` compares the old coding, rewritten in the new schema, with itself: 2026-11-22 result 100% on every study field and on Has user study; the only differences are the known author issues (Volante/Volonte, two old-data typos, 7504686's affiliation-as-author, and old author counts that are missing or differ). A test with deliberately altered rows (recruited count, rounded percentage, wrong mean age, extra pilot, extra study, flipped no-study paper) gave the expected outcome for each. Also writes `comparisons.csv` (every comparison, agreements included) for the agreement spot-check. |
| `scripts/check_consistency.py` | Done 2026-12-01 | Automatic check on every result (validation step 4), alongside `check_quotes.py`: gender counts against the total (more is an error, fewer a warning, Q37), recruited ≥ total, whole-number counts, min ≤ mean/median ≤ max, ages within 3–100, Count basis present when there is a total, Gender reported as / Gender term present exactly when there are gender counts, and Study 0 against the countable study rows (equal to a single study; between the largest study and the sum for several). Writes `consistency_check.csv` next to the dataset. |
| `scripts/review.py` | Done 2026-12-01 | The manual review steps. Each sheet is a CSV to fill in (the record) plus an HTML page for reading, with every quote highlighted in context in the paper's text; sheets go to `<run>/review/` and are never overwritten. Samples use fixed seeds. `adjudicate`: old-vs-new disagreements (a random 100 if more than 150) and the 30-agreement spot-check. `audit`: the 2020+ audit, 40 papers stratified by venue and year, 10 of them ones the pipeline calls no-study; one line per field, only wrong values marked, with the full text and highlights on the HTML page. `rare-gender`: every row with a non-binary, prefer-not-to-say, not-reported or other count (capped at a random 100). `queue`: the correction queue (failed quote and consistency checks, model review flags, assembly problems). `score`: the validation figures from the filled sheets, with exact (Clopper–Pearson) 95% intervals. |
| `prompts/extract_v1.md`, `prompts/extract_v1.schema.json` | Draft 2026-11-22, for review | The extraction instructions (system prompt) and the JSON schema the model's answer must match. The user message is the article number plus the paper's `data/text/<n>.txt`. Per paper the model returns `study_inventory` (a short list of the studies and who took part, filled first so the rest is consistent), `has_user_study`, a `studies` list (one entry per study with every §3 study field, each as a value plus exact quotes), and `paper_total` (Study 0, only for papers with two or more non-pilot studies; the pipeline copies Study 1 for single-study papers). Metadata fields aren't asked for. Prompts are versioned by file name and never edited after use; each saved response records the prompt version. Instructions ~9.5K characters, schema ~16K; both are identical for every paper, so they can be cached. |
| `scripts/extract.py` | Done 2026-11-23, not yet run against a real model | The runner. Sends each paper (instructions as the cached system prompt; `Article number` + `data/text/<n>.txt` as the user message) to the chosen model with the prompt's JSON schema as a structured-output constraint, and saves every response as `data/extraction/<run>/responses/<n>.json` (parsed output, raw text, stop reason, token usage, request id, timing, prompt version and hash). A run is pinned to one prompt version, provider, model and effort (`run.json`); rerunning resumes it (valid responses skipped, failed ones retried) and refuses changed settings or edited prompt files. Responses are checked against the schema locally too. Providers: `foundry-claude` (anthropic SDK `AnthropicFoundry`; optional `--fallback-model` adds the SDK's client-side refusal fallback, since Foundry has no server-side one), `azure-openai` (openai SDK against Azure's OpenAI-compatible v1 endpoint, for non-Anthropic models, Q21), and `replay-old` (no API: the old coding as model output, for testing). Settings come from the environment or `.env`: `AZURE_FOUNDRY_API_KEY` + `AZURE_FOUNDRY_RESOURCE` (or `AZURE_FOUNDRY_BASE_URL`); `AZURE_OPENAI_BASE_URL` + `AZURE_OPENAI_API_KEY`. `--dry-run` shows what would be sent. Tested 2026-11-23: both API paths against a mock HTTP server (request shape, streaming, caching header, usage, request id); `replay-old` on the 40 tuning papers, then `compare_old.py --split tuning`: 100% on every study field (one known old author-count difference). Batch deployments are not used yet. |
| `scripts/assemble.py` | Done 2026-11-23 | Builds `dataset.csv`, `dataset_quotes.csv` and `assembly_log.csv` in the run directory from the saved responses (run automatically after `extract.py`; no model calls). Paper-level columns come from the index and cached metadata (keywords `; `-joined). Study rows are renumbered 1, 2, … in the model's order. Study 0 is the model's `paper_total`, or a copy of the only countable study (not a pilot, not reused); with several countable studies and no `paper_total`, or none, Study 0 is all NA and flagged. The model's `review_reason` is appended to Notes as `[Review: …]`, assembly problems as `[Assembly: …]`. Applies `config/corrections.csv` last and logs each change. |
| `config/corrections.csv` | Created 2026-11-23 (empty) | The hand-maintained corrections file (Q39): Article number, Study number (blank = every row of the paper), Field (a dataset column), Value, Reason, Who, Date. Kept in git. |

`data/` (API cache, call log, index, full text, PDFs, extraction runs) is gitignored: it's reproducible from the scripts, and the papers are copyrighted.

Still to build:
- The automatic retry with a stronger model for rows that fail the checks (validation step 4).
- The author checks (Q39): institution-as-author (regex pre-filter plus a model call) and, for the 109 papers with PDFs, a comparison with the PDF's title block (needs PyMuPDF).
- The analysis of the finished dataset (trends over time in gender balance, reporting completeness); on hold as of 2026-12-01.

## 5. Known Limitations

- Coverage is uneven: IEEE VR runs 2015–present, ISMAR only 2020–present, so venue comparisons are limited to 2020 onward. Full text for all papers came from the IEEE Full-Text API (see §4).
- Demographic reporting norms still vary within 2020–present (non-binary/other categories are more common than in earlier years but still inconsistently reported), so absence of an "other" count doesn't necessarily mean an all-binary participant pool.
- Determining "last author" as the senior/PI author is a convention, not a guarantee — some subfields/labs order authors alphabetically or by contribution instead.
