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
