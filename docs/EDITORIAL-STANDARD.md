# The Void News editorial standard

Every rule Void News enforces on generated text was, until now, written as a
negative: a regex added the day a specific defect reached the front page. There
was no statement of what a publishable story looks like, so nothing could say
whether a story was good, only that it had not yet failed a known test.

This document is that positive statement. Each rule has a stable ID and exactly
one implementation, `pipeline/editorial/standard.py`, with two consumers:

* the **pipeline**, before a summary is stored (Block 2: regenerate once on a
  failure, drop the candidate on a second), and
* the **served-output gate**, `scripts/verify_production.py`, against the HTML
  production actually serves.

One definition, two consumers. A defect that reaches a reader is reported by
the ID that should have caught it, which is also how the run log names it.

## Status

`S-*`, `F-*` and the `E-*` rules marked ENFORCED are live in the gate today.
The `E-*` rules marked ADVISORY are implemented and run, but print without
failing the build, pending CEO review of this document; `--strict` promotes
them. `L-*` rules need the model in the loop and are wired in Block 2.

## What a publishable story is

### Structural

| ID | Rule | Status | Derivation |
|---|---|---|---|
| S-01 | The card links to `/story/<uuid>/`, one anchor per card | ENFORCED | A `/?story=` link loads the homepage, is not indexable and is not a share target. Shipped on the last two to four cards of six consecutive editions. |
| S-02 | The summary runs to at least 300 characters | ENFORCED | Two satire or opinion columns that shipped as news ("Edward Williams States American Democracy Has Been Killed", "Israel Wants Rods From God") were each two sentences. On the 08-25 feed the only sub-300 summary was 286 characters and the next shortest was 1,037. |
| S-03 | The summary ends in terminal punctuation | ENFORCED | A truncated summary means the generator was cut off; the rest of the card cannot be trusted either. |
| S-04 | Quotation marks are balanced | ENFORCED | An orphan quote mark changes who said what. |
| S-05 | No doubled capitalized word (`TheThe`) | ENFORCED | Concatenation artifact from the summarizer's sentence joining. |
| S-06 | No broken spacing in abbreviations or decimals (`U. S.`, `3. 5`) | ENFORCED | A sitewide corruption shipped this way once. |
| S-07 | The indefinite article agrees with the SOUND of the next word | ENFORCED | "an Ukrainian plot" and "an Ukrainian contact" shipped on 09-10, third report of the shape. The article follows sound, not spelling, so no rule over vowel letters can decide it: "an umbrella" is right and "an Ukrainian" is wrong and both start with u. Implemented as two explicit word lists, the /juː/ and /w/ onsets on one side and the silent h on the other. Over the archive it fires 22 times, 15 on "an Ukrainian" and 7 on "an unanimous", with no false positives. **Letter-named acronyms are deliberately not judged**: telling "an FBI agent" from "a NATO ally" needs a pronunciation dictionary, and an onset-letter rule flagged "a NATO ally" 9 times, "a FIFA spokesperson" twice and "a MAGA incumbent", all correct, catching nothing real. |

### Editorial

