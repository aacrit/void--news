# History quotations: register and ratchet, 2026-12-17

CEO decision 2026-12-17: "Report, then ratchet." Nothing is removed from a page or an episode by this change. The register lists every quotation; the ratchet stops either unverified class from growing.

- Register (one row per quotation): `docs/data/history-quotes.csv`
- Baseline (the ratchet): `docs/data/history-quotes-baseline.json`
- Regenerate: `python3 -m pipeline.history.quote_ledger report` (add `--lower-baseline` after a shrink; it refuses to add an id)
- Gate: `tests/test_history_quote_ledger.py`, ratchet section

## What counts

A quotation is VERIFIED when its words occur, in order, in a stored extract for its event (`data/history/evidence/<slug>/extracts/*.txt`), with the matching `pipeline/history/quote_ledger.py` already uses for excerpts and notable quotes. The register names the extract file.

- **Perspective narrative**: every span between two straight double quotation marks in a perspective's `narrative`. Single quotation marks in the narratives are nested quotations or nicknames (11 spans), so they are not counted on their own. A one-word scare-quoted term is registered too, because telling a term from a quotation is a reading, not a rule; its word count is a column, so the four-word scope the public promise uses can be filtered.
- **Audio script line**: every document-voice line (speaker other than the narrator) in `data/history/scripts/<slug>.txt`. The audio is read as speaking its current script; `tests/test_history_audio.py` is what holds the two together.

## Measured totals

The 2026-12-16 audit's figures were not reused; these are measured with the code above.

| Class | Count |
|---|---:|
| Double-quoted spans in perspective narratives, 78 events | 1,039 |
| of which verified against a held extract | 92 |
| of which in no held extract (ratcheted) | 947 |
| of those, four words or more | 430 |
| of those, on the 71 events without a published thesis | 887 |
| of those, on events that hold a ledger | 269 |
| Document-voice lines in episode scripts | 588 |
| of which verified | 139 |
| withdrawn from the page and still spoken by a served episode | 428 in 64 episodes |
| withdrawn from the page, episode audio already withdrawn (404) | 21 in 4 episodes |
| ratcheted (both of the above) | 449 in 68 episodes |

The audit's "449 lines in 68 episodes" reproduces exactly. Its "502 narrative quotations" does not: by this definition there are 947 unverified spans, 430 of them four words or more; no threshold measured here gives 502 (one word: 947, two: 781, three: 545, four: 430, five: 358). Of the 449 spoken lines, 21 belong to the four episodes whose audio is already withdrawn (Cuban Revolution, Peloponnesian War, the Crusades, the Holocaust), so a listener can hear 428.

Published theses: their narratives carry 60 of the 947 unverified spans. The thesis checks (T-01..T-22) cover the thesis prose, not the perspective narratives, so those spans are registered and ratcheted like any other. Their script lines are all verified (94 of 94).

## The ratchet

`tests/test_history_quote_ledger.py` fails when an unverified narrative quotation appears whose id the baseline does not carry, when a withdrawn line is spoken that the baseline does not carry (or once more than it does), or when either class total rises above its baseline. An id is a hash of the event, the place (narrative or script) and the quotation's normalised words, so reordering a narrative or retouching punctuation does not trip it. A shrink passes with a note naming the command that lowers the baseline. Planted fixtures cover both directions twice: on synthetic sets, and end to end on a copy of a real event and script.

## Per event

