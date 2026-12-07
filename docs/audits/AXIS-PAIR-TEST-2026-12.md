# Axis pair test, 2026-12 (WS4)

Status: PRE-REGISTRATION. Written and committed before any sensationalism or
opinion score was read for this test. The results section is empty until the
run. Nothing in the product changes (90-day freeze); this only measures.

## Why

Text-based political lean was retired on 2026-11-04 after the pair test: same
event, outlets the roster places apart, AUC 0.443 against 0.75 to proceed and
0.65 to stop. The other text-read axes (sensationalism, opinion vs reporting,
factual rigor, framing; `pipeline/analyzers/`) have fixture tests only, never an
external one. This holds them to the same bar where an external label exists.

## What the repo carries offline (checked, not scored)

- `data/roster/pair-test/*.json` stores matched URL pairs for four outlet pairs
  and no scores; `pair-test-scores/` carries lean scores only. Re-scoring other
  axes would need a re-fetch of every body (robots.txt, network); not used here.
- `frontend/public/data/deepdive/<cluster>.json` carries, per article, all six
  axis scores and their rationale, with the outlet, grouped by story cluster
  (same event). Git history holds 26 daily editions of it (22,377 distinct
  articles, 1,155 clusters). This is the corpus. Article text is never copied
  into the repo; only numbers are written.
- `frontend/build-data/archive.json` members carry lean and rigor only.

An article is ANALYSED when its rationale contains the axis block (the engine
gives an article under 150 words fixed default scores and no block). Only
analysed articles enter any test, so a default is never read as a measurement.

## Design (common)

Unit = one story cluster (same event). Within a cluster, the class A articles
and class B articles are each reduced to their mean axis score; the unit is
(mean_A, mean_B). Pooled over units:

    AUC = P(mean_A > mean_B), ties counted as one half.

Thresholds are the lean test's: AUC >= 0.75 proceed, < 0.65 stop, in between
inconclusive. Minimum 20 units with both classes, else "insufficient". CI:
percentile bootstrap over units, 2,000 resamples, seed 11. The verdict uses the
point estimate as in `pair_test.py`; the CI is reported beside it and a verdict
whose CI straddles a threshold is flagged. If an article appears in several
editions the newest stored version is used; a cluster id is one unit.

A high AUC here is capped at "agrees with the outlet-class label"; a low one is
informative, as in the lean test.

## Test 1: sensationalism (primary)

Hypothesis: tabloid copy scores higher on `sensationalism` than broadsheet copy
of the same event.

Classes, fixed from `data/sources.json` before scoring:

- A (tabloid): `type == "tabloid"`. Exactly four outlets: `new-york-post`,
  `daily-mail`, `the-sun-uk`, `daily-express`. The Mirror is NOT in A: the
  roster types it `digital`. Not reclassified to suit the test.
- B (broadsheet): `type == "broadsheet"` (306 outlets).
- Both restricted to `country` in {US, GB, IE, AU, NZ, CA}, because the lexicon
  is English; all four tabloids are US or GB.

Primary result: all units with both classes under that restriction.
Secondary (reported, not used for the verdict): same-country units only (A and B
from the same country); and article-level AUC (every A article against every B
article of its cluster) with a cluster bootstrap. Also reported: each tabloid
outlet's own AUC where it has >= 20 units.

## Test 2: opinion vs reporting (if the corpus allows)

(Pre-registered text, retained as written. See the results section: the label turned
out to be circular.)

Hypothesis: an article whose own URL path is an opinion section scores higher on
`opinion_fact` than a news article of the same event.

Label (external to the engine, read from the URL only): the path, query
stripped, matches `/(opinion|opinions|commentary|comment|editorial|editorials|
column|columnists|op-ed|oped|views|viewpoint|perspective)(/|$)` (written as one
pattern, no line break). A = such URLs; B = every analysed article in the same
cluster whose URL does not match and is not a news.google.com redirect
(redirects hide the path and are in neither class). Same unit, metric and
thresholds as Test 1. Minimum 20 units, else the result is "insufficient" and
the missing piece is reported.

