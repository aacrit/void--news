# Void News

News aggregation with 6-axis rule-based NLP bias analysis. 1,061 sources,
158 countries. **Live: https://news.voidvision.org** (Cloudflare Pages).

**This file is the current state and the rules in force.** The record of how it
got here is `docs/CHANGELOG.md` (29 rev entries, verbatim) — grep it when you
need the reasoning behind a decision or the root cause of a past defect. What
is unfinished is `docs/OPEN-ITEMS.md`. Keep this file short: it is re-read at
the start of every session, so anything that does not change what you do today
belongs in one of those two.

---

## Architecture

```
GitHub Actions (daily 00:13 UTC cron, plus 04:13 and 10:07 as backups: GitHub
  starts crons 6-10 h late, so the first to start after the 08:00 UTC Gemini
  quota reset runs the edition and the rest stand down on today's builtAt; one
  that starts before 08:00 waits up to 45 min or stands down; no cron on minute
  0 or 30. A scheduled task cannot dispatch reliably: its messages arrived
  20-44 h late, 2026-11-10/11.
  A Cloudflare Worker cron (`worker/src/press.ts`, 08:10 UTC) dispatches
  pipeline.yml with the `GH_DISPATCH_TOKEN` secret unless today's edition is
  live (Paper `<time>` = builtAt) or a run is queued; a no-op without the
  secret, and the GitHub crons above stay as backups)
  → pipeline → pipeline_state.db (SQLite, VOID_SQLITE_PATH)
  → static JSON + MP3 committed to the repo
  → pipeline.yml dispatches deploy-cloudflare.yml (workflow_run kept as a 2nd path)
  → Next.js static export → Cloudflare Pages
  → verify-production.yml asserts ~22 checks on the LIVE served HTML

Live user writes (ship board, feedback) → Cloudflare Worker → D1 (void-live)
```

**There is no Supabase.** Decommissioned 2026-09-01 after an egress lockout
returned 402 on every REST call. Every read is static JSON on the CDN; the only
live database is D1, behind the Worker. `supabase/migrations/001-079` is
historical and applied by nothing.

**The switch:** `pipeline/utils/supabase_client.py` binds `supabase` to a
PostgREST-compatible SQLite shim (`pipeline/utils/pgrest_sqlite.py`) when `VOID_SQLITE_PATH`
is set, so ~40 call sites keep their imports unchanged. Without that env var it
raises `EnvironmentError` — which is why importing a pipeline module in CI can
fail for reasons that have nothing to do with your change.

**Phrase counts** (the lexicon corpus) live in `phrase_counts.db`, a separate file with its own cache key (`void-phrases-v1-`) and artifact (`void-phrase-snapshot`), so the corpus can never bloat or endanger the state. Losing it costs accumulated counts, not the product.

**State** lives in `pipeline_state.db` (gitignored), restored from the Actions
cache (`void-state-v1-`), falling back to the gzipped `void-state-snapshot`
artifact (90-day retention). **There is no R2 sync** — several in-repo comments
claim one; it was never implemented. That artifact window plus the cache is the
entire durability floor for the `printed_stories` archive.

**The Worker deploys from `deploy-worker.yml`** on any change under `worker/`
that reaches main, or on dispatch: D1 migrations first, then the code, then
`IP_SALT` once if the Worker has none. It uses the Pages deploy's
`CLOUDFLARE_API_TOKEN`, which needs Workers Scripts and D1 edit rights.

**Stack:** Python 3.11+/spaCy/NLTK (rule-based NLP, no LLM in bias scoring),
Gemini 2.5 via google-genai, Kokoro-82M TTS (Apache-2.0, CPU, own venv
`.venv-tts`), Next.js 16/React 19/TypeScript, native CSS + Web Animations API.

---

## Rules in force

### Rule 1: zero factual error

**Nothing Void publishes may contain a factual error. This outranks every
other rule in this file.** If show-don't-tell, the dash ban, a word budget or a
deadline conflicts with getting a fact right, the fact wins and the other rule
yields.

This is a standard, not a hope, so it is stated as behaviour:

- **Every factual claim traces to a source in the data.** Not to model
  knowledge, however certain. If the source does not carry it, it does not
  ship. This is already enforced for History scripts by H-01 and H-10, and for
  every LLM prompt by the grounding line.
- **Silence beats a plausible reconstruction.** A claim that cannot be sourced
  is cut, not softened, not hedged into place. Where a quote is attributed,
  paraphrased or secondhand, say so out loud or do not use it.
- **Where two sources genuinely disagree, publish the disagreement.** Do not
  pick one and present it as settled, and do not average them. An unreconciled
  range is honest; a false precision is not.
- **A number that goes stale is a future error.** Do not publish a count that
  changes with time ("ten presidents", "sixty-five years on") when a durable
  formulation exists.
- **Check the convention before calling something a defect.** Two reported
  errors in the 2026-09-20 audit were refutations: a population figure another
  field licensed, and a sort year that seventeen events share. Acting on an
  unverified finding introduces an error while claiming to remove one.
- **Verify, then report.** Never state that something is fixed, committed or
  passing without reading back the thing itself. A chained command that echoes
  success is not evidence.

**Controls, because a rule nobody can fail is not enforced.** Every class of
factual error found in production gets a check that makes it structurally
impossible, not a note asking people to be careful:

| Check | Catches |
|---|---|
| `tests/test_history_data.py` | figure identity against its own link, impossible lifespans, malformed attribution |
| `tests/test_history_script.py` (H-01..H-11, H-18) | a quote not in the sources, a hedge not said aloud, a speaker not named, a spoken number the event record does not carry |
| `tests/test_history_audio.py` | audio that no longer matches its corrected script |
| `pipeline/editorial/standard.py` | the daily feed's editorial rules, run at write time and against served HTML. **E-13** a number not in the sources, **E-14** a quotation not in the sources |
| `tests/test_grounding.py` | a card's evidence not outliving the run that wrote it, and **publisher prose in the committed tree**: `pipeline/editorial/grounding.py` keeps a verification INDEX of what a card was written from (the set of numbers, a Bloom filter of 4-word shingles), never the articles, so E-13 and E-14 can still be run after the run without the repo carrying the text. It used to carry the text: 519,041 characters of it, committed, against `docs/IP-COMPLIANCE.md`'s top control. The gate fails on any committed record that is format 1 or holds a string over 12 words. Since 2026-12-07 each passage is indexed on its own bound (title and summary up to 3,000 characters each, body up to 3,000, above the writer's 2,200), so "index cap below writer window" comes only from an older record or a summary over 3,000 characters with no body |
| `tests/test_rigor.py` + `pipeline/validation/rigor.py` + `scripts/audit_grounding.py` | Rule 1 measured in sentences, PUBLISHED at `/standards` since 2026-12-07 (CEO Move 2; `app/lib/standards.ts` reads `build-data/rigor.json`, `cuts.json`, `docs/data/rigor-series.csv` and `pipeline/editorial/corrections.json` at build time, never prints a cut sentence): per product, the share of published sentences whose anchor an enforced rule CHECKED against evidence that can confirm it. Floors: **F-1** a confirmed E-13/E-14/E-16 finding on a shipped card or point (a stub, format-2 or export-stage record is "cannot confirm", never a failure); **F-2** a shipped card with no record, a fresh card without a pre-truncation one; **F-3** a TL;DR, Opinion or On Air that shipped with its grounding pass incomplete and NOT labelled "Not yet verified" (CEO: label, never withhold; `daily_briefs.grounding_ran`, `lib/verification.ts`); **F-5** a correction unapplied or naming no gate. Runs in `auto-merge-claude.yml`, and `--floors` in `pipeline.yml` before the data commit |
| `tests/test_cut_confirmed.py` + `pipeline/editorial/cut_confirmed.py` | **Cut and publish** (CEO 2026-10-04, after run #389 held a whole edition for two wrong lines): at the end of the export, a summary sentence or a point the F-1 gate would CONFIRM as wrong is cut from `feed.json`, the latest archive rows and the state DB, logged in `build-data/cuts.json`, and the rest ships; nothing new is written in its place (a lede the cut orphans, E-20, takes the card's own consensus point 1, as Stage 2's cut does). "Cannot confirm" never cuts. A card is never pulled from the feed (it would move an unprinted story with no /story/ page into the twenty), so a wrong head stays a stop: the gate after the cut is unchanged and still holds the edition on anything left |
| `tests/test_history_copy.py` | an em dash in page-facing prose, a speaker that is a description with nothing behind it |
| `tests/test_history_export_parity.py` | a correction that never reached the served JSON |
| `tests/test_history_thesis.py` (T-01..T-20) + `pipeline/history/thesis_checks.py` | a History **thesis** sentence with no note, a note whose locator holds no stored extract, a number or a quotation not in the cited extract, a spelled-out number or a dash in the prose, a position never tested against a Tier A extract, a verdict of `contradicted` or `supported` on ONE producer's documents (capped at qualified), a verdict resting on absence read as contradiction, a gap left unsaid, an analysis whose result does not recompute from its rows, a Void translation presented as a quotation, a rendering that loses a number or a name, a thesis `published` below the bar of proposal §4e or without its audit stamp, and the served JSON drifting from the thesis. Every check has a planted-defect fixture. The ledger is canonical (`data/history/evidence/<slug>/`), the thesis cites it (`data/history/theses/<slug>.md`), and `export_thesis.py` refuses to write a thesis that fails any check |
| `tests/test_feed_buildable.py` (rule-based cards) + `pipeline/editorial/excerpt.py` | a rule-based card ranked above a written one in the twenty, or printed as Void's summary: since 2026-12-18 it is an attributed excerpt ("From <Outlet>", one verbatim sentence of 12 to 30 words) or headline only. Stage 2 8f.1 rewrites a head F-1 would hold the edition on, with F-1's own audit |
| `tests/test_truncation_lint.py` | a query cap published as an exact count |
| `tests/test_engine_health.py` + `pipeline/validation/engine_health.py` | the engine's input collapsing unseen, and copy that quotes the engine from memory. Every run writes `build-data/engine.json` (body length by feed class, the share scored on the outlet alone, how far words moved rated outlets). `--floors` runs in `pipeline.yml` AFTER the data commit and fails the run when the direct-feed full-body share drops under 55% (healthy 69-71%; 45-48% on 2026-09-19..23, when ~2,500 direct articles a day fell back to their RSS summary and nothing noticed). Asserts `app/lib/leanBounds.ts` equals `political_lean.py` and `main.py`, and that `/sources` prints measured numbers only from the export |
| `tests/test_phrase_counts_daily.py` | the daily lexicon corpus outgrowing its file, or storing prose. Step 9e writes to `VOID_PHRASE_DB` (its own cache and artifact, never the state DB): full bodies only, 3 per rated outlet per day by URL hash, a phrase counted from its third sighting (Bloom gate), pruned unless it spreads, compact integer storage, and a ceiling that halts rather than prunes to fit |
| `tests/test_pair_test.py` | the pair test's AUC gate (0.75 proceed, 0.65 stop) being wrong arithmetic, or its corpus holding article text |
| `tests/test_onair_show.py` | On Air's script breaking its grammar (C-01..C-17, C-16 a coverage formula, C-17 a fact said twice in one episode: two voices only, the Opinion introduced as Void Opinion and read by the anchor, Void's lines, no quotation marks, no borrowed phrase, the budgets, the shape of a conversation, the desk, the voice shares, grounded attribution, no unattributed law), a template edition that is not grounded by construction, and the score falling off its standard (a featured cue over -26 LUFS, an interlude over -27 or near silent, a bed that does not breathe, a tiled loop, treble over the shelf, a duck attack over 2 dB per 100 ms, a cue that is not calm: bright clock onsets or glare over 3 kHz), each with a planted defect |
| `tests/test_onair_sidecar.py` | an On Air episode whose served sidecars are another day's: the legacy fallback of 2026-09-26 rewrote `latest.mp3` and left the previous day's `latest.chapters.json` beside it, and labelled two edge-tts voices with the Gemini roster. Also R-14 reading a spelled initialism ("N-A-T-O") as an added word, which is what sank that day's radio rundown |
| `tests/test_weekly_audio_served.py` | an MP3 that is not what its own row says it is |
| `tests/test_weekly_killlist.py` | a kill-list term in a committed Weekly issue, caught before deploy rather than by W-10 on the served page (Issues #26 and #23 carried 41 between them, 2026-09-24) |
| `tests/test_history_quote_ledger.py` + `pipeline/history/quote_ledger.py` | a History quotation that diverges from a ledger extract we hold (Srebrenica carried two, 2026-09-24), and **any served quotation not verified against a ledger extract on an event without a published thesis** (CEO 2026-10-03: withdrawn, not labelled). The exporters drop them from `history.json` (excerpts, notable quotes) and from the script export the Hearing renders (a document-voice line; a DOCUMENT whose quotations all go, whole). The audio is not touched: the test lists every episode that still speaks one |
| `tests/test_history_clips.py` (H-12..H-17) + `pipeline/history/verify_clip.py` | an archival recording in a History episode without a rights basis on the allowlist, provenance, a transcript that the free local ASR matches against the ledger extract, the CEO's signature, a spoken credit, or its caps; and designed sound (bed, ambience) within 3 s of a real voice. `# MOOD:` / `# CLIP:` script directives are inert to every other consumer |
| `tests/test_docs_facts.py` | this file's own numbers, against disk |
| `tests/test_workflow_hygiene.py` | a cron on minute 0 or 30, a branch that changes `.github/` auto-merging (the refusal script is executed both ways), a branch name or commit text pasted into a `run:` script, a workflow without `permissions:`, a test file no workflow runs, a pushing workflow without the four pre-commit gates, the pipeline not dispatching its own deploy, an action not pinned to a SHA, a `git add` naming a glob beside other paths (W-10: a pathspec that matches nothing refuses the whole call, which silently dropped Weekly Issue #28 on 2026-10-04) |
| `tests/test_session_start_hook.py` | the session hook printing green over an older failure hidden under newer skipped or cancelled runs |
| `frontend/scripts/verify-responsive.mjs` | content past the viewport, and sticky that does not stick |
| `scripts/verify_production.py` | what the live page actually serves, and that `/command-center`, `/admin`, `/pipeline` are not served at all |
| `scripts/verify_sections.py` | served History (H-01..H-06), Weekly (W-01..W-10, W-10 is the kill list on the page), Paper (P-01..P-04: the front page's twenty, in order, no dash, no retired claim) and Press (PR-01: the feed size it quotes), and Standards (ST-01..ST-05: the page renders, every count equals the series row for its build, no dash or kill-list word, no cut sentence served) |
| `tests/test_prompt_grounding.py` | a production prompt without the grounding sentence, or one that still calls the product `void --x` |
| `tests/test_bias_bins.py` | the lean ladder drifting between its two implementations, or a rung leaving its own baseline. The bins were `<=20, <=35, <=45, <=55, <=65, <=80` until 2026-09-21, which put four of the seven outlet baselines on a bucket's upper EDGE. On the right that lands correctly by luck; on the left the upper edge is the LEAST extreme end, so a `left` outlet (baseline 20) was shown as **Far Left** and a `center-left` outlet (35) as **Left**, while the right-hand rungs were right. The error ran one way. Both sides now bin on the baselines, nearest wins, ties toward the centre |
| `tests/test_robots_compliance.py` | a refusal on robots.txt being read as permission. `_check_robots_txt` returned True for every non-200 and every network error, so a 403, a 503 and a 429 all read as consent on the one file whose job is to say no, and the error ran one way: it never refused a site that had allowed us. Split per RFC 9309 2.3.1 (404/410 and 2xx allow, 401/403 deny, 429/5xx and transport failures deny for the run, after ONE retry because a timeout is noise and 4 of 70 sampled domains failed at the transport). Measured cost: 14.3% of 70 roster domains would be denied, 7% of them an outright 403 |
| `tests/test_wire_attribution.py` | a wire's own copy being tagged the duplicate of a subscriber's. `deduplicator`'s hand-written slug set matched **5 of the 40** outlets the roster marks `"type": "wire"`, missing `dpa-international`, `kyodo-news`, `pti-india`, `tass-english` and 31 others through near-miss slugs, so the origin of a syndicate group was usually picked by publish time and a wire that files late lost to its own subscribers. A `tier == "wire"` branch sat above it and matched zero rows, because `tier` only ever holds independent / international / us_major. The set is derived from the roster now; the gate asserts all 40 are covered and that each one wins its own group |
| `tests/test_apply_feeds.py` | a "dry run" with side effects, and a roster record replaced in silence. `apply_feeds.py --dry-run` printed "data/sources.json untouched" and meant it, while writing both record files UNCONDITIONALLY before reading the flag: two guard tests against an unrelated input overwrote the committed 2026-09-22 record in place, turning 129 applied feed changes into 35 and flattening the review file's two named groups. The flag was checked at the dangerous action rather than at every side effect. A dry run now writes nothing, a real run refuses to replace an existing record (`--label` writes beside it, `--force` replaces it), and the script takes `VOID_ROSTER_DATA` so it can be exercised against a throwaway tree at all, which it could not be before. Also holds a feed whose newest item is over 14 days old, and one from another section of the domain when the roster lists an edition path (it passed 24.kg English's Russian elections feed, last updated in 2021) |
| `tests/test_roster_config.py` | the roster's size going stale in page copy. "1,016 sources" was hand-written in nine files under `frontend/app/` plus the SERVED `manifest.json`, four docs, two pipeline modules and two tests, and the three tiers were literals too (43/373/600) printed as exact counts on `/about` and `/sources`, so adding 48 international outlets would have left the site asserting 373 against a roster of 421. `frontend/config/roster.json` is generated from `data/sources.json` by `scripts/roster/emit_roster_config.py`, which runs inside `add_sources.py --apply`, and is read through `app/lib/rosterConfig.ts` exactly as `feedConfig.ts` reads `feed.json`. The gate asserts the config matches the roster, that the tiers sum to the total, that every key the reader imports exists, and that no component writes a count out again |
| `tests/test_source_roster.py` | the roster disagreeing with itself. **The public-broadcaster class split in two**: PBS, NPR, BBC, CBC and Voice of America carried a real baseline and no `state_affiliated` flag while seven identical peers (SVT, NRK, Tagesschau, RTP, Lusa, SABC, Agencia Brasil) carried it, and nothing in the data distinguished them. The flag costs an article 2 points of movement (8 against 10). Settled by the CEO 2026-09-23 in favour of the majority reading, so the seven are unflagged and 41 outlets whose government alignment IS the editorial signal keep it. The gate names its twelve peers and fails if they are not flagged alike; it deliberately is NOT "no democracy may be flagged", because a captured public broadcaster is a real case. Also: an outlet its own notes call state-owned or a public broadcaster left at `unrated`, which silently drops every article it publishes from the lean aggregate and the spectrum (Deutsche Welle was, while Tagesschau was rated `center`). Asserts the 286 still-unplaced rows are the axis's edge, not a backlog: **no** outlet in a country whose politics runs on this axis may be unplaced |
| `tests/test_bias_defaults_gate.py` + `pipeline/validation/bias_defaults.py` | a bias row that was never measured being drawn as a measurement. The export **degrades, it does not block** (CEO 2026-09-21): a default-tuple row is stamped `lean_unscored`, so it leaves the cluster aggregate, its pin leaves the Deep Dive spectrum and its label reads Unscored. CI asserts the invariant that protects the reader, not a share: against the **committed** export, **no default-tuple row may be unmarked**. A marked row misleads nobody; an unmarked one is read as a measured 50 everywhere. The share and a per-axis breakdown are printed every run, and only a run that measured almost nothing (>60%) fails on the share. A share cap was tried at 10% and removed: run #375 came in at 19.1%, but all 186 of those rows were published the previous day and none of that day's 534 articles was a default, so they were the prior day's damage carried in by 6b's own 36h lookback and clearing itself |
| `tests/test_podcast_feed.py` | a podcast cover that is missing or carries retired text, a channel title outside "Void News: <programme>", an item title that disagrees with the page |
| `tests/test_paper.py` | Paper drifting from the front page, a dash or a retired claim in its source |
| `tests/test_games_content.py` | a dash or kill-list term in any Games bank (not only the puzzle a page was built with), a dated puzzle, and THE FRAME returning: it printed headlines no outlet wrote under four real mastheads |
| `frontend/test/copy-facts.test.mjs` | a stale story count in page copy, and any dash or kill-list word in a frontend string literal or JSX text, **including one spelled as an escape** (`\u2013`, `&mdash;`, `&#8212;`): three rendered dashes shipped past the literal-character check. Also a number glued to the next word: JSX text opening with a space after `{expr}` and holding an entity loses the space when compiled (`/about` served "all 6axes"); write `{" "}` |
| `frontend/test/episode.test.mjs` | the pure core of the audio system: an episode wearing another programme's edition, a play button that loads and does not play, a page that seizes a playing element |
| `frontend/test/labels.test.mjs` | the one lean ladder, and the shape rule calling a story with one empty wing "Balanced"; asserts the word "Flat" is gone |
| `tests/test_bias_bins.py` | the pipeline's lean bins and the frontend's disagreeing on any score 0..100, a baseline outside its own rung, an asymmetric ladder |
| `tests/test_lexicon_derive.py` | a lexicon derivation grading its own homework, and a phrase table growing into a corpus. Phrases derived from outlet labels and validated against outlet labels is a mirror, so the split is by OUTLET, never by article (two articles from one outlet share its vocabulary, so an article split measures memorisation). The gate asserts the sets are disjoint, that a planted RATE difference is recovered and a no-signal corpus yields nothing, and that an outlet's own masthead cannot become a political phrase. It also pins `phrase_counts`: no stored row may exceed 3 words even when a caller hands `persist()` a whole sentence, and the table carries no article id, so rows cannot be re-associated into prose |
| `tests/test_lean_prior_is_not_self_fed.py` | the lean prior being fed by the lean it publishes. `political_lean` blended the Axis 6 EMA into the outlet prior at 0.7/0.3, and `topic_outlet_tracker` builds that EMA from `political_lean`'s own output: no outside evidence entered the cycle, so it could not correct an error, only compound one. Cut 2026-09-22 (it was measured first and was NOT the centre pull: 0.74pt, not 5.45, once unmeasured rows are excluded; it was cut because a learned per-outlet offset is going into the same prior). The gate asserts the parameter is inert at four text lengths, that the scorer names no field of its own output table, and that the tracker does not import the scorer |
| `frontend/test/bench.test.mjs` + `tests/bench_corpus.py` | a Bench pack that overflows its box, a column height that is no longer the count, a source dropped with no `+N` |
| `frontend/test/css-parity.test.mjs` | a class selector nothing in `app/` references (1,168 of 3,109 were dead on 2026-09-21); prints the reverse direction too |
| `frontend/test/css-lint.mjs` + `.stylelintrc.json` | a raw `cubic-bezier(` outside `tokens.css`, a `font-family` off the four semantic tokens, a literal radius without a disable and its reason |
| `frontend/scripts/verify-headless.mjs` | the product in a browser: console and hydration errors, a link to a page the export does not carry, a second `h1` or masthead, a title outside the grammar, a masthead that disagrees with the URL, a control with no name, a dash in chrome, a focus ring that is not there, axe WCAG 2.1 AA; and the journeys (search to a result and into the story, Deep Dive share to the clipboard, theme, drawer, Sigil, shortcuts, banner, the player per route, the Audio hub's play buttons, History's long-view toggle and Listen island, Weekly's Argument loading, the Sources picker and axis dots, the About demo's sliders, an empty feedback submit refused in the page, navigation landing at the top, Paper parity, the podcast feeds and manifest, the brand layer); and the On Air system, one scenario per measured desync (`one-play-button` on all three programmes, `audio-survives-navigation`, `weekly-does-not-seize`, `tab-resume-keeps-its-programme`, `onair-tells-the-truth`, `play-state-cannot-lie`, `no-double-transport`, `onair-panel` at both widths); and the lean display (`bench` at 1440 and 390: seven columns, nothing dropped, the busiest bucket the tallest column, one mark size, circles, a card that names the mark it came from and stays on screen; `lean-label-contrast` measures every label on the feed in both schemes rather than waiting for axe to sample the failing one). `--quick` in CI, the full grid by hand |

Every one of these runs in `auto-merge-claude.yml`. **Four of them also run in `pipeline.yml`, before its data commit** (`test_grounding`, `test_bias_defaults_gate`, `test_feed_buildable`, `test_onair_sidecar`), because that job pushes STRAIGHT TO MAIN and skipped every gate until 2026-09-23. It committed 439,244 characters of publisher prose on 2026-09-22 by checking out main before the grounding fix landed, and the check that forbids exactly that already existed and could not fire. A gate that cannot run on the path that writes is not a gate. Nine of them did not until
2026-09-21, which is the whole reason the line above this table is worth
repeating: a rule nobody can fail is not enforced.

When a factual error reaches production, the fix is not complete until a check
exists that would have caught it. Add the check in the same commit.

### Show, don't tell
Never assert significance. Juxtapose concrete facts so the reader sees the
pattern. Banned: "notable", "significant", "it should be noted",
"interestingly", "crucially".

> **BAD:** "It is worth noting that tensions are rising significantly."
> **GOOD:** "Both countries recalled their ambassadors within 48 hours. Neither
> has done that since 1979."

### Arrive late, leave early
Enter at the last possible moment, exit before the conclusion is spelled out.

> **BAD:** "The Partition of India was a complex historical process that began
> with British colonial rule and eventually led to the creation of two nations."
> **GOOD:** "A lawyer who'd never been to India drew the border in five weeks.
> 15 million crossed it."

### No em dashes
`—` and `–` are banned in all written editorial output: summaries, headlines,
TL;DR, opinion, weekly, history copy, CTAs, frontend microcopy. Rewrite as two
sentences, or use a comma, semicolon, colon or parentheses. Hyphens in compound
words are fine.

**Exception:** audio scripts (`audio_script`, `opinion_audio_script`) keep them
as TTS breath marks.

### Grounding
Every LLM prompt carries: "Every fact MUST appear in the provided articles. Do
not supplement with prior knowledge."

### Freeze (CEO, 2026-12-07 to 2027-03-07)
For 90 days the surface is frozen so the product can be stabilised and its promise rebuilt on verification (strategy Moves 2 and 3).

**Frozen:** new sections or routes (`/standards` is the one approved addition); Games, THE WIRE and Revolt work; audio format and score revisions (On Air, The Argument, History audio); History theses beyond the seven; the lexicon programme beyond the 2026-12 axis pair test; native apps; Instagram automation.

**Allowed:** fixes to anything broken, a broken audio render included; gates and tests; the approved Move 2 and 3 work; hygiene (branches, docs, dead jobs). A change that is not plainly in one list goes to the CEO as a decision. A label ("Live") must stay true while frozen.

### No personalization (LOCKED)
Newspaper principle. Same stories, same order, for everyone. No accounts, no
recommendation algorithms.

### Political lean is the outlet's placement (CEO decision B, 2026-11-04)
The article's words do **not** move political lean. Every article takes its
outlet's placement on the seven-point roster; an outlet with no placement
(`unrated`/`varies`) gives an unscored row that votes on no story's lean. The
other axes (sensationalism, opinion, factual rigor, framing) are still read
from the article's own words, once it reaches 150 words (under that, an
article carries fixed default scores on the other axes). Public copy on `/about`, `/sources`, `/press` and
`/film` says exactly that, and must never again claim the score weighs "both"
or that the words move it (`tests/test_engine_health.py`).

Why: the pair test (same-event article pairs from opposed outlets,
`scripts/roster/pair_test.py`) scored the hand lexicon at AUC 0.443 and the
derived lexicons at 0.34 to 0.59, against 0.75 to proceed and 0.65 to stop.
The words could not tell a left outlet's copy from a right one's better than
chance, so the bounded nudge (10 points rated, 24 unrated, 8 state) was noise
printed as measurement. `_TEXT_DELTA_MAX`, `_CENTER_TEXT_DELTA_MAX` and
`_STATE_TEXT_DELTA_MAX` are 0 in `political_lean.py` and mirrored as 0 in
`app/lib/leanBounds.ts`; `tests/test_lean_prior_is_not_self_fed.py` asserts
left- and right-coded copy leave every outlet on its placement and that an
unrated outlet's article is always unscored. The text score is still computed
and kept in the rationale, because the next lexicon has to be tested against
something. Turning the words back on needs a lexicon that clears the pair test
AND a CEO decision. Do not quote a blend ratio or a text cap anywhere.

---

## Locked decisions (CEO)

Cinematic Press design · 6-axis bias model · Cloudflare stack · static export ·
1,061 sources (3 tiers, 7-point lean) · lean is the outlet's placement (2026-11-04) · no personalization · $0/mo LLM cost ·
1×/day pipeline · **top-20 homepage feed** (moved from 50 on 2026-09-07 — the
one locked decision that has ever changed) · Claude Max CLI for agent work.

---

## Git & dev

### main is production. One branch at a time.

`deploy-cloudflare.yml` serves the site from `main` and nothing else
(`on: push: branches: [main]`, plus `workflow_run` after auto-merge and the
pipeline). So **a commit that is not on main is not live**, however finished it
looks, and a red `main` freezes the whole product.

Two rules follow, and both were learned the expensive way on 2026-09-23, when
the site served two-day-old data while 35 commits waited behind a red
build-check and 279 stale `claude/*` branches sat on the remote:

1. **Finish a branch before starting another.** One live `claude/*` branch at a
   time. A second branch opened while the first is unmerged inherits the
   first's problems (every branch carries main's data, so main's breakage is
   every branch's breakage) and doubles the surface that has to go green.
   Delete the branch once auto-merge has taken it.
2. **A red main is the first thing fixed, before any new work.** Not after the
   current task. The pipeline pushes data straight to main with no build behind
   it, so main can go red without anyone touching code: on 2026-09-22 a run
   committed a feed carrying 14 displayable stories against the 20
   `frontend/config/feed.json` requires, `serverFeed.ts` threw as designed, and
   every branch's build-check failed for a day. `tests/test_feed_buildable.py`
   now refuses that commit at the source, but the rule stands for the next
   thing that gets past a gate.

**Check before assuming a branch shipped:** `git log --oneline -1 origin/main`,
and the live page. Thirty-five commits described as done were not live.

- **Always push to `claude/*` branches.** Auto-merge to main.
- **Always commit AND push after every task.** Never wait to be asked.
- **Sync before push:** `git fetch origin main && git merge origin/main --no-edit`
- Pipeline runtime is **~1.5-2h** (dominated by RSS fetch/scrape), not the
  "25-35 min" some older docs claim. Actions `timeout-minutes: 240`; the scrape
  phase is capped by `SCRAPE_BUDGET_SECONDS` (40 min).
- `pipeline/main.py` ends with `os._exit(0)` deliberately. Reaching that line means every
  stage finished; a lingering Playwright/Chromium child can otherwise block
  interpreter shutdown and skip the commit step (this hung the 09-17 run).
- **The repo carries the site's data.** Each run commits
  `frontend/public/data`, `frontend/build-data`, `frontend/public/audio`.
- **Correctness is judged against the served page.** Add a check to
  `scripts/verify_production.py` when a defect reaches production.

---

## LLM budget: $0/day, all free tier

| Model | Cap | Spends on |
|---|---|---|
| `gemini-3.8-flash` (`GEMINI_FLASH_MODEL`) | **20 requests/DAY** (429 `GenerateRequestsPerDayPerProjectPerModel-FreeTier`, limit 20, 2026-11-03) | daily brief (~2-4) + candidate summaries (~10) ≈ 13/day |
| `gemini-3.5-flash-lite` (`GEMINI_MODEL`) | **no daily cap reached**: the 2026-12-16 pipeline audit counted 16 to 202 lite requests a run (median about 32; 202 on 2026-11-23) and no lite 429; every per-day 429 it found was on flash. The free tier's real lite ceiling is not measured | Stage 2 critique pass, history/weekly support calls, and every flash request that flash refuses (503, 429, and since 2026-11-07 a 504 deadline) |

A Weekly (~15-20 flash requests) and a daily run cannot both run fully on flash in one Pacific day. Since 2026-11-03 a flash request refused for overload (503) or quota (429) is asked once more of flash-lite, and a per-DAY 429 parks flash for the rest of the process (`gemini_client._with_lite_fallback`). Every request has a 180 s deadline.

The 2.5 pair answers 404 to new projects (2026-11-01, the key moved to a new free project after the old one's prepaid billing hit zero and answered 402 from 10-21).

The flash day-cap is the binding constraint on anything new. Claude retired
2026-06-22 (`claude_client.is_available()` hard-returns `False`), Groq deleted
2026-06-24. Rule-based is the only fallback. Op-eds bypass all LLM.

---

## Gotchas that waste a session

**Jobs that still run against the dead Supabase** (all in `.github/workflows/`). Their output is meaningless.
Do NOT "fix" a failure here by reconnecting Supabase:

| Job | Cron | Reality |
|---|---|---|
| `feed-snapshot.yml` | none (unscheduled 2026-09-24) | Committed EMPTY snapshots, then failed daily from 09-21; manual only |
| `db-cleanup.yml` | none (unscheduled rev 85) | Prunes a database nothing reads; manual only |
| `audit-db.yml` | none (unscheduled 2026-09-24) | Audits the dead DB; failed daily from 09-21; manual only |
| `freshness-check.yml` | 15:19 + after each pipeline | Repointed rev 66 — reads `feed.json.builtAt`, no Supabase; since rev 85 also asserts the LIVE `/paper/` edition matches main within 20 min of the data commit |
| `eval.yml` | after each pipeline run | Supabase env; fails on the dead host and reports green. Manual-only is in the `.github` proposals |
| `curate-ship.yml` | manual | Targets `ship_requests`, which lives in D1 now |
| `refresh-brief`, `editorial`, `eval`, `ig-*`, history/revolt loaders | manual | Supabase env, no `VOID_SQLITE_PATH` |

**Comments and docs that lie.** `.env.example` still lists five `SUPABASE_*`
vars and no `VOID_SQLITE_PATH`. `frontend/app/lib/serverFeed.ts` and `archive.ts` headers
describe Supabase reads that are now `readFileSync`. `pipeline/main.py` prints a
"500 MB Free-Plan cap" warning computed from a local file size.
`frontend/app/components/HomeContent.tsx` carries a dead Supabase feed query that can never fire.
`docs/DEPLOYMENT.md` and `docs/PIPELINE-BRAIN.md` both predate the migration.

**`.github/workflows/weekly-digest.yml` restores the state cache and never saves it back.**
The weekly row therefore dies with the container, which is why the back-issue
archive lives in the deploy tree (`build-data/weekly-issues.json`) instead. On
the old Monday 12:00 slot restore-only was a hard requirement, because the
daily pipeline was usually still running and a save would have pushed a pre-run
copy of the state under a newer key. The cron is now **Sunday 18:07**, after the
daily has finished, so that race is gone; restore-only stays because the weekly
adds nothing to the state that anything reads back.

---

## Quick reference

| Working on | Read |
|---|---|
| Frontend, CSS, animation | `docs/DESIGN-SYSTEM.md` |
| Pipeline flow, ranker, bias axes | `docs/PIPELINE-BRAIN.md` ⚠ predates rev 64 restructure |
| Editorial rules (23 validators incl. E-15 hedge-is-not-attribution, one impl, two consumers) | `docs/EDITORIAL-STANDARD.md`, `pipeline/editorial/standard.py` |
| Voice and brand | `docs/VOICE-BRAND.md` |
| Stage 2 (bench → coherence → summarize → merge → critique → validate → order) | `pipeline/editorial/stage2.py` |
| Clustering (5 live phases; 2.5/2.55/2.6 parked, no prod caller; `MERGE_HARD_CEILING=120`) | `pipeline/clustering/story_cluster.py` |
| Bias engine (6 axes, all rule-based, deterministic rationales) | `pipeline/analyzers/`, fixtures in `pipeline/validation/` |
| Run the editorial half offline, no LLM key | `tests/test_editorial_stage.py` + `tests/build_test_db.py` |
| Feed size (one source of truth) | `frontend/config/feed.json` |
| The display window (one definition) | `pipeline/utils/display_window.py` |
| Lean labels, the one ladder, the roster's shape. Seven rungs **on the outlet baselines** (10/20/35/50/65/80/90), nearest wins, a tie goes to the rung nearer the centre. 74% of measured articles sit exactly on a baseline, so the ladder is seven spikes rather than a spread. `leanLabel` and `leanLabelAbbr` both derive from `leanToBucket`, and `tests/test_bias_bins.py` asserts the pipeline agrees on every score 0..100. **The card reads the roster, not a mean**: `leanShape` returns Leans / Split / Balanced / Consensus / thin, every word earned by the evidence for THAT word (Consensus needs centre mass, Leans and Split need wing evidence, and the fall-through states the count rather than calling a one-winged story balanced). `leanShapeColor` is the same rule, so the word and its colour can never disagree, and it uses five flat AA-tuned tokens because a `color-mix` down the ramp is not AA at every step. `leanShareTilt` divides by the **wing** coverage (left + right), never by every analyzed article, and needs `LABEL_MIN_WING_ARTICLES` (5) before it reads anything. **The counts are one vote per OUTLET** (rev 85, CEO): `compute_outlet_lean_histogram` places an outlet at the mean of its measured articles, is re-counted at export from the rows the deepdive files carry, and is what the card, the Bench and the share card all read (`lib/outletVotes.ts` mirrors it for the Bench). **State-affiliated outlets sit on their own rung**, in `lean_state_count` and in no bucket. The card prints its count (`leanShapeCount`, "15 of 22 right"); a thin roster reads "N placed". `leanLabelState` drives no surface | `frontend/app/lib/biasColors.ts` (`leanShape`, `leanShapeLabel`, `leanShapeCount`, `leanShapeColor`, `leanToBucket`), `pipeline/utils/bias_aggregation.py` |
| **The register and the Bench**: the same seven rungs at two sizes. On a card, seven hairline strokes under the Sigil (`RosterStrip`). In the Deep Dive, seven strict columns of circular source marks, so **the height of a column is the count in that bucket** (`Bench`). The mark size is chosen from the data in `lib/bench.ts`: `perRow` is the histogram's resolution, so it is minimised and the mark shrinks first | `frontend/app/components/RosterStrip.tsx`, `Bench.tsx`, `app/lib/bench.ts`, `frontend/test/bench.test.mjs` |
| **The one masthead and footer**: mounted once in `app/layout.tsx`, section read from the pathname, skinned per section via `:root:has(.hist-page)` / `:has(.wk-page)` / `:has(.np-root)` (section palettes live on `:root` while mounted). No section renders its own topbar | `frontend/app/components/NavBar.tsx`, `Footer.tsx`, `styles/components.css` "Section skins" |
| **The audio state machine**: two slots, never one. `dailyBrief` is today's edition and only the daily fetch writes it; `nowPlaying: Episode \| null` is what is in the element and the `<audio>` src comes from it. `play(ep)` toggles what it owns and loads then plays what it does not; `load(ep)` offers and refuses to interrupt. `isPlaying` is written only by element events | `frontend/app/lib/episode.ts`, `app/components/AudioProvider.tsx`, `frontend/test/episode.test.mjs` |
| **One transport, two mounts**: `/onair` is a page whose subject is TODAY'S broadcast whoever owns the element; `OnAirPanel` is chrome whose subject is what is playing. The panel is right-anchored from 1024px (`--onair-pane-w`), a modal sheet below. The pill stands down on `/onair` and while the panel is open | `frontend/app/components/OnAirPanel.tsx`, `OnAirPage.tsx`, `FloatingPlayer.tsx` |
| **Share cards**: one composer draws every card (Sigil, VOID NEWS, section nameplate, content); `og-image.png` is rendered by `node brand/ci/render_og.mjs`, never hand-edited; per-story cards for the latest edition only | `frontend/app/lib/ogCard.tsx`, `app/story/[id]/ogCard.tsx` |
| **Paper** (the printable twenty) | `frontend/app/paper/`, `scripts/verify_sections.py` P-01..P-04, `tests/test_paper.py` |
| Shared kill list (significance + AI slop), one regex for feed, Weekly, Opinion, promos, served pages | `pipeline/utils/prohibited_terms.py` (`find_prohibited`, `strip_significance`) |
| Served-output gates | `scripts/verify_production.py` |
| **On Air**, the conversation: the script (C-01..C-17, the listener's memory, grounding, the template edition), the score standard and the music, voices, the running order | `docs/ON-AIR-CONVERSATION.md`, `pipeline/briefing/{onair_show,onair_score,onair_music,onair_producer}.py`, `tests/test_onair_show.py` |
| On Air, the 2026-09-18 bulletin (`VOID_ONAIR_FORMAT=rundown`): rundown grammar, R-01..R-15 | `docs/ON-AIR-RADIO.md` |
| **Weekly audio** "The Argument" rev 2: three voices (the host is On Air's anchor; two correspondents carry the features and read the columns, the side drawn per week), W-01..W-17, the grounding pass, the dry argument inside a sting and a rest, the weekly score (half-time, the hook at half speed, the sting, D major at the end) | `docs/WEEKLY-AUDIO.md`, `pipeline/briefing/{weekly_script,weekly_music,weekly_producer,weekly_rundown}.py` |
| **History audio**: format, casting, H-01..H-11 | `docs/HISTORY-AUDIO.md`, `docs/HISTORY-SCRIPT-BRIEF.md` |
| **The Hearing**: `/history/[slug]`, a SERVER component. Three client islands (rail, Listen, lightbox). `omitted` appears in the turn and nowhere else | `frontend/app/history/components/Hearing.tsx`, `hearing.ts`, `docs/proposals/HISTORY-PAGE-REVAMP.md` |
| **The Thesis**: the same route once an event's thesis is `published`; the ledger is canonical, the thesis cites it by extract, the page renders the JSON `export_thesis.py` wrote (sidenotes from 1280px, inline `<details>` below, exhibits with provenance first, positions with their adjudication, analyses with their rows, contested claims as tables). Draft theses are exported only with `--include-drafts` and rendered only under `NEXT_PUBLIC_HISTORY_DRAFTS=1`. Register of every event's standing against the bar: `docs/data/history-ledger.csv` (`python3 -m pipeline.history.ledger report`) | `docs/proposals/HISTORY-THESIS-PAGE.md`, `pipeline/history/{ledger,thesis_format,thesis_checks,export_thesis}.py`, `frontend/app/history/components/Thesis.tsx`, `app/styles/history-thesis.css`, `scripts/verify_sections.py` TH-01..TH-05 |
| **House promos** (post-roll under every outro; pool, rules, retrofit) | `data/promos/house.yaml`, `pipeline/briefing/house_promos.py`, `docs/VOICE-BRAND.md` "House Promos" |
| **Podcast feeds** (On Air, The Argument, History) and directory submission | `pipeline/briefing/podcast_feed_generator.py`, `docs/PODCAST-DISTRIBUTION.md`, `/audio` |
| Weekly magazine: running order, the measure, the grid | `frontend/app/weekly/`, `frontend/app/styles/weekly.css` |
| Weekly's pure core (testable with no key) | `pipeline/briefing/weekly_parse.py` |
| Weekly end matter (colophon, week-over-week, day-by-day, corrections, OG card, issue index) | `frontend/app/weekly/components/{Colophon,WeekDelta,WeekRail,Corrections}.tsx`, `app/weekly/ogCard.tsx` |
| What Postgres did that SQLite cannot | `migration/PORT_NOTES.md` (authoritative) |
| Agents, workflows, slash commands | `docs/AGENT-TEAM.md` |
| **Why a thing is the way it is** | `docs/CHANGELOG.md` |
| **What is unfinished** | `docs/OPEN-ITEMS.md` |

---

## Section state

| Section | State |
|---|---|
| **News** (daily feed) | Live. Top 20 cards plus a "More stories" band of up to 10 headline links (ranks 21-30, 2026-10-28), two-stage pipeline, 45-cluster bench. |
| **On Air** (daily) | Live. **Two voices since rev 5, 2026-11-08**: `af_aoede` anchors and `am_puck` (the best of Kokoro's men on a slated audition of all thirteen) is the second anchor; they trade the stories in passages (A leads the lead, B the second, the other anchor takes each story's last passage, no interviewing; since rev 6, 2026-11-09, nothing is said twice in an episode and no story ends on a coverage formula, a disagreement is said only when it is over a fact) and alternate on the desk; a soft groove interlude plays between the stories and the desk music surfaces between its items (rev 5c, a soothing score); then the news bed stops, the Void Opinion entrance plays, and A reads the written Opinion whole over a bed of its own. With one voice on both sides, the firewall is the music and the words (C-14). A score composed per episode to the film studio's standard; A calm pace since 2026-11-08 (voices at 0.88, longer pauses, an eight-story desk; about ten and three quarter minutes). Kokoro only, never edge-tts; a grounded template edition when no model answers; files named by the edition's date. `docs/ON-AIR-CONVERSATION.md`. |
| **The Brief** (TL;DR + Opinion) | Live. One story per paragraph. |
| **Weekly** | Live. **Vol. I, No. 1 published 2026-09-20**, the first issue on the Sunday cadence and the first ever to carry departments. Aug 24-30 is kept as the pilot. |
| **Weekly audio** ("The Argument") | **Not shipping since Issue 33** (2026-11-08). Issue 32 is the last published recording (15:14, three Kokoro voices, rev 2: `af_aoede` hosts, `am_puck` and `bf_emma` carry the features and read the columns). From Issue 33 the Sunday run (`weekly-digest.yml`) has Gemini write the script in one call, and Issues 33 to 39 all shipped without audio; in the five runs examined (Issues 33 to 37) the script failed the W-03/W-07/W-09/W-13/W-15/W-16 validators, so the issue shipped without audio and nothing retried; the job still reports success. The quota was not the cause (15 to 18 flash calls a run). Whether to keep it paused through the freeze or add a retry is a CEO decision (2026-12-07). The committed-script render path (`render_weekly_audio --week`) still works. `/audio` lists only issues that carry audio, so the page stays true. |
| **History** | Live, 78 events, static JSON since rev 69. Landing prerendered with an `<h1>` and every card (2026-09-21); era, region and thread browse routes linked and in the sitemap; native scroll, no wheel hijack. 149 time-bound claims dated or dropped 2026-09-21 (`docs/audits/HISTORY-DATA-2026-09-21.md`). **Seven published theses** (Srebrenica 2026-09-24; Partition, Cambodian genocide, Scramble for Africa, 1918 influenza, Armenian genocide, Haitian Revolution 2026-09-25), each after an independent Stage 5 audit in two passes, stamped in the front matter; the other 71 events render the Hearing. `armenocide.de` is the one host allowed as an http source link (`tests/test_insecure_origins.py`). |
| **History audio** | **78/78 scripts written, 78/78 rendered, 74 served**, each carrying a house promo under its outro. Four are marked `audio_withdrawn` in `history-audio.json` (Cuban Revolution, Peloponnesian War, the Crusades, the Holocaust): their MP3s answer 404 and the podcast feed leaves them out. Register: `docs/data/history-episodes.csv`, regenerate with `python3 pipeline/history/episode_report.py`. |
| **Revolt** | 301-hidden, serves MOCK data. Cannot be un-hidden until it reads static JSON. |
| **Ship / Feedback** | Live on the Worker + D1. |
| **Podcast feeds** | Generated: `podcast-world.xml`, `podcast-weekly.xml`, `podcast-history.xml` (74, without the four withdrawn). Linked from `/audio` (the section that holds every programme and its play buttons) and `layout.tsx`. **Not yet submitted** to Apple or Spotify. Three covers rendered 2026-09-21 from the house lockup (`podcast-cover-{world,weekly,history}.jpg`); `tests/test_podcast_feed.py` gates them. |
| **House promos** | Live. 24 promos, `af_kore` at speed 0.86 over `radio_promo_bed.wav`. **All 78 History episodes stitched 2026-09-21**; On Air and Weekly pick one up on their next render. |
| **Standards** | **Live 2026-12-07** at `/standards`: how Void checks itself, rebuilt with every edition from the rigor record (what is checked and what is not, the latest edition's tested share per product, cuts by reason, corrections, the failed pair test). The public promise on `/press`, `/about`, site meta and share cards leads with the shared edition and scopes the check to figures of two digits or more and quotations of four words or more (`tests/test_engine_health.py` §4c). |
| **Paper** | **Live 2026-09-21** as the printable twenty: the same 20 stories as the front page, in the same order, read from `build-data/feed.json`, every headline a link to its Deep Dive, print stylesheet, no classifieds, no datelines, no edition route. Gated by P-01..P-04. |
| **Games** | Live 2026-10-02 (CEO decision 7a). UNDERTOW (29 UNDERTOW puzzles, one per UTC day in a fixed order that repeats, said on the page; `app/games/daily.ts`) and VOID RUN. THE FRAME withdrawn (it printed headlines no outlet wrote under real mastheads) and THE WIRE still "coming soon": both 302 to `/games/`. Gated by G-01..G-03 and the headless `games-*` scenarios. |

---

## Kill switches

| Feature | Gate |
|---|---|
| Gemini bias reasoning | `DISABLE_GEMINI_REASONING=1` (`.github/workflows/pipeline.yml`) |
| Editorial triage | `DISABLE_EDITORIAL_TRIAGE=1` (same file) |
| All audio | `DISABLE_AUDIO` + `NEXT_PUBLIC_DISABLE_AUDIO` — flip together |
| On Air format | `VOID_ONAIR_FORMAT=conversation` (default) / `rundown` (the bulletin) / `legacy` (edge-tts); `VOID_RADIO_FORMAT=0` → legacy |
| Weekly audio format | `VOID_WEEKLY_AUDIO_FORMAT=0` |
| TTS engine | `VOID_TTS_ENGINE=edge` → edge-tts fallback |
| Export scope | `VOID_EXPORT_ONLY=feed\|brief\|weekly\|archive\|methodology\|history` |
| Daily phrase recording (step 9e) | `PHRASE_RECORDING_PAUSED=1`: records and prunes nothing, engine health reads it as paused, not halted (default off; the CEO decision on the 16M-row ceiling, 2026-12-16) |
| Claude API | Retired at source; no env var can re-enable a paid call |

---

## Brand

**Void** is the parent brand. **Void News** (this app) is a product; **Void
Vision** is a coming sibling. Everything else is a SECTION of Void News, in
title case with plain names: The Brief (tag "TL;DR"), Audio, History, Weekly,
Paper, Sources, Deep Dive, Opinion, Ship, Games, Revolt. **Audio** (2026-09-21)
is the section that holds the three programmes; On Air is the daily
programme's page inside it, The Argument plays from Weekly and from Audio,
History audio from the event page and from Audio. `/listen` 301s to `/audio`.

**The one-line rule for every surface (CEO, 2026-09-21): `VOID NEWS` is the
only word that gets a lockup; a section gets a nameplate in its accent; a
programme (On Air, The Argument, History audio) gets a title.** There is no
VOID HISTORY or VOID WEEKLY lockup on the site, the cards or the podcast
covers; the masthead reads VOID NEWS · History. **One spoken exception (CEO
2026-11-07, On Air rev 5; extended to the Weekly's The Argument by the CEO
2026-11-08): the Opinion segment of both audio programmes is introduced and
titled "Void Opinion"** ("This is Void Opinion." in the script, `Void
Opinion` as the audio chapter title). It is a programme segment's spoken
title, not a lockup and not a section name: the section stays Opinion and
the page copy is unchanged until the CEO says otherwise. Do not "fix" it
back to "Opinion". Podcast channels are all
"Void News: <programme>". Page titles are `Page | Void News` for a landing
and `Page | Section | Void News` for a leaf (`sectionTitle()` in
`lib/siteMeta.ts`). Themes stay: History keeps its archival paper and umber,
Weekly its magazine red; a section overrides at most an accent ramp, its
paper, its card surface and its grain. The browser wears the section too,
quietly: the status bar is the section's paper (never its accent), the
scrollbar and the selection take its accent, the nameplate draws its rule in,
a long read carries a brass reading rule under the masthead, the wordmark's
beam rocks while audio plays, and a Deep Dive or a History event prints as a
sheet with its own address. All of it is `app/styles/brand.css` plus one
attribute, and every touch is asserted by the headless sweep.

Internal identifiers were deliberately NOT renamed in the 2026-08-03 rebrand:
routes (`/weekly`, `/history`), `.void--news` classes, `void-news-*` storage
keys, `com.void.news` appId, the `/void--news` BASE_PATH default. Leave them.

---

## Layout

```
pipeline/
  fetchers/ analyzers/ clustering/ categorizer/ ranker/ validation/ memory/
  summarizer/   gemini_client (sole LLM), cluster_summarizer
  editorial/    standard.py, stage2.py, same_event.py
  briefing/     daily brief, radio_*, weekly_*, audio, podcast feed
  history/      export_history, casting, script_format, *_producer, episode_report
  utils/        supabase_client (the switch), pgrest_sqlite (the shim)
  main.py  export_static.py  rerank.py
frontend/
  app/          components/ history/ weekly/ story/[id]/ lib/ styles/ games/
  build-data/   build-time JSON the server components read
  public/data/  emitted static JSON, committed each run
  public/audio/ MP3s on the CDN, committed each run
worker/         Cloudflare Worker + D1 — the ONLY live database
migration/      PORT_NOTES.md is authoritative
data/           sources.json · history/events (78) · history/scripts (78)
tests/          editorial stage, weekly, radio, history script + audio, gates
docs/           CHANGELOG.md · OPEN-ITEMS.md · 45 reference docs
```