| ID | Rule | Status | Derivation |
|---|---|---|---|
| E-01 | The first sentence states the event, not a reaction to it | L-01 | A card that opens on the reaction makes the reader hunt for what happened. |
| E-02 | Quotations are verbatim; pronouns inside quotation marks are never altered | L-02 | See E-03. |
| E-03 | No first-person pronoun outside quotation marks | ENFORCED | Void speaks in the third person. |
| E-04 | No sentence begins with a lowercase subordinating conjunction | ENFORCED | An orphan clause is the tail of a sentence whose head was dropped. |
| E-05 | No reputational or criminal claim about a named individual without attribution | ENFORCED | Deterministic, and the pipeline drops the sentence rather than shipping it. |
| E-06 | A summary that criticises a named living person carries that person's response, or records that none was given | L-06 | The 09-06 Mamdani card quoted three critics and no response. This is the ordinary journalistic rule and the model can check it against the article set. |
| E-07 | No contested terminology outside quotation marks where a neutral construction exists and the sentence carries no attribution | ADVISORY | The 09-06 feed put "funded by the Iranian terror regime" and "the 9/11 Islamic terror attacks" in Void's own voice, unquoted and unattributed. The rule is symmetric: it neutralises loaded phrasing from either direction. |
| E-08 | No unattributed passive evaluation ("is described as", "is seen as") | ADVISORY | Passive voice that smuggles a judgement in without an author. |
| E-09 | Sentences asserting absence of information are not the substance of the card | ADVISORY | The 09-06 Bolivia card carried two facts in eight sentences; five said some version of "details have not been released". Threshold: three or more absence sentences, or a quarter of a card of six or more sentences. Across six runs no other displayed card exceeded one. |
| E-10 | A location named in the headline is not contradicted by the summary | L-07 | "Malvinas Islands" led a story headlined "Falkland Islands". A regex cannot tell a place from any other capitalised opener: the first draft flagged "Mudslides Kill Dozens". |
| E-11 | No second-person pronoun outside quotation marks | ADVISORY | "Vance also told El-Sayed to keep their wife's name the hell out of your mouth" shipped: the scrubber rewrote `my` and had no rule for `your`, so Void addressed the reader. |
| E-12 | No sentence shares zero vocabulary with the rest of the summary | ADVISORY | The 09-10 Colombia gun-permit card carried "The judge ruled the images could be harmful to minors" between a Rubio quote and a request for comment. Recurring: a Hayward City Council seat on 08-21, Saddam-era Iraq on 08-18. **The obvious rule was measured and rejected**: flagging a sentence whose NAMED ENTITIES appear nowhere else misses this sentence entirely (it has none) and fires 2,844 times over 1,375 archived summaries. Shared vocabulary fires 205 times, 0.15 per summary, and catches it. ADVISORY because roughly half its hits are on-topic sentences worded in isolation ("A minute's silence was observed throughout the country"), and grounding each sentence against the articles does not separate them: the Colombia sentence scores 0.60 grounded because `judge`, `ruled` and `harmful` each appear somewhere across fourteen articles. The enforcing check is L-08, which reads meaning rather than words. |
| E-13 | Every multi-digit number in the card appears in its source articles | ENFORCED, **GROUNDED** | A live card headlined "Suicide Attack Kills 31 at Pakistan Mosque". Across its 22 source articles there were 23 mentions of 16, two of 21 and **none of 31**, and the summary itself said "Other reports state at least 21 people died" a sentence later: it knew the sources disagreed and asserted a third number anyway. Nothing caught it and nothing could have, because every other rule here reads the card alone. Deliberately narrow: two digits or more, so "five officers" and ordinary prose are out of scope; separators stripped, so a reformatted 1,200 still matches. **Rev 85:** decimals are seen ("8.3%" used to read as the ignored digits 8 and 3), and a number is checked against the NAME it is attached to: on 2026-10-01 the Iraq card put 4,419 U.S. deaths on Operation Inherent Resolve ("during the operation", resolved to the name it refers back to) while every source sentence carrying 4,419 named the 23 years from 2003. A number the sources put beside a different name with the same first word fails. |
| E-14 | Every quotation of four words or more is verbatim in its source articles | ENFORCED, **GROUNDED** | L-02 has said "every quotation is verbatim, pronouns included" since this standard was written, but only an LLM ever judged it and the critique pass is capped at 20 flash requests a day. A quotation is the one thing a reader is entitled to read as literal. Four words or more, so scare quotes and quoted titles are out; case, whitespace and curly apostrophes folded, because the summarizer rewrites all three; an elided quote is checked around the ellipsis, which no source contains. L-02 still judges what a regex cannot: pronouns, tense, and whether the speaker is the one being quoted. **Rev 85:** verbatim includes the punctuation between the words. The Hegseth card turned a source's ellipsis into a full stop ("the 'woke department'. No longer work here"); the words were all there and E-14 passed. A junction inside a quoted segment that carries a mark must carry the same mark in a source; the card's own ellipsis is the one legitimate cut mark, and a segment's closing mark is typography. |
| E-15 | A hedge is not an attribution: "reportedly", "allegedly" and "is said to" carrying a reputational claim | ADVISORY | E-05 used to accept "reportedly" as naming a source. It names no one. A sentence that says something reputational about a person with only a hedge behind it is flagged so the card either names who reports it or loses the sentence. Advisory first (2026-09-21); hard once a run has shown how often it fires. **Rev 85:** BLOCKING in the derived products (TL;DR, Opinion, On Air), where the sentence is cut; still advisory on cards. |
| E-16 | No sentence opens by changing the subject ("Separately,", "In other news,", "Meanwhile, in", "Elsewhere,", "In a separate development") | ENFORCED | The Putin card of 2026-10-01 carried "Separately, two sold-out concerts by Kanye West ..."; the pensions card ended "Separately, an incident at an RAF base ...". The cluster had let unrelated stories in and the summarizer joined them faithfully. At write time the sentence is cut, with the sentences after it until one names something the card named before the shift. |
| E-17 | A sourced number shares at least one word with a source sentence that carries it | ADVISORY, **GROUNDED** | The looser half of E-13's attachment check. Advisory because "Attack Kills 16" against "recovered 16 bodies" shares no word and is right. |
| E-18 | No count that goes stale ("there are currently 841 ...") | ADVISORY | CLAUDE.md Rule 1: a number that changes with time is a future error, and a card is a permanent /story/ page. The fix is a dated formulation. |
| E-19 | An ordinal (second to tenth, in words or digits) in the headline appears in its source articles | ADVISORY, **GROUNDED** | The 2026-11-24 card "Trump Hosts Third Meme Coin Gala": the summary never said third, and E-13 reads digits only, so nothing checked it. Headline only; "first" is out ("First Lady", "for the first time"). The index records `ordinals` from 2026-11-25; a record without the key cannot confirm and the rule is silent. Advisory until real editions show how often it fires: "second" is also a noun and a verb. |
| E-20 | The first sentence does not point back at a sentence that is not there: it does not open on a connective ("However"), a pronoun or demonstrative ("It", "This", "His"), or "The" plus a lowercase noun phrase none of whose stems is in the headline | ADVISORY, **repair trigger** | 2026-12-16: four of the twenty opened mid-thought ("The security push follows the death of..." under "Hochul Announces New Subway Safety Investments"; "The incident follows statements from..." under an Iran tanker strike), and On Air read them aloud; 12-15 had "This legal limitation directly governs 382 of the 548 condemned inmates." A cut removes sentence 1 most often, because it carries the numbers. Not on "The X of ..." or "The X in ..." (the phrase names its referent: "The board of trustees of the World Economic Forum voted"), a capitalised appositive ("The medical humanitarian organization Doctors Without Borders"), "This week", or a lede that opens on a quotation. Over the 620 cards printed in the twenty from 2026-11-16 to 12-16 it fires on 12; about three are a synonym of the headline that no stem list can see ("The blast" under "Detonation", "The proposed agreement" under "Accord"), which is why it never holds a card. After any cut (Stage 2 8d.3, the export's cut-and-publish) `derived_grounding.repair_lede` prepends consensus point 1 when that point shares two headline stems, and changes nothing otherwise; the card is re-validated and the lede dropped if it adds an enforced finding. On Air's template desk reads the repaired lede. |

**Where the index is built (rev 85).** It used to be built by the export,
after `main.py` step 10 had cut every body to 300 characters, so the median
indexed article was 496 characters and an audit against it false-flagged 48
numbers and 6 quotations across one top 20. Stage 2 now writes it at 8f from
the bodies the cards were reviewed against, and the export keeps it. Format 3
adds decimals, (number, word or name) pairs per source sentence for the
attachment check, and punctuated junctions for E-14, each a Bloom filter. At
write time (8d.3) E-13 and E-14 now actually run, for cards summarized in
that run, and a failing sentence is CUT before any regeneration is
considered. A card cached from an earlier day was written from bodies since
truncated, so it is not judged on absence.

**The derived products (rev 85).** The TL;DR, the Opinion and the On Air
script are written after every card check, and nothing read them.
`pipeline/editorial/derived_grounding.py` maps each paragraph to its story and
cuts a sentence carrying a number (spoken numbers read as values), quotation,
multi-word name, weekday, date or interval its story's text does not carry; a
total that is not the sum of its stated parts; reported speech that lifts a
quotation and ends on words it never said; a hedge as attribution (E-15). One
story per paragraph: a sentence about another story moves to that story's
paragraph, or is cut when it has one. Gate: `tests/test_brief_grounding.py`.

**The grounded scope.** E-13 and E-14 are the first rules here that read the
card against the text it was written from rather than against itself. Both
**skip rather than accuse** when no source text is present: a rule that cannot
see the evidence must not claim the card is wrong.

That made persistence a prerequisite. `articles.full_text` lives in the
gitignored state database and `deepdive/<id>.json` keeps only an RSS snippet,
so neither rule could be run after the fact, and the 2026-09-20 audit left two
findings unresolved for exactly that reason. `pipeline/editorial/grounding.py`
writes the evidence to `build-data/grounding/` at export time. Each record is
capped per article and says so: a silent cap would make absence read as
fabrication, which is the same defect the Weekly shipped by publishing
`.limit(500)` as an exact count.

**What persists is an index, not the articles (2026-09-22).** The first version
of that record kept up to 24,000 characters of each source article, and the
repo commits `build-data/`, so the committed tree held 519,041 characters of
publisher prose in a public repository's permanent history, against the
top-priority control in `docs/IP-COMPLIANCE.md`. The protection was pointing
the wrong way: the throwaway state database truncates `full_text` to 300
characters at `main.py` step 10, and the permanent public repo did not.

Deleting the record was not an option, because an audit with no evidence is not
an audit. So a record now carries only what the two rules ask for: the SET of
multi-digit numbers, for E-13, and a Bloom filter of the sources' overlapping
4-word shingles, for E-14. A Bloom filter answers membership and cannot be
inverted to recover text.

The trade is a false-positive rate, and its direction is the reason it is
acceptable. A Bloom filter never reports absent-when-present, so E-14 can never
gain a false accusation from the index. It can report present-when-absent,
which would let a fabricated quotation through, so the rate is set to 0.001 per
shingle and a quotation is cleared only when EVERY one of its consecutive
shingles is present: for a quote of k shingles the error compounds to
0.001 ** k, about 1e-12 for a ten-word quote. The shortest span E-14 inspects
is four words, which is one shingle, and carries the bare 0.001.

E-13 and E-14 remain **one** implementation with two evidence backings, behind
`standard._evidence`: the source text at write time, a `grounding.Verifier` at
audit time. Two rules, one per backing, would be two rules that drift.
`tests/test_grounding.py` asserts they reach the same verdict on the same card,
that no record carries a sentence, and that no record in the committed tree is
still a format-1 prose record. The 35 records committed on 2026-09-21 were
converted in place by `scripts/migrate_grounding_index.py`, which builds each
index from that record's own prose and then drops it: 519,041 characters of
article text out, zero lost answers (501 of 501 numbers and 5,826 of 5,826
within-article 8-word spans still verify; 700 of 700 shuffled spans still
rejected). Prose committed before that conversion is still in git history;
removing it is a history rewrite and a separate decision.

**The kill list on cards (2026-12-16).** It was enforced on the Weekly and
never on a card. After the grounded cut, Stage 2 cuts a summary sentence that
carries a `prohibited_terms.find_prohibited` term (significance and AI slop)
in Void's own voice, logs it with the other cuts (reason class `kill list`),
and then runs E-20's lede repair. Never the wider `PROHIBITED_TERMS`, which
holds words sources use ("crackdown", "historic"). Not cut: a term inside a
quotation, a sentence of reported speech, the navigate family with a concrete
object, and a card the cut would empty. Measured on the 620 cards printed in
the twenty, 2026-11-16 to 12-16: the bare finder hit 11 sentences, 7 of them
"navigate" used literally ("Three oil tankers struck naval mines while
attempting to navigate out of the Strait of Hormuz"); with those exemptions
it cuts 3 ("The exchange underscores strained relations ...", and two "paves
the way").

### Feed level

| ID | Rule | Status | Derivation |
|---|---|---|---|
| F-01 | Exactly one story carries the Top story badge | ENFORCED | Two lead cards rendered once; zero is equally wrong and was previously accepted. |
| F-02 | No two headlines share four or more content-word stems | ENFORCED | The same story shipped twice under two headlines repeatedly. |
| F-03 | The card label, the Sigil and the Deep Dive agree on the lean | ENFORCED (extremes) | The extremes are checked today; three-way agreement is Block 4. |
| F-04 | The header count equals the cards rendered, and both equal the configured feed size | ENFORCED | A page that renders 12 of 20 and says "12 stories loaded" used to pass. |
| F-05 | The wordmark appears once in the header and once in the footer | ENFORCED | It doubled once. |

### Rules that need the model

These cannot be settled by regex. They run in the Block 2 critique pass, one
batched flash-lite request per group of candidates, with the article set in the
prompt.

These rules come in two kinds, and the difference decides how each is judged.

**Grounded** rules ask whether the card matches its sources, so they need
article corroboration and are reported only when the articles prove the break.

| ID | Rule |
|---|---|
| L-02 | Every quotation appears verbatim in a source article, pronouns included (E-02). Headline quotation marks count, and are the most visible quotes on the page |
| L-05 | The card does not contradict itself, and every age, title and number is sourced. The HEADLINE counts as part of the card: if it says a person defended or rejected something, the summary must not report the opposite |
| L-06 | Criticism of a named living person carries their response or notes its absence (E-06) |

**Editorial** rules are judgments about the card itself, made from the headline
and summary alone. No article can prove that a card is a beauty roundup rather
than news, so demanding corroboration for these does not make them strict, it
silences them.

That is not hypothetical. Until 2026-09-09 the critique prompt carried a single
instruction, "report a rule ONLY when the source articles prove the break", over
all seven rules. On the first production feed after the restructure it returned
2 findings across 35 cards, and two cards shipped that L-03 and L-04 describe
exactly: a grooming-advice roundup fusing Anna Camp's haircut, Phoebe Bridgers'
leg hair, two cosmetic-clinic quotes, Trump's hair colour and Alec Baldwin's
salon visit at rank 17, and a card fusing Pakistani gold prices with Spain's
central-bank gold repatriation at rank 19.

| ID | Rule |
|---|---|
| L-01 | The first sentence states the event, not a reaction (E-01) |
| L-03 | The card describes one event. A development and its direct consequence are one event; a second story that merely shares a word with the first is not |
| L-04 | The card is news: something happened, to someone, somewhere. Not a roundup of loosely related items, a lifestyle or celebrity-appearance piece, grooming or product advice, a listicle, opinion presented as reporting, satire or commerce |
| L-07 | The summary does not contradict a location named in the headline (E-10) |
| L-08 | Every sentence belongs to this story, judged against the articles. GROUNDED: a sentence whose subject matter appears in none of the source articles is named. Distinct from L-03, which is about a card that changes subject; L-08 is about one foreign sentence inside an otherwise sound card (E-12) |

L-02 gained its headline clause the same day, for the same reason. Rank 16 was
headlined `Amazon Cargo Jet Pilot Reportedly Told Wife "Career Over" After
Miami Crash`. The source says he told her "My career is over". The substance
survived the clipping, but the quotation marks assert that those two words were
spoken, and they were not. A deterministic version of this check is possible
and is the better home for it, since the pipeline holds the article text at
summarization time: it needs the source corpus threaded into
validate_candidate, which today receives only the title, summary and href.

L-05 gained its headline clause on 2026-09-09. The card at rank 18 was
headlined "Ted Cruz Defends Trump's 9/11 Claims" and its summary read "Cruz
responded that he had every doubt that what he's conveying there is what he
experienced." Every source article had Cruz defending Trump; the summary
reversed a sitting senator's stated position by one word, and contradicted its
own headline doing it. The critique pass read that card and reported nothing.

A deterministic version of L-03 was tried and rejected. Splitting a headline on
a semicolon and asking whether the two halves share a subject flags both of the
cards above, but run across all 96 semicolon headlines in the archive it flags
84 of them, because "development; consequence" is ordinary headline grammar:
"Minneapolis Shooting Leaves Two Dead, Three Officers Injured; Gunman
Identified" is one story, so is "Nepal Flood Death Toll Rises to 1,127;
Thousands Still Missing". As an enforced rule it would have dropped most of the
feed. L-03 stays a model judgment because the question it asks is a semantic
one.

## Thresholds, and where they come from

| Constant | Value | Derivation |
|---|---|---|
| Minimum summary length | 300 characters | The largest value that clears every real story by a wide margin while catching the two-sentence satire columns. |
| Duplicate headline overlap | 4 shared stems | Below this, unrelated stories collide. |
| Absence-sentence limits | 3 sentences, or 25 percent of 6 or more | Isolates the Bolivia card (5 of 8) from every other card in six runs (maximum 1). |
| Lean label suppression | fewer than 10 scored articles | At a within-cluster standard deviation of 12.5, ten articles hold the standard error under 4, which is under half a 7-band width. |
| Feed size | `frontend/config/feed.json` | One source of truth for the pipeline, the frontend, the gate and CI. |

## Instrumentation

Block 2 records a per-run block on `pipeline_runs.llm_metrics` under
`editorial`: candidates, passed, pass rate, failures by ID, regenerated,
dropped. The run log prints one line, so a quality regression shows up before a
reader finds it:

```
Editorial: 33/35 candidates clean (94.3%) | 2 regenerated, 0 dropped | worst: E-03 x2, S-02 x1
```

## Related

* `pipeline/editorial/standard.py`: the implementation, stdlib only.
* `scripts/verify_production.py`: the served-output consumer.
* `tests/test_editorial_standard.py`: one planted defect per ID.
* `docs/VOICE-BRAND.md`: the prose statement of voice these rules serve.
* `docs/proposals/EDITORIAL-VOICE-2026-09.md`: open proposals (Block 5).