## Test 3: factual rigor and framing

No label of the required kind exists in the repo: there is no external ground
truth for which article of an event is more rigorous or more loaded. Outlet type
(`fact_check`, `wire`) is a weak proxy and would test the outlet, not the words,
so the objection that retired lean applies. These two axes are NOT tested here.
The smallest pipeline change that would permit it is described in the results
section; it is not made.

## What would change the call

Per axis, as in the lean programme: AUC < 0.65 on >= 20 units means the axis does
not separate the classes it claims to read; between 0.65 and 0.75 is
inconclusive and said so; >= 0.75 means it agrees with the class label. The CEO
decides what to do with the result; this document changes no surface.

---

# Results (run 2026-12-07)

Run with `python3 scripts/roster/axis_pair_test.py --out docs/data/axis-pair-test-2026-12.json`
(numbers only; the script and data are reproducible from git history pinned at
`b553a8b200ec`). The design above was not changed after the scores were read.

**Correction to the pre-registration text.** It quoted a corpus of 22,377
articles and 1,155 clusters over 26 editions. That was measured on a checkout
whose git history was still being fetched. On the full history the corpus is
**82,309 articles, 4,277 clusters, 99 deepdive commits across 94 dates
(2026-08-30 to 2026-12-06)**. Class definitions, metric, thresholds and
minimum were fixed before any score was read and are unchanged.

## Test 1: sensationalism, tabloid vs broadsheet (primary)

| | units (clusters) | AUC | 95% CI | verdict |
|---|---|---|---|---|
| Primary (English-language countries) | 278 | **0.464** | 0.408 to 0.523 | **stop** (< 0.65) |
| Same country only | 214 | 0.481 | 0.416 to 0.544 | stop |
| Article level (1,326 pairs, cluster bootstrap) | 278 | 0.461 | 0.411 to 0.515 | stop |
| New York Post | 106 | 0.429 | 0.340 to 0.519 | stop |
| Daily Mail | 187 | 0.449 | 0.380 to 0.519 | stop |
| Daily Express | 34 | 0.471 | 0.294 to 0.647 | stop |
| The Sun | 0 | n/a | n/a | insufficient |

754 analysed tabloid articles and 2,468 analysed broadsheet articles. The
tabloid mean sits 1.45 points BELOW the broadsheet mean in the same event
(mean of unit gaps); 10 of 278 units tie exactly. Over all analysed articles the
per-class mean is 15.6 (tabloid) against 14.4 (broadsheet), on a 0 to 100 scale
where nearly everything is 10 to 20. No CI reaches 0.65; the upper bound of the
primary is 0.523. The axis does not separate the outlets the roster itself
types as tabloids from broadsheets covering the same event, and the point
estimate is on the wrong side of 0.5, as lean was (0.443). By the pre-registered
rule: stop.

What this does and does not show. It shows the sensationalism score does not
track the outlet-class label. It does not show the label is right about every
article (a tabloid can run a sober wire rewrite, which pulls the AUC toward
0.5; the lean test carried the same caveat), and the Mirror, a tabloid by common
usage, is excluded because the roster types it `digital`. A low AUC is
informative; it is not proof that sensationalism is unmeasurable.

## Test 2: opinion vs reporting, opinion-section URL (secondary)

**INVALID AS PRE-REGISTERED (CIRCULAR). Do not read the 0.994 as a pass.** The
label is the opinion-style URL path, and `pipeline/analyzers/opinion_detector.py`
reads the URL: `_metadata_score` builds `f"{url} {section} {title}"`, returns 90
when "opinion", "editorial", "op-ed", "oped" or "commentary" appears, adds it at
weight 0.12, and then floors the score at 70 (`if metadata >= 90: weighted =
max(weighted, 70.0)`). The test therefore measured that rule, not the words. I
did not check the detector's inputs before pre-registering the label, which was
my error; the desk review caught it. The original numbers are kept, labelled
circular: AUC 0.994 (CI 0.981 to 1.0) over 160 clusters, mean gap 53.3 points,
opinion-path 68.5 (n=207) against other 13.5 (n=42,089).