| Event | Thesis | Ledger | Narrative quotations | Verified | Unverified | Unverified, 4+ words | Script quote lines | Verified | Withdrawn, still spoken | Withdrawn, audio withdrawn |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| alexanders-conquests |  |  | 8 | 0 | 8 | 2 | 6 | 0 | 6 | 0 |
| algerian-war |  |  | 0 | 0 | 0 | 0 | 9 | 0 | 9 | 0 |
| angkor-khmer-empire |  |  | 13 | 0 | 13 | 4 | 7 | 0 | 7 | 0 |
| apartheid |  | yes | 16 | 5 | 11 | 6 | 6 | 1 | 5 | 0 |
| apollo-11-moon-landing |  | yes | 7 | 4 | 3 | 2 | 6 | 6 | 0 | 0 |
| arab-spring |  |  | 12 | 0 | 12 | 6 | 9 | 0 | 9 | 0 |
| armenian-genocide | yes | yes | 22 | 10 | 12 | 7 | 14 | 14 | 0 | 0 |
| ashoka-maurya-empire |  |  | 15 | 0 | 15 | 10 | 3 | 0 | 3 | 0 |
| assassination-of-caesar |  |  | 13 | 0 | 13 | 4 | 8 | 0 | 8 | 0 |
| bandung-conference |  |  | 16 | 0 | 16 | 11 | 8 | 0 | 8 | 0 |
| black-death |  |  | 12 | 0 | 12 | 7 | 11 | 0 | 11 | 0 |
| bolivarian-revolutions |  |  | 15 | 0 | 15 | 7 | 7 | 0 | 7 | 0 |
| cambodian-genocide | yes | yes | 20 | 4 | 16 | 10 | 14 | 14 | 0 | 0 |
| chernobyl-disaster |  | yes | 8 | 0 | 8 | 4 | 8 | 0 | 8 | 0 |
| chinese-civil-war |  |  | 15 | 0 | 15 | 4 | 7 | 0 | 7 | 0 |
| chinese-cultural-revolution |  |  | 26 | 0 | 26 | 10 | 8 | 0 | 8 | 0 |
| civil-rights-movement |  |  | 23 | 0 | 23 | 18 | 3 | 0 | 3 | 0 |
| columbian-exchange |  |  | 5 | 0 | 5 | 2 | 7 | 0 | 7 | 0 |
| congo-free-state |  |  | 9 | 0 | 9 | 3 | 8 | 0 | 8 | 0 |
| congo-wars |  |  | 10 | 0 | 10 | 4 | 7 | 0 | 7 | 0 |
| creation-of-israel-nakba |  |  | 15 | 0 | 15 | 12 | 4 | 0 | 4 | 0 |
| cuban-missile-crisis |  | yes | 18 | 4 | 14 | 10 | 12 | 12 | 0 | 0 |
| cuban-revolution |  |  | 8 | 0 | 8 | 4 | 7 | 0 | 0 | 7 |
| cyrus-cylinder |  |  | 16 | 0 | 16 | 12 | 9 | 0 | 9 | 0 |
| fall-of-berlin-wall |  | yes | 23 | 4 | 19 | 10 | 4 | 1 | 3 | 0 |
| fall-of-constantinople |  |  | 4 | 0 | 4 | 3 | 8 | 0 | 8 | 0 |
| fall-of-rome |  |  | 31 | 0 | 31 | 5 | 6 | 0 | 6 | 0 |
| fall-of-tenochtitlan |  |  | 13 | 0 | 13 | 6 | 3 | 0 | 3 | 0 |
| french-revolution |  | yes | 18 | 6 | 12 | 7 | 4 | 0 | 4 | 0 |
| global-financial-crisis-2008 |  |  | 9 | 0 | 9 | 5 | 7 | 0 | 7 | 0 |
| great-depression |  |  | 12 | 0 | 12 | 4 | 7 | 0 | 7 | 0 |
| great-leap-forward |  |  | 0 | 0 | 0 | 0 | 8 | 0 | 8 | 0 |
| gutenberg-printing-press |  |  | 4 | 0 | 4 | 0 | 3 | 0 | 3 | 0 |
| haitian-revolution | yes | yes | 11 | 3 | 8 | 2 | 15 | 15 | 0 | 0 |
| hiroshima-nagasaki |  | yes | 26 | 6 | 20 | 11 | 11 | 11 | 0 | 0 |
| holodomor |  |  | 35 | 0 | 35 | 9 | 8 | 0 | 8 | 0 |
| inca-conquest-peru |  |  | 7 | 0 | 7 | 4 | 7 | 0 | 7 | 0 |
| indian-independence-movement |  | yes | 14 | 4 | 10 | 3 | 8 | 3 | 5 | 0 |
| industrial-revolution |  |  | 22 | 0 | 22 | 10 | 6 | 0 | 6 | 0 |
| iran-iraq-war |  |  | 4 | 0 | 4 | 3 | 6 | 0 | 6 | 0 |
| iranian-revolution |  |  | 15 | 0 | 15 | 8 | 4 | 0 | 4 | 0 |
| kingdom-of-kongo |  |  | 2 | 0 | 2 | 0 | 7 | 0 | 7 | 0 |
| korean-war |  | yes | 17 | 3 | 14 | 10 | 7 | 0 | 7 | 0 |
| mali-empire-mansa-musa |  |  | 9 | 0 | 9 | 7 | 4 | 0 | 4 | 0 |
| meiji-restoration |  |  | 16 | 0 | 16 | 4 | 9 | 0 | 9 | 0 |
| mongol-conquest-baghdad |  |  | 2 | 0 | 2 | 1 | 8 | 0 | 8 | 0 |
| mongol-empire |  |  | 11 | 0 | 11 | 4 | 7 | 0 | 7 | 0 |
| mughal-empire |  |  | 7 | 0 | 7 | 2 | 6 | 0 | 6 | 0 |
| nanjing-massacre |  | yes | 14 | 3 | 11 | 3 | 6 | 0 | 6 | 0 |
| opium-wars |  |  | 16 | 0 | 16 | 5 | 7 | 0 | 7 | 0 |
| ottoman-empire |  |  | 11 | 0 | 11 | 4 | 6 | 0 | 6 | 0 |
| partition-of-india | yes | yes | 16 | 8 | 8 | 4 | 10 | 10 | 0 | 0 |
| peloponnesian-war |  |  | 17 | 0 | 17 | 14 | 7 | 0 | 0 | 7 |
| rise-of-islam |  |  | 16 | 0 | 16 | 6 | 8 | 0 | 8 | 0 |
| russian-revolution |  | yes | 5 | 0 | 5 | 2 | 9 | 2 | 7 | 0 |
| rwandan-genocide |  | yes | 38 | 16 | 22 | 9 | 4 | 0 | 4 | 0 |
| scramble-for-africa | yes | yes | 20 | 4 | 16 | 1 | 16 | 16 | 0 | 0 |
| september-11-attacks |  |  | 15 | 0 | 15 | 6 | 8 | 0 | 8 | 0 |
| silk-road |  |  | 2 | 0 | 2 | 0 | 3 | 0 | 3 | 0 |
| six-day-war |  |  | 10 | 0 | 10 | 3 | 8 | 0 | 8 | 0 |
| soviet-union-collapse |  |  | 20 | 0 | 20 | 10 | 8 | 0 | 8 | 0 |
| spanish-civil-war |  |  | 0 | 0 | 0 | 0 | 9 | 0 | 9 | 0 |
| spanish-flu-1918 | yes | yes | 0 | 0 | 0 | 0 | 14 | 14 | 0 | 0 |
| srebrenica-genocide | yes | yes | 0 | 0 | 0 | 0 | 11 | 11 | 0 | 0 |
| suez-crisis |  |  | 2 | 0 | 2 | 1 | 7 | 0 | 7 | 0 |
| sykes-picot-agreement |  |  | 18 | 0 | 18 | 9 | 11 | 0 | 11 | 0 |
| taiping-rebellion |  |  | 15 | 0 | 15 | 5 | 7 | 0 | 7 | 0 |
| the-crusades |  |  | 15 | 0 | 15 | 8 | 4 | 0 | 0 | 4 |
| the-holocaust |  | yes | 27 | 4 | 23 | 9 | 3 | 0 | 0 | 3 |
| the-reformation |  |  | 0 | 0 | 0 | 0 | 9 | 0 | 9 | 0 |
| tiananmen-square |  |  | 20 | 0 | 20 | 9 | 11 | 0 | 11 | 0 |
| trail-of-tears |  |  | 20 | 0 | 20 | 7 | 5 | 0 | 5 | 0 |
| transatlantic-slave-trade |  | yes | 13 | 1 | 12 | 5 | 4 | 3 | 1 | 0 |
| treaty-of-waitangi |  |  | 21 | 0 | 21 | 7 | 8 | 0 | 8 | 0 |
| vietnam-war |  | yes | 21 | 1 | 20 | 11 | 9 | 2 | 7 | 0 |
| watergate |  | yes | 7 | 2 | 5 | 1 | 9 | 4 | 5 | 0 |
| womens-suffrage |  |  | 14 | 0 | 14 | 9 | 8 | 0 | 8 | 0 |
| world-war-i |  |  | 12 | 0 | 12 | 5 | 8 | 0 | 8 | 0 |
| **Total (78 events)** | | | 1039 | 92 | 947 | 430 | 588 | 139 | 428 | 21 |