**Text-only re-run (same design, same 160 clusters, same bootstrap).** The stored
rationale carries all eight opinion sub-scores, including `metadata_score`, so
the pre-floor text score can be rebuilt: the seven text signals at the engine's
own weights (pronoun .12, subjectivity .18, modal .12, hedging .06, attribution
.15, value judgment .06, absolutist .19), with the metadata term, the floor and
the tier/source-type baseline all removed. Result: **AUC 0.863, 95% CI 0.806 to
0.912**, 0 ties, mean gap 6.1 points (opinion-path mean 19.3, other 11.9, on that
unscaled sum, which tops out near 88). By the pre-registered rule that is above
0.75, and the lower CI bound is above 0.75. What it still is: agreement with a
publisher's own section label, on 207 analysed opinion-path articles, direct-feed
outlets only (23,400 Google News redirect URLs hide their path). Residual
weakness: the text signals (first person, modals, absolutist phrasing) are
exactly what opinion pages differ in, so this is the engine detecting format; it
is not a test of accuracy on unlabelled copy. The reconstruction rebuilds the
score from rounded (one decimal) sub-scores; I did not verify it against the
stored score, because the stored score includes the floor by design.

What a fully valid test would need: scores computed by the engine with the
URL/section floor switched off on the same article text, which needs the article
text and so is a pipeline-side measurement (not made). The reconstruction above
is the offline approximation.

## Sensationalism: inputs audited for bias in either direction

`pipeline/analyzers/sensationalism.py` takes no URL, section or outlet-type
input. Its only non-text input is `source.tier`, used as a baseline floor for
short copy: us_major 15, international 18, independent 22, weighted by
`1 - words/500`. That floor favours the broadsheets in the independent tier
(22) over the tabloids (international 18; NY Post us_major 15), so it could
only push the tabloid-minus-broadsheet gap DOWN, the direction of the result.
It was therefore re-run on the pre-blend text score (0.5 headline + 0.5 body,
stretched, floor 3, rebuilt from the stored `headline_score` and `body_score`):
**AUC 0.473 (CI 0.415 to 0.532), 278 units, verdict stop.** The stored score
agrees with the pre-blend score within one point for 88% of articles. The
floor explains about 0.01 of AUC, not the result.

## Data-handling correction

1,241 stored rationales (of 82,309) are JSON text rather than objects (older
export format). The first run matched them by substring; the final run parses
them. Unit counts and the primary verdicts are unchanged; the only moved number
is the same-country CI, 0.411 to 0.547 before, 0.416 to 0.544 now.

## Test 3: factual rigor and framing: not testable offline

The corpus has no ground truth for either. What is missing: a label of which
article of an event is more rigorous, or more loaded, that does not come from the
outlet. The smallest pipeline change that would collect one (not made): add an
optional `reference_label` field per article in the deepdive export, populated
from an independent source (fact-check `ClaimReview` markup where the article
carries it, or a small hand-labelled gold set of about 60 clusters with the
article pair chosen by a human), and run this same script on it. Without that,
the only labels available are the outlet's own type, which tests the outlet and
not the words.

## Risks and limits

- One engine version per article: the corpus spans 94 days of scoring code; the
  analysers may have changed within it.
- Cluster membership is the pipeline's own; a loosely clustered event adds noise
  that pulls AUC toward 0.5.
- Test 1 has only four tabloid outlets, two of which carry most units; The Sun
  contributes none: all 198 of its articles in the corpus are default-scored
  (no full-text block), so none is analysed.
- A tie rule of one half and means per class per cluster are as pre-registered.
