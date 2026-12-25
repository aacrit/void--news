"""Stage 2: the expensive, narrow half of the pipeline.

Stage 1 is cheap and broad. It fetches ~1,000 feeds, scrapes, scores six bias
axes and clusters the whole corpus, and it does that work on everything because
it has to: you cannot know which stories matter until you have them all.

Stage 2 is the opposite. It runs over ONE explicit set of clusters, chosen once
at step 8c.5, and every pass in it costs something a per-story pass should only
pay for a story that can still reach the page: an LLM summary, a second model
reading that summary, a validator sweep, a regeneration.

    8c.5  bench      the candidates, chosen once
    8d    summarize  every cache miss, on flash, in graduated batches
    8d.1  titles     normalize headlines before the ordering guards read them
    8d.2  critique   a second model reads each card against its articles
    8d.3  validate   deterministic rules; regenerate once; drop on a second fail
    8d.5  order      the final feed ordering, over the bench, lifted clear
    8d.6  floor      last resort, so no displayed card is ever a raw excerpt
    8d.7  written    rule-based cards (attributed excerpts) rank after every
                     written card (CEO 2026-12-17)
    8f    index      the grounding record, from whole bodies
    8f.1  heads      F-1's headline audit; a failing head is rewritten
    8f    print      the permanent archive of what was published

Before this module the sequence existed TWICE, in run_pipeline and in
run_editorial_stage, and the copies had already drifted: the standalone path
ordered the top 80 with its own limit, printed with a null run id and skipped
the near-duplicate log. One sequence, two callers.

The order is not arbitrary. Titles are cleaned before ordering because the
near-duplicate guard reads titles. Validation runs before ordering because a
drop must not leave a hole in the published feed. The floor runs after ordering
because it exists to cover a card the ordering PROMOTED into view.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Callable, Optional

from utils.feed_config import ARCHIVE_CAP, CANDIDATES, DISPLAYED, POOL
from utils.display_window import (
    fetch_cluster_membership,
    fetch_display_pool,
    select_candidates,
    written_first_ranks,
)
from editorial import standard as std
from editorial import grounding


def _rigor(name: str, *args) -> None:
    """Run-counter hook into validation/rigor.py (rev 86). Never raises."""
    try:
        try:
            from validation import rigor as _r
        except ImportError:  # pragma: no cover - imported as pipeline.editorial
            from pipeline.validation import rigor as _r  # type: ignore
        getattr(_r, name)(*args)
    except Exception as e:  # pragma: no cover - a counter never costs the run
        print(f"  [rigor] [warn] {name} failed: {e}")


# ---------------------------------------------------------------------------
# 8c.5: the bench
# ---------------------------------------------------------------------------

def select_bench(supabase, verbose: bool = True) -> list[str]:
    """The candidate ids, in rank order.

    A candidate is NOT a displayable card: a candidate has no summary yet, which
    is the whole point of Stage 2, so the display predicate's summary and tier
    tests would reject every one of them. The bench is the cheap half of that
    predicate (enough sources, not a ghost) applied to the post-rerank order.

    CANDIDATES exceeds DISPLAYED so the losses between here and the page (near
    duplicates, merges, validator drops) come out of the bench and not out of
    the reader's feed. Returns [] on failure, which every caller reads as "fall
    back to deriving your own window".
    """
    try:
        pool = fetch_display_pool(supabase, edition="world", pool=POOL)
        have_links = fetch_cluster_membership(supabase, [r["id"] for r in pool])
        bench = select_candidates(pool, CANDIDATES, have_links)
        ids = [r["id"] for r in bench]
        if verbose:
            print(f"\n[8c.5] Candidate bench: {len(ids)} of {len(pool)} pooled "
                  f"clusters (top {CANDIDATES} with >= 3 sources) for "
                  f"{DISPLAYED} display slots.")
            if len(ids) < DISPLAYED:
                print(f"  [warn] only {len(ids)} candidates for {DISPLAYED} "
                      f"slots: the feed will be short unless the floor "
                      f"rescues them")
        return ids
    except Exception as e:
        print(f"\n[8c.5] [warn] candidate selection failed, falling back to "
              f"per-pass windows: {e}")
        return []


# ---------------------------------------------------------------------------
# 8d.2 + 8d.3: critique, validate, regenerate once, drop
# ---------------------------------------------------------------------------

def _fetch_cards(supabase, cluster_ids: list[str]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for i in range(0, len(cluster_ids), 100):
        try:
            res = supabase.table("story_clusters").select(
                "id,title,summary,summary_tier,source_count,content_type,"
                "summary_article_hash,consensus_points,divergence_points"
            ).in_("id", cluster_ids[i:i + 100]).execute()
            for r in (res.data or []):
                out[r["id"]] = r
        except Exception as e:
            print(f"  [warn] editorial: card fetch failed: {e}")
    return out


def _fetch_articles_for(supabase, cluster_ids: list[str]) -> dict[str, list[dict]]:
    """Member articles per cluster, enriched with source name / tier / lean.

    Mirrors the enrichment the summarizer does, because the critique prompt
    names outlets and the regeneration path re-selects articles by lean spread.
    """
    links: dict[str, list[str]] = {}
    for i in range(0, len(cluster_ids), 100):
        try:
            res = supabase.table("cluster_articles").select(
                "cluster_id,article_id").in_(
                "cluster_id", cluster_ids[i:i + 100]).execute()
            for r in (res.data or []):
                links.setdefault(r["cluster_id"], []).append(r["article_id"])
        except Exception as e:
            print(f"  [warn] editorial: membership fetch failed: {e}")
            return {}
    all_ids = sorted({a for ids in links.values() for a in ids})
    by_id: dict[str, dict] = {}
    for i in range(0, len(all_ids), 200):
        try:
            res = supabase.table("articles").select(
                "id,title,summary,full_text,source_id,published_at,url"
            ).in_("id", all_ids[i:i + 200]).execute()
            for a in (res.data or []):
                by_id[a["id"]] = a
        except Exception as e:
            print(f"  [warn] editorial: article fetch failed: {e}")
            continue
    src_ids = sorted({a.get("source_id") for a in by_id.values() if a.get("source_id")})
    srcs: dict[str, dict] = {}
    for i in range(0, len(src_ids), 200):
        try:
            res = supabase.table("sources").select(
                "id,name,tier,political_lean_baseline"
            ).in_("id", src_ids[i:i + 200]).execute()
            for s in (res.data or []):
                srcs[s["id"]] = s
        except Exception as e:
            print(f"  [warn] editorial: source fetch failed: {e}")
            continue
    for a in by_id.values():
        s = srcs.get(a.get("source_id") or "", {})
        a.setdefault("source_name", s.get("name", ""))
        a.setdefault("tier", s.get("tier", ""))
        a.setdefault("source_lean_baseline", s.get("political_lean_baseline", ""))
    return {cid: [by_id[aid] for aid in aids if aid in by_id]
            for cid, aids in links.items()}


def _note(finding) -> str:
    return f"{finding.id}: {finding.message}"


def _source_text(arts: list[dict]) -> str:
    """The text a card was written from, one passage per line, for the
    grounded rules (E-13, E-14, E-17) at write time.

    Until rev 85 the validators here were called with the card alone, so the
    grounded rules skipped at write time on every run and ran only in a
    post-run audit, against an index built after step 10 had cut the bodies.
    """
    lines = []
    for a in arts or []:
        for k in ("title", "summary", "full_text"):
            v = (a.get(k) or "").strip()
            if v:
                lines.append(v)
    return "\n".join(lines)


_REPAIR_IDS = ("E-13", "E-14", "E-16")

# What the summarizer reads of one body (cluster_summarizer._ARTICLE_BODY_MAX_CHARS,
# restated so this module does not import the summarizer to read a constant).
_BODY_EXCERPT_CHARS = 2200


def _default_build_dir():
    import os
    from pathlib import Path
    return Path(os.environ.get("VOID_EXPORT_BUILD_DIR")
                or Path(__file__).resolve().parents[2] / "frontend" / "build-data")


def _read_record(build_dir, cid: str) -> Optional[dict]:
    import json
    from pathlib import Path
    path = Path(build_dir) / grounding.DIRNAME / f"{cid}.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def cached_evidence_status(record: Optional[dict], member_ids,
                           written_from_members: bool) -> str:
    """Whether a stored index can JUDGE a cached card, or only fail to confirm.

    "ok" only when every one of these holds; any other answer is the reason it
    cannot, and the grounded rules then skip (rev 86, factual rigor plan gap 3):

      * the record exists and was built at 8f from whole bodies
        (`pre-truncation`), in format 3. A format-2 or export-stage record was
        indexed from the step-10 stubs, which is how one top 20 false-flagged
        48 numbers on 2026-10-01;
      * the card was written from the cluster's CURRENT membership (its
        summary_article_hash is this membership's), so the record's articles
        are the ones the card was written from;
      * the record indexes every current member;
      * no member was already a 300-character stub when indexed;
      * no member's index stopped short of what the summarizer read of its
        body (2,200 characters), or of its summary when it had no body
        (`grounding.row_covers_writer`). A record written before 2026-12-07
        shared one 3,000-character budget across title, summary and body, so
        a long title plus RSS summary could cause this; a newer one indexes
        each passage on its own bound and covers the writer by construction.

    An absence in an index that fails any of these is "cannot confirm", never
    "invented", and a cut on it would delete a true sentence.
    """
    if not record:
        return "no-record"
    if record.get("stage") != grounding.STAGE_PRE:
        return "not-pre-truncation"
    if int(record.get("format") or 0) < 3:
        return "format"
    if not written_from_members:
        return "membership-changed"
    rows = {a.get("id"): a for a in record.get("articles") or []}
    ids = [i for i in member_ids or [] if i]
    if not ids or not set(ids) <= set(rows):
        return "uncovered"
    for aid in ids:
        row = rows[aid]
        if row.get("stub"):
            return "stub"
        if not grounding.row_covers_writer(row, _BODY_EXCERPT_CHARS):
            return "short-index"
    return "ok"


def cached_evidence(build_dir, cid: str, member_ids,
                    written_from_members: bool):
    """(Verifier or None, status) for a card not summarized in this run.

    The Verifier comes from `grounding.load_verifier`, the persisted index the
    previous run's 8f wrote from whole bodies, and is passed to the validators
    as `source_index`. None whenever the status is not "ok".
    """
    status = cached_evidence_status(_read_record(build_dir, cid), member_ids,
                                     written_from_members)
    if status != "ok":
        return None, status
    return grounding.load_verifier(build_dir, cid), status


def _write_points(supabase, cid: str, fields: dict) -> bool:
    try:
        supabase.table("story_clusters").update(fields).eq("id", cid).execute()
        return True
    except Exception as e:
        print(f"    [warn] points write failed for {cid[:8]}: {e}")
        return False


def _check_card_points(card: dict, evidence, rigor: dict,
                       outlets=(), headlines=()) -> tuple[dict, list]:
    """E-13, E-14, E-16 on every consensus and divergence point of one card.

    Returns ({field: kept list} for each field that lost a point, dropped).
    The caller persists the kept lists, which is what makes every later reader
    (the Deep Dive export, the print archive, the TL;DR, On Air, the Weekly,
    `derived_grounding.cluster_text`) read only the points that passed.
    """
    # Built once per card: a text index over every article is not free.
    ev = std._evidence(evidence) if evidence is not None else None
    present = ev is not None and bool(getattr(ev, "present", False))
    changed: dict = {}
    dropped: list = []
    for field in std.POINT_FIELDS:
        pts = std.as_points(card.get(field))
        if not pts:
            continue
        rigor["points_checked"] += len(pts)
        if not present:
            rigor["points_unconfirmable"] += len(pts)
        kept, gone = std.check_points(pts, ev if present else None, outlets)
        if field == "consensus_points" and headlines:
            # A false consensus (A1, 2026-12-25): "All sources report ...
            # nearly seven billion" while member headlines say $6 billion.
            over = [(std.point_text(p), std.consensus_overclaim(p, headlines))
                    for p in kept]
            over = [x for x in over if x[1]]
            if over:
                bad = {t for t, _f in over}
                kept = [p for p in kept if std.point_text(p) not in bad]
                gone = list(gone) + over
        if gone:
            changed[field] = kept
            dropped.extend(gone)
            rigor["points_dropped"] += len(gone)
            for _text, found in gone:
                rid = found[0].id
                rigor["points_dropped_by_rule"][rid] = (
                    rigor["points_dropped_by_rule"].get(rid, 0) + 1)
    return changed, dropped


def new_rigor_counters() -> dict:
    """The counters the factual-rigor paths of 8d.3 record, per run.

    Stored under llm_metrics["editorial"]["rigor"] so a later rigor.json can
    read them. Named for what each counts:

      points_checked          consensus + divergence points read at 8d.3
      points_unconfirmable    of those, read with no evidence (E-16 only)
      points_dropped          points removed, the card kept
      points_dropped_by_rule  {rule id: n}, first finding of each drop
      fresh_cards_checked     cards summarized this run, checked against the
                              text they were written from
      cached_cards            cards NOT summarized this run
      cached_cards_checked    of those, judged against their stored
                              pre-truncation index
      cached_cards_cannot_confirm  {reason: n} for the rest
      cached_cards_cut        cached cards with at least one sentence cut
      cached_sentences_cut    sentences cut from cached cards
      factual_drops           cards dropped for an enforced E-13/E-14/E-16
                              finding left after repair (never shipped)
      factual_drops_by_rule   {rule id: n}
      factual_drops_kept_before_rev86  of those, cards the old path KEPT
                              (fewer than 3 articles, no LLM, no answer, or
                              a failed write)
      points_write_failed_drops  cards dropped because their filtered points
                              could not be written back
    """
    return {"points_checked": 0, "points_unconfirmable": 0,
            "points_dropped": 0, "points_dropped_by_rule": {},
            "fresh_cards_checked": 0, "cached_cards": 0,
            "cached_cards_checked": 0, "cached_cards_cannot_confirm": {},
            "cached_cards_cut": 0, "cached_sentences_cut": 0,
            "factual_drops": 0, "factual_drops_by_rule": {},
            "factual_drops_kept_before_rev86": 0,
            "points_write_failed_drops": 0}


def _repair_by_cut(supabase, cid: str, card: dict, src: str | None,
                   removed_text: str | None = None,
                   kept_text: str | None = None) -> list:
    """Cut the card's ungrounded sentences in place, deterministically.

    A number no source carries, a quotation no source says (or punctuates),
    a sentence that changes the subject, and, after an entity trim, a sentence
    that names only the members removed. A cut costs no model call; the old
    path was a regeneration, which spends one and can introduce a new error.
    Stored only when the cut leaves a summary.
    """
    from editorial.derived_grounding import repair_card
    new, cuts = repair_card(card.get("summary") or "", src,
                            title=card.get("title") or "",
                            removed_text=removed_text, kept_text=kept_text)
    if not cuts or not new.strip():
        return []
    try:
        supabase.table("story_clusters").update({"summary": new}).eq("id", cid).execute()
        card["summary"] = new
    except Exception as e:
        print(f"    [warn] repaired summary write failed for {cid[:8]}: {e}")
        return []
    for c in cuts:
        print(f"    [cut] {c.reason}: \"{c.sentence[:90]}\"")
    return cuts


def _repair_after_cut(supabase, cid: str, card: dict, cut: bool,
                      evidence: Optional[dict] = None) -> tuple[list, str | None]:
    """The post-condition after the grounded cut: the kill list, then E-20.

    A sentence carrying a kill-list term outside quotation marks is cut (the
    kill list was enforced on the Weekly and never on a card). Then, if
    anything was cut, a lede left pointing back at the removed sentence is
    repaired with consensus point 1 (`derived_grounding.repair_lede`). The
    lede is kept only when the card carries no more enforced findings with it
    than without it, read against `evidence` ({"source_text": ...} or
    {"source_index": ...}, as the card itself is read). Stored only when the
    summary changed and is not empty.
    Returns (kill-list cuts, the lede prepended or None).
    """
    from editorial.derived_grounding import after_cut
    title = card.get("title") or ""
    old = card.get("summary") or ""
    new, kcuts, lede = after_cut(title, old, card.get("consensus_points"), cut=cut)
    if lede:
        def _enforced(summary: str) -> int:
            cand = dict(card, summary=summary, **(evidence or {}))
            return sum(1 for f in std.validate_candidate(cand)
                       if std.VALIDATORS_BY_ID.get(f.id)
                       and std.VALIDATORS_BY_ID[f.id].status == std.ENFORCED)
        without = new[len(lede):].lstrip()
        if _enforced(new) > _enforced(without):
            new, lede = without, None
    if new == old or not new.strip():
        return [], None
    try:
        supabase.table("story_clusters").update({"summary": new}).eq("id", cid).execute()
        card["summary"] = new
    except Exception as e:
        print(f"    [warn] post-cut summary write failed for {cid[:8]}: {e}")
        return [], None
    for c in kcuts:
        print(f"    [cut] {c.reason}: \"{c.sentence[:90]}\"")
    if lede:
        print(f"    [lede] E-20: consensus point 1 prepended: \"{lede[:90]}\"")
    return kcuts, lede


class _NoWrite:
    """A store that accepts every write and keeps nothing: the regenerated
    card is repaired in memory and stored once, by _store_cluster_summary."""

    def table(self, *_a):
        return self

    def update(self, *_a):
        return self

    def eq(self, *_a):
        return self

    def execute(self):
        return None


def _rigor_reasons(tally: dict, cuts) -> None:
    """Add each cut's reason CLASS (a short label, never the sentence)."""
    try:
        try:
            from validation.rigor import reason_class
        except ImportError:  # pragma: no cover
            from pipeline.validation.rigor import reason_class  # type: ignore
    except Exception:  # pragma: no cover
        return
    for c in cuts or ():
        k = reason_class(getattr(c, "reason", "") or "")
        tally[k] = tally.get(k, 0) + 1


def write_bench_index(supabase, cluster_ids: list[str],
                      build_dir: Optional[str] = None) -> int:
    """8f: the grounding index for every bench card, from whole bodies.

    This is the last point in the run where the bodies exist: step 10 of
    main.py cuts each to 300 characters right after Stage 2, and the export
    used to build this record afterwards, from the stubs (median indexed
    article 496 characters; 48 numbers and 6 quotations false-flagged across
    one top 20 by the audit of 2026-10-01). An article carried in by the
    36-hour lookback was cut by an EARLIER run, and its row says so (`stub`).
    The export keeps this record (grounding.keep_existing).

    An existing record is KEPT when it indexes exactly the same articles from
    fewer stubs (rev 86). A cached card's articles were all fetched by earlier
    runs, so by now step 10 has cut every one of them, and rebuilding its
    record here would replace the whole-body index the run that wrote the card
    stored with an index of stubs. The next run judges that card against this
    file (stage2.cached_evidence), and against stubs it can only answer
    "cannot confirm".
    """
    from pathlib import Path
    out = Path(build_dir) if build_dir else _default_build_dir()
    arts = _fetch_articles_for(supabase, list(cluster_ids))
    n = 0
    for cid in cluster_ids:
        rows = arts.get(cid) or []
        if not rows:
            continue
        new = grounding.build_record(cid, rows, stage=grounding.STAGE_PRE)
        if _keep_better_record(_read_record(out, cid), new):
            n += 1
            continue
        grounding.write_record(out, new)
        n += 1
    return n


def _keep_better_record(existing: Optional[dict], new: dict) -> bool:
    """True when `existing` indexes the same articles as `new` from fewer stubs."""
    if not existing or existing.get("stage") != grounding.STAGE_PRE:
        return False
    if int(existing.get("format") or 0) < int(new.get("format") or 0):
        return False
    old_rows = existing.get("articles") or []
    new_rows = new.get("articles") or []
    if {a.get("id") for a in old_rows} != {a.get("id") for a in new_rows}:
        return False
    stubs = lambda rs: sum(1 for a in rs if a.get("stub"))  # noqa: E731
    return stubs(old_rows) < stubs(new_rows)


def review_bench(supabase, candidate_ids: list[str],
                 run_critique: bool = True,
                 prefer_provider: str | None = "gemini",
                 entity_removed: Optional[dict] = None,
                 fresh_ids: Optional[set] = None,
                 build_dir=None) -> dict:
    """Steps 8d.2 and 8d.3 over the bench.

    Every candidate is read twice: by the deterministic validators in
    editorial.standard, and (budget permitting) by a second model checking the
    finished card against its own source articles. A card that fails either gets
    ONE regeneration that is TOLD what was wrong. A card that fails again is
    dropped from the bench, which is why the bench is larger than the feed.

    An ADVISORY finding is recorded and never causes a regeneration or a drop:
    the rules whose precision is not yet proven do not get to delete a story.

    Rule 1 (rev 86): a card that still carries an ENFORCED E-13, E-14 or E-16
    finding after the cut repair never ships, whatever its article count or
    the model's availability. The old path kept it when the cluster had fewer
    than three articles or no model could answer, on the reasoning that a
    flawed card beats a hole; for a factual finding Rule 1 says otherwise.
    Style-only failures are still kept on that path. Every consensus and
    divergence point is read by the same three rules against the same
    evidence as its card, and a failing point is dropped (the card is kept).

    Returns {survivors, dropped, regenerated, passed, candidates, by_id, worst,
    rigor}.
    """
    out = {"survivors": list(candidate_ids), "dropped": [], "regenerated": 0,
           "passed": 0, "candidates": len(candidate_ids), "by_id": {},
           "critiqued": 0, "cut_sentences": 0, "rigor": new_rigor_counters(),
           # rev 86 counters for validation/rigor.py: what the critique did not
           # read, why sentences were cut, and cards kept while still failing.
           "critique_read": 0, "critique_unread": 0, "cuts_by_reason": {},
           "kept_failing": 0, "ledes_repaired": 0}
    if not candidate_ids:
        return out
    rigor = out["rigor"]
    build_dir = build_dir or _default_build_dir()

    from summarizer.cluster_summarizer import (  # heavy, pipeline-only
        _content_hash,
        _store_cluster_summary,
        critique_cards,
        summarize_cluster,
        is_available as llm_available,
    )

    cards = _fetch_cards(supabase, candidate_ids)
    articles = _fetch_articles_for(supabase, candidate_ids)

    # 8d.2: the second reader.
    critique: dict[str, list[tuple[str, str]]] = {}
    with_summary = sum(1 for cid in candidate_ids if (cards.get(cid) or {}).get("summary"))
    cstats = {"read": 0, "unread": 0}
    if run_critique and llm_available():
        print("\n[8d.2] Critique pass (a second model reads every card)...")
        recs = [{"cid": cid, "title": (cards.get(cid) or {}).get("title"),
                 "summary": (cards.get(cid) or {}).get("summary"),
                 "articles": articles.get(cid) or []}
                for cid in candidate_ids
                if (cards.get(cid) or {}).get("summary")]
        try:
            critique = critique_cards(recs, prefer_provider=prefer_provider,
                                      stats=cstats)
            out["critiqued"] = len(recs)
            print(f"  Critique: {len(recs)} cards sent, {cstats['read']} read, "
                  f"{len(critique)} carried a finding")
        except Exception as e:
            print(f"  [warn] critique pass failed (cards treated as clean): {e}")
    elif run_critique:
        print("\n[8d.2] Critique pass skipped (no LLM available).")
    # An unread card is treated as clean, so it is at least counted.
    out["critique_read"] = cstats["read"]
    out["critique_unread"] = max(0, with_summary - cstats["read"])

    # 8d.3: the deterministic rules, then one regeneration, then the drop.
    print("\n[8d.3] Editorial validation (regenerate once, then drop)...")
    all_findings: list = []
    survivors: list[str] = []
    dropped: list[tuple[str, str]] = []
    regenerated = 0

    def _drop_factual(cid: str, factual: list, why: str) -> None:
        dropped.append((cid, factual[0].id))
        rigor["factual_drops"] += 1
        rigor["factual_drops_kept_before_rev86"] += 1
        for f in factual:
            rigor["factual_drops_by_rule"][f.id] = (
                rigor["factual_drops_by_rule"].get(f.id, 0) + 1)
        print(f"    dropped ({why}): enforced grounded finding "
              f"{', '.join(sorted({f.id for f in factual}))} remains after "
              f"repair, and Rule 1 does not ship it")

    for cid in candidate_ids:
        card = cards.get(cid)
        if not card:
            survivors.append(cid)
            continue
        rows = articles.get(cid) or []
        src = _source_text(rows)
        # The grounded rules read a card against the text it was WRITTEN from.
        # For a card summarized in this run (8d) that is this run's database
        # text. A cached card was written on an earlier day from bodies step 10
        # has since cut to 300 characters, so this run's text cannot judge it
        # (measured on the harness built from truncated bodies: 85 sentences
        # cut, nearly all of them correct). Its evidence is the index the run
        # that wrote it stored at 8f from whole bodies, used only when that
        # index provably covers what the card was written from; otherwise the
        # grounded rules report "cannot confirm" and skip (rev 86).
        index = None
        if cid in (fresh_ids or ()):
            grounded = src or None
            if grounded:
                rigor["fresh_cards_checked"] += 1
        else:
            grounded = None
            rigor["cached_cards"] += 1
            try:
                same = bool(rows) and (card.get("summary_article_hash")
                                       == _content_hash(rows))
            except Exception:
                same = False
            index, status = cached_evidence(
                build_dir, cid, [a.get("id") for a in rows], same)
            if index is not None:
                rigor["cached_cards_checked"] += 1
            else:
                bucket = rigor["cached_cards_cannot_confirm"]
                bucket[status] = bucket.get(status, 0) + 1
        evidence = grounded if grounded else index

        def _candidate() -> dict:
            if grounded:
                return dict(card, source_text=grounded)
            if index is not None:
                return dict(card, source_index=index)
            return dict(card)

        # The points, against the same evidence as the card. Written back
        # before anything reads them, so every later reader sees only the
        # points that passed.
        outlets = sorted({a.get("source_name") for a in rows if a.get("source_name")})
        heads = [a.get("title") for a in rows if a.get("title")]
        changed, gone = _check_card_points(card, evidence, rigor, outlets, heads)
        if changed:
            for text, found in gone:
                print(f"    [point dropped] {found[0].id}: \"{text[:90]}\"")
            if not _write_points(supabase, cid, changed):
                # The unchecked points would ship on the Deep Dive and feed
                # the TL;DR. Without the write, the card does not ship.
                dropped.append((cid, "points"))
                rigor["points_write_failed_drops"] += 1
                continue
            card.update(changed)

        findings = std.validate_candidate(_candidate())
        cut: list = []
        removed = (entity_removed or {}).get(cid)
        if removed or any(
                f.id in _REPAIR_IDS and f.message.startswith(("summary", "sentence"))
                for f in findings):
            cut = _repair_by_cut(supabase, cid, card, evidence,
                                 removed_text=removed, kept_text=src)
            if cut:
                out["cut_sentences"] += len(cut)
                _rigor_reasons(out["cuts_by_reason"], cut)
                if index is not None:
                    rigor["cached_cards_cut"] += 1
                    rigor["cached_sentences_cut"] += len(cut)
                findings = std.validate_candidate(_candidate())
        # The remainder is re-read: a kill-list term is cut, then a lede the
        # cut orphaned is repaired (A2/A4, 2026-12-16).
        kcut, lede = _repair_after_cut(
            supabase, cid, card, bool(cut),
            {k: v for k, v in _candidate().items()
             if k in ("source_text", "source_index")})
        if kcut or lede:
            out["cut_sentences"] += len(kcut)
            out["ledes_repaired"] += bool(lede)
            _rigor_reasons(out["cuts_by_reason"], kcut)
            findings = std.validate_candidate(_candidate())
        all_findings.extend(findings)
        blocking = [f for f in findings
                    if std.VALIDATORS_BY_ID.get(f.id)
                    and std.VALIDATORS_BY_ID[f.id].status == std.ENFORCED]
        factual = [f for f in blocking if f.id in _REPAIR_IDS]
        notes = [_note(f) for f in blocking]
        notes += [f"{rid}: {detail}" for rid, detail in critique.get(cid, [])]
        if not notes:
            survivors.append(cid)
            out["passed"] += 1
            continue

        arts = rows
        title = (card.get("title") or "")[:60]
        print(f"  [editorial] {cid[:8]} \"{title}\": "
              f"{', '.join(n.split(':')[0] for n in notes)}")
        if len(arts) < 3 or not llm_available():
            # Nothing to regenerate FROM. A style failure is kept: a thin
            # cluster with an awkward summary beats a hole, and the floor pass
            # replaces a summary that is unusable. A factual one is not kept.
            if factual:
                _drop_factual(cid, factual, "thin cluster or no model")
                continue
            survivors.append(cid)
            if blocking:
                out["kept_failing"] += 1
            continue
        result = None
        try:
            result = summarize_cluster(arts, prefer_provider=prefer_provider,
                                       cluster_title=card.get("title"),
                                       revision_notes=notes)
        except Exception as e:
            print(f"    [warn] regeneration raised: {e}")
        if not result:
            if factual:
                _drop_factual(cid, factual, "the model could not answer")
                continue
            survivors.append(cid)   # the model could not answer; not the card's fault
            if blocking:
                out["kept_failing"] += 1
            continue
        _regen = {"title": result.get("headline"), "summary": result.get("summary")}
        recheck = std.validate_candidate(dict(_regen, source_text=src))
        if any(f.id in _REPAIR_IDS for f in recheck):
            from editorial.derived_grounding import repair_card
            _fixed, _cuts = repair_card(_regen["summary"] or "", src,
                                        title=_regen["title"] or "")
            if _cuts and _fixed.strip():
                # Counted with their reasons: /standards printed 24 cut by
                # reason against 22 cut on 2026-12-24 (and 18 against 15 on
                # 12-20) because these were reasoned and never counted.
                out["cut_sentences"] += len(_cuts)
                _rigor_reasons(out["cuts_by_reason"], _cuts)
                result["summary"] = _fixed
                recheck = std.validate_candidate(
                    dict(_regen, summary=_fixed, source_text=src))
        # The same post-condition as the first pass: the kill list, then the
        # lede, on the regenerated card. In memory: the store below writes it.
        _regen_card = {"title": _regen["title"], "summary": result.get("summary") or "",
                       "consensus_points": std.as_points(result.get("consensus"))}
        _k, _lede = _repair_after_cut(_NoWrite(), cid, _regen_card,
                                      result.get("summary") != _regen["summary"],
                                      {"source_text": src} if src else None)
        if _k or _lede:
            _rigor_reasons(out["cuts_by_reason"], _k)
            out["cut_sentences"] += len(_k)
            out["ledes_repaired"] += bool(_lede)
            result["summary"] = _regen_card["summary"]
            recheck = std.validate_candidate(
                dict(_regen, summary=result["summary"], source_text=src))
        still = [f for f in recheck
                 if std.VALIDATORS_BY_ID.get(f.id)
                 and std.VALIDATORS_BY_ID[f.id].status == std.ENFORCED]
        if still:
            dropped.append((cid, still[0].id))
            print(f"    dropped: still fails {', '.join(f.id for f in still)}")
            continue
        # The regenerated points, against the text they were written from.
        new_points = {"consensus_points": std.as_points(result.get("consensus")),
                      "divergence_points": std.as_points(result.get("divergence"))}
        point_changes, point_gone = _check_card_points(
            new_points, src or None, rigor, outlets,
            [a.get("title") for a in arts if a.get("title")])
        for text, found in point_gone:
            print(f"    [point dropped] {found[0].id}: \"{text[:90]}\"")
        if point_changes:
            result["consensus"] = point_changes.get(
                "consensus_points", new_points["consensus_points"])
            result["divergence"] = point_changes.get(
                "divergence_points", new_points["divergence_points"])
        try:
            # _store_cluster_summary records into `metrics`, including a
            # "failed" bump on its own exception path, so the dict has to carry
            # every key it touches.
            _store_cluster_summary(supabase, cid, result, _content_hash(arts),
                                   {"summarized": 0, "failed": 0,
                                    "updated_ids": [], "updated_summaries": {}})
        except Exception as e:
            print(f"    [warn] regenerated summary write failed: {e}")
            if factual:
                _drop_factual(cid, factual, "the regenerated card was not stored")
                continue
            survivors.append(cid)
            if blocking:
                out["kept_failing"] += 1
            continue
        # The store writes a points field only when its list is non-empty, so
        # a list the check emptied is written here, or the previous card's
        # points would stand beside the new card.
        if point_changes and not _write_points(supabase, cid, point_changes):
            dropped.append((cid, "points"))
            rigor["points_write_failed_drops"] += 1
            continue
        regenerated += 1
        survivors.append(cid)
        print("    regenerated, clean")

    out["survivors"] = survivors
    out["dropped"] = [cid for cid, _ in dropped]
    out["regenerated"] = regenerated
    out["by_id"] = std.summarize(all_findings)
    out["worst"] = sorted(out["by_id"].items(), key=lambda kv: -kv[1])[:5]
    rate = (out["passed"] / out["candidates"] * 100) if out["candidates"] else 0.0
    worst = ", ".join(
        f"{k} x{v}" + (" (advisory)"
                       if (std.VALIDATORS_BY_ID.get(k)
                           and std.VALIDATORS_BY_ID[k].status == std.ADVISORY)
                       else "")
        for k, v in out["worst"]) or "none"
    print(f"  Editorial: {out['passed']}/{out['candidates']} candidates clean "
          f"({rate:.1f}%) | {regenerated} regenerated, {len(dropped)} dropped, "
          f"{out['cut_sentences']} ungrounded sentence(s) cut "
          f"| worst: {worst}")
    print(f"  Rigor: {rigor['points_dropped']}/{rigor['points_checked']} points "
          f"dropped ({rigor['points_unconfirmable']} read with no evidence); "
          f"{rigor['cached_cards_checked']}/{rigor['cached_cards']} cached cards "
          f"judged against their stored index, {rigor['cached_cards_cut']} cut "
          f"({rigor['cached_sentences_cut']} sentences); cannot confirm "
          f"{rigor['cached_cards_cannot_confirm'] or 'none'}; "
          f"{rigor['factual_drops']} factual drop(s)")
    return out


# ---------------------------------------------------------------------------
# 8f.1: the headline audit (CEO decision 4, 2026-12-17)
# ---------------------------------------------------------------------------
# The F-1 gate (validation/rigor.py) holds the whole edition on a headline
# that states a number or a quotation no source carries, and cut_confirmed
# never cuts a head, so until this pass one wrong head held a day's edition
# (2026-12-11: "headline states 7000000, which appears in none of the source
# articles"). 8d.3 reads the head too, but not always against what F-1 reads:
# a cached card whose index could not judge it at 8d.3 is judged by F-1
# against the record 8f writes afterwards, and the floor (8d.6) and a
# regeneration store a head through `guard_headline`, whose house style can
# write "Seven Million" as 7,000,000, after 8d.3 has read the unguarded one.
#
# So the head of every bench card is audited here, after 8f has written the
# record F-1 will read, with F-1's own functions (`rigor.load_record`,
# `rigor.evidence_state`, `rigor.audit_text`): the two cannot disagree. A head
# with a CONFIRMED headline finding is rewritten, in this order, and the first
# candidate that passes the same audit is stored:
#
#   1. one regeneration (at most one model request per card, only with budget
#      and three or more articles to write from), told what was wrong; only
#      its HEAD is taken, through the same `guard_headline` the store uses,
#      because the rest of the card has already passed 8d.3;
#   2. the head with the clause holding the unsupported number or quotation
#      cut, kept only when four words or more are left and the head does not
#      end on a joining word (the rule `guard_headline` already cuts by);
#   3. the cluster's title as it stood before Stage 2 wrote it.
#
# Nothing is invented: every candidate is model text audited against the
# sources, a prefix of the head, or a title the cluster already carried. When
# none passes, the head is left and logged, and the export gate still holds
# the edition: the hold stays as the final backstop.

_HEAD_JOINERS = frozenset({
    "a", "an", "the", "and", "but", "or", "nor", "for", "as", "at", "by", "in",
    "of", "on", "to", "via", "vs", "per", "with", "from", "into", "over",
    "after", "amid", "while", "than", "that", "who", "which", "says", "say",
    "said", "is", "are", "was", "were", "be", "its", "his", "her", "their",
})
_HEAD_DASHES = ("\u2014", "\u2013")


def _rigor_module():
    """validation/rigor.py as the export imports it (`pipeline.` package
    paths), so this pass and the F-1 gate run the same code."""
    import sys
    from pathlib import Path
    root = str(Path(__file__).resolve().parents[2])
    if root not in sys.path:
        sys.path.insert(0, root)
    from pipeline.validation import rigor
    return rigor


def headline_evidence(build_dir, cid: str, fresh: bool):
    """(Verifier or None, state) for one card, exactly as F-1 builds them."""
    rigor = _rigor_module()
    G = rigor._mods()[0]
    rec = rigor.load_record(build_dir, cid)
    return (G.Verifier(rec) if rec else None), rigor.evidence_state(rec, fresh)


def headline_findings(title: str, summary: str, verifier, state: str) -> list[dict]:
    """F-1's confirmed findings on the head alone (E-13, E-14)."""
    rigor = _rigor_module()
    return [f for f in rigor.audit_text(title or "", summary or "", verifier,
                                        where="card", state=state)
            if f["status"] == "confirmed" and f["rule"] in ("E-13", "E-14")
            and f["message"].startswith("headline ")]


def _head_is_usable(head: str) -> bool:
    """House rules a replacement head must meet before it is audited."""
    head = (head or "").strip()
    if len(head.split()) < 3 or any(d in head for d in _HEAD_DASHES):
        return False
    try:
        from utils.prohibited_terms import find_prohibited
    except ImportError:  # pragma: no cover
        from pipeline.utils.prohibited_terms import find_prohibited  # type: ignore
    return not find_prohibited(head)


def _offending_position(head: str, findings: list[dict]) -> int | None:
    """Where in the head the first unsupported number or quotation starts."""
    import re
    bad_numbers = set()
    for f in findings:
        m = re.match(r"headline (?:states|puts) ([\d.]+)", f["message"])
        if m:
            bad_numbers.add(m.group(1))
    starts = []
    for m in grounding._NUM_RE.finditer(head):
        if grounding.norm_number(m.group(0)) in bad_numbers:
            starts.append(m.start())
    if any(f["rule"] == "E-14" for f in findings):
        starts += [m.start() for m in std._QUOTE_RE.finditer(head)]
    return min(starts) if starts else None


def _cut_offending_clause(head: str, findings: list[dict]) -> str | None:
    """The head up to the clause boundary before the first unsupported number
    or quotation, when what is left is still a head; else None."""
    from editorial.headline_guard import _CLAUSE_SPLIT
    pos = _offending_position(head, findings)
    if pos is None:
        return None
    cuts = [m.start() for m in _CLAUSE_SPLIT.finditer(head) if m.start() < pos]
    if not cuts:
        return None
    kept = head[:cuts[-1]].rstrip(" ,;:")
    words = kept.split()
    if len(words) < 4 or words[-1].lower().strip("'\"\u2018\u2019\u201c\u201d") in _HEAD_JOINERS:
        return None
    if kept.count('"') % 2 or kept.count("\u201c") != kept.count("\u201d"):
        return None
    return kept


def audit_headlines(supabase, cluster_ids: list[str], *,
                    fresh_ids: Optional[set] = None,
                    build_dir=None,
                    pre_titles: Optional[dict] = None,
                    regenerate: Optional[Callable] = None,
                    cards: Optional[dict] = None,
                    articles: Optional[dict] = None) -> dict:
    """8f.1: audit every bench head as F-1 will, and rewrite one that fails.

    `regenerate(articles, cluster_title=..., revision_notes=[...])` is the
    summarizer's single-card path (or None: no model). `pre_titles` maps a
    cluster id to its title before Stage 2. Returns counters and, per
    rewritten card, the path that fixed it.
    """
    from editorial.headline_guard import guard_headline
    out = {"checked": 0, "failing": 0, "rewritten": 0, "regenerated": 0,
           "clause_cut": 0, "pre_stage2_title": 0, "unresolved": 0,
           "regen_requests": 0, "unconfirmable": 0, "rewrites": []}
    ids = [c for c in dict.fromkeys(cluster_ids or []) if c]
    if not ids:
        return out
    build_dir = build_dir or _default_build_dir()
    cards = cards if cards is not None else _fetch_cards(supabase, ids)
    fresh_ids = fresh_ids or set()
    pre_titles = pre_titles or {}
    need_articles = []
    failing: dict[str, tuple] = {}
    for cid in ids:
        card = cards.get(cid)
        if not card or not (card.get("title") or "").strip():
            continue
        out["checked"] += 1
        rigor = _rigor_module()
        v, state = headline_evidence(build_dir, cid, cid in fresh_ids)
        if state != rigor.CONFIRMABLE:
            out["unconfirmable"] += 1
            continue
        found = headline_findings(card["title"], card.get("summary") or "", v, state)
        if found:
            failing[cid] = (v, state, found)
            need_articles.append(cid)
    out["failing"] = len(failing)
    if not failing:
        return out
    if articles is None:
        articles = _fetch_articles_for(supabase, need_articles) if regenerate else {}

    for cid, (v, state, found) in failing.items():
        card = cards[cid]
        head = card["title"]
        summary = card.get("summary") or ""
        why = "; ".join(f["message"] for f in found)
        print(f"  [headline-audit] {cid[:8]} \"{head[:80]}\": {why[:160]}")

        def passes(cand: str) -> bool:
            return (bool(cand) and cand.strip() != head.strip()
                    and _head_is_usable(cand)
                    and not headline_findings(cand, summary, v, state))

        new, path = None, None
        arts = (articles or {}).get(cid) or []
        if regenerate is not None and len(arts) >= 3:
            out["regen_requests"] += 1
            result = None
            try:
                result = regenerate(arts, cluster_title=head,
                                    revision_notes=[f"{f['rule']}: {f['message']}"
                                                    for f in found])
            except Exception as e:
                print(f"    [warn] headline regeneration raised: {e}")
            if result and not result.get("_csam_blocked") and result.get("headline"):
                cand = guard_headline(str(result["headline"]), summary)
                if passes(cand):
                    new, path = cand, "regenerated"
        if new is None:
            cand = _cut_offending_clause(head, found)
            if cand and passes(cand):
                new, path = cand, "clause_cut"
        if new is None:
            cand = (pre_titles.get(cid) or "").strip()
            if cand and passes(cand):
                new, path = cand, "pre_stage2_title"
        if new is None:
            out["unresolved"] += 1
            print("    [headline-audit] no grounded head found; left as it is, "
                  "and the export gate holds the edition on it")
            continue
        try:
            supabase.table("story_clusters").update({"title": new}).eq("id", cid).execute()
        except Exception as e:
            out["unresolved"] += 1
            print(f"    [warn] rewritten headline write failed for {cid[:8]}: {e}")
            continue
        card["title"] = new
        out["rewritten"] += 1
        out[path] += 1
        out["rewrites"].append({"id": cid, "path": path,
                                "rules": sorted({f["rule"] for f in found})})
        print(f"    [headline-audit] rewritten ({path}): \"{new[:90]}\"")
    return out


# ---------------------------------------------------------------------------
# 8d.5: the final ordering, over the bench
# ---------------------------------------------------------------------------

def bench_lift(rows: list[dict], others: list[dict]):
    """The lift that puts every genuine candidate above every non-candidate.

    Pure, so the 2026-09-09 defect has a direct test (tests/
    test_editorial_stage.py): a near-duplicate the guard removed carries the
    NEGATIVE sentinel NEAR_DUP_REMOVED_RANK and must not become the minimum
    the lift is measured from. Returns (lift, floor, low, genuine, removed);
    lift is 0 when there is nothing to lift.
    """
    removed = [r for r in rows if r.get("_near_dup_removed")
               or (r.get("rank_world") or 0) < 0]
    genuine = [r for r in rows if r not in removed]
    if not genuine or not others:
        return 0.0, 0.0, 0.0, genuine, removed
    floor = max((r.get("rank_world") or 0) for r in others)
    low = min((r.get("rank_world") or 0) for r in genuine)
    return max(0.0, (floor + 1.0) - low), floor, low, genuine, removed


def order_feed(supabase, sources, survivors: list[str], verbose: bool = True) -> int:
    """Re-run the feed ordering over the survivors and lift them clear.

    The gates here can demote a candidate. Before the bench existed, a demoted
    card simply swapped places with whatever sat at rank 36 in the raw pool: a
    cluster that was never summarized, never critiqued and never validated,
    walking into the displayed feed. Ordering the survivors and then lifting the
    whole set above every non-candidate makes "displayed is a subset of what
    Stage 2 examined" true by construction, not by hoping the gates stay gentle.
    """
    from ranker.feed_ranker import apply_feed_ordering

    res = supabase.table("story_clusters").select(
        "id,title,headline_rank,rank_world,content_type,category,source_count,"
        "sections,first_published,coverage_velocity,disaster_severity"
    ).contains("sections", ["world"]).order(
        "rank_world", desc=True).limit(POOL).execute()
    pool = res.data or []
    keep = set(survivors)
    rows = [r for r in pool if r["id"] in keep] if keep else pool
    others = [r for r in pool if r["id"] not in keep] if keep else []
    if not rows:
        return 0
    old = {r["id"]: r.get("rank_world") for r in rows}
    apply_feed_ordering(rows, sources)
    if keep and others:
        # A near-duplicate the guard just removed carries NEAR_DUP_REMOVED_RANK,
        # a NEGATIVE sentinel chosen so it sorts below every genuine rank and
        # falls out of the top-N cut. It must be excluded from the lift on both
        # sides, and the reason is arithmetic rather than tidiness.
        #
        # On 2026-09-09 it was not, and the sentinel became the minimum: floor
        # 46.04, low -1.0, so lift = 48.04 instead of the intended 0.32. Adding
        # 48.04 to a -1.0 sentinel produces +47.04, which puts the cluster the
        # guard had just REMOVED above all 65 non-candidates and ships it into
        # feed.json as row 35. The lift is meant to preserve an invariant and
        # instead it inverted one.
        lift, floor, low, genuine, removed = bench_lift(rows, others)
        if lift > 0:
            for r in genuine:
                r["rank_world"] = round((r.get("rank_world") or 0) + lift, 2)
            if verbose:
                print(f"  Bench lifted {lift:.1f} points clear of "
                      f"{len(others)} non-candidates (highest {floor:.1f}, "
                      f"lowest candidate {low:.1f})"
                      + (f"; {len(removed)} near-duplicate(s) left at their "
                         f"sentinel" if removed else ""))
    changed = 0
    for r in rows:
        new = r.get("rank_world", 0)
        if abs(new - (old.get(r["id"]) or 0)) > 0.01:
            supabase.table("story_clusters").update(
                {"rank_world": new}).eq("id", r["id"]).execute()
            changed += 1
    rows.sort(key=lambda r: r.get("rank_world", 0), reverse=True)
    if verbose:
        print(f"  Final ordering: {len(rows)} candidates, {changed} rank_world "
              f"updates. New top 5:")
        for i, r in enumerate(rows[:5], 1):
            dup = " [near-dup demoted]" if r.get("_near_dup_of") else ""
            print(f"   {i}. [{r.get('rank_world', 0):5.1f}] "
                  f"src={r.get('source_count', 0):3} "
                  f"{r.get('title', '')[:60]}{dup}")
        for r in [r for r in rows if r.get("_near_dup_of")][:5]:
            print(f"  [near-dup] demoted \"{r.get('title', '')[:55]}\" -> "
                  f"kept \"{r['_near_dup_of'][:55]}\"")
    return changed


def order_written_first(supabase, survivors: list[str], verbose: bool = True) -> int:
    """8d.7: every rule-based card ranks after every written card.

    CEO 2026-12-17. It runs after the floor (8d.6) because the floor is what
    makes a card rule-based. The survivors' own rank_world values are re-dealt
    in `written_first` order (utils/display_window.py, the one definition), so
    the bench stays exactly as far above every non-candidate as 8d.5 put it,
    and every reader of rank_world after this (the brief, the print archive,
    the export, the page) sees one order. Returns the number of rows moved.
    """
    ids = [c for c in (survivors or []) if c]
    if not ids:
        return 0
    rows: list[dict] = []
    for i in range(0, len(ids), 100):
        res = supabase.table("story_clusters").select(
            "id,title,rank_world,summary_tier").in_("id", ids[i:i + 100]).execute()
        rows.extend(res.data or [])
    moves = written_first_ranks(rows)
    for cid, rank in moves.items():
        supabase.table("story_clusters").update(
            {"rank_world": rank}).eq("id", cid).execute()
    if verbose:
        rb = sum(1 for r in rows if (r.get("summary_tier") or "") == "rule_based")
        print(f"  {rb} rule-based card(s) of {len(rows)}; {len(moves)} rank_world "
              f"value(s) re-dealt so every written card ranks first")
    return len(moves)


# ---------------------------------------------------------------------------
# The sequence
# ---------------------------------------------------------------------------

def run_stage2(supabase, sources, *,
               run_id: Optional[str] = None,
               force_resummarize: bool = False,
               run_critique: bool = True,
               on_summaries: Optional[Callable[[dict], None]] = None) -> dict:
    """8c.5 through 8f. Returns the metrics the run summary reports.

    `on_summaries` receives summarize_top50_after_rerank's updated_summaries so
    the full pipeline can sync its in-memory cluster list; the standalone
    editorial path passes nothing.
    """
    from summarizer.cluster_summarizer import (
        ensure_top50_summary_floor,
        summarize_cluster,
        summarize_top50_after_rerank,
        is_available as llm_available,
        calls_remaining,
    )

    started = time.time()
    metrics: dict = {"summary": {}, "editorial": {}, "printed": 0}
    _rigor("start_run")
    candidate_ids = select_bench(supabase)
    # The titles as they stand before 8d writes any head: the last fallback
    # of the 8f.1 headline audit.
    pre_titles: dict = {}
    if candidate_ids:
        pre_titles = {cid: (r.get("title") or "")
                      for cid, r in _fetch_cards(supabase, candidate_ids).items()}

    # 8c.6: candidate coherence. It runs BEFORE the merge, not after. Run the
    # other way round, the merge widens a cluster on purpose and the coherence
    # pass then judges the widened cluster against a modal vocabulary the
    # smaller half cannot reach: merging the Hegseth purge cluster into the
    # Pentagon polygraph cluster took it to 19 sources and the coherence pass
    # immediately removed 6 of the 8 it had just absorbed. Clean each cluster on
    # its own terms first, then decide which clean clusters are one event.
    if candidate_ids:
        print("\n[8c.6] Candidate coherence (members that share no vocabulary)...")
        try:
            from editorial.same_event import split_incoherent_candidates
            cm = split_incoherent_candidates(supabase, candidate_ids)
            metrics["coherence"] = cm
            print(f"  Trimmed {cm['trimmed']} cluster(s), {cm['removed']} members "
                  f"removed; {cm['reported']} reported not trimmed; "
                  f"{cm['abstained']} had no vocabulary to judge by")
        except Exception as e:
            print(f"  [warn] Coherence pass failed (bench unchanged): {e}")

    bench = candidate_ids or None
    entity_removed = dict((metrics.get("coherence") or {}).get("entity_removed_text") or {})
    fresh_ids: set = set()

    # 8d: the one and only LLM summarization pass.
    if llm_available() and calls_remaining() > 0:
        print("\n[8d] Candidate summarization (batched, flash)...")
        try:
            sm = summarize_top50_after_rerank(
                supabase, edition="world", limit=CANDIDATES,
                prefer_provider="gemini", force_resummarize=force_resummarize,
                candidate_ids=bench)
            metrics["summary"] = sm
            print(f"  Candidates: {sm['summarized']} summarized, "
                  f"{sm['cached']} cache hits "
                  f"({sm.get('trimmed_cached', 0)} over-cap cached summaries "
                  f"trimmed in place), {sm['skipped']} skipped (op-ed / "
                  f"<3 sources), {sm['failed']} failed")
            fresh_ids = set((sm.get("updated_summaries") or {}).keys())
            if on_summaries:
                on_summaries(sm.get("updated_summaries", {}) or {})
        except Exception as e:
            print(f"  [warn] Candidate summarization failed: {e}")
    else:
        print("\n[8d] Candidate summarization skipped (no LLM budget).")

    # 8d.1: headlines, before the ordering guards read them.
    print("\n[8d.1] Pre-order title clean (null-tier candidates)...")
    try:
        tc = ensure_top50_summary_floor(
            supabase, edition="world", limit=CANDIDATES, title_only=True,
            candidate_ids=bench)
        print(f"  Title clean: {tc['checked']} null-tier cards, "
              f"{tc['titles_cleaned']} titles normalized")
    except Exception as e:
        print(f"  [warn] Pre-order title clean failed: {e}")

    # 8d.15: same-event merge, AFTER the titles are normalized.
    #
    # It used to run at 8c.7, before summarization, on whichever outlet headline
    # the cluster happened to carry. Step 8d then overwrites every title with
    # the LLM headline, so the gate was judging one set of words while the
    # near-duplicate guard at 8d.5 and the reader saw another.
    #
    # On 2026-09-09 that cost the feed its only real duplicate pair. The gate
    # saw "Republicans kick off a 'Trumpapalooza' of a midterm convention" and
    # rejected it; replaying the SAME gate over all 595 bench pairs using the
    # 8d titles yields exactly one merge and zero false positives, and it is
    # that pair: "Republicans Kick Off First Midterm Convention in Dallas,
    # Texas" (17 sources) and "Republicans Gather in Dallas for Trump-Centered
    # Midterm Convention" (9 sources), which share no outlet at all. Instead of
    # uniting 26 sources the near-dup guard demoted one and threw its nine away.
    #
    # The gate function is unchanged. It was never too strict; it was reading
    # the wrong input.
    if candidate_ids:
        print("\n[8d.15] Same-event merge (over the normalized headlines)...")
        try:
            from editorial.same_event import merge_candidates
            mm = merge_candidates(supabase, candidate_ids)
            metrics["merge"] = mm
            if mm["merged"]:
                absorbed = set(mm["absorbed"])
                candidate_ids = [c for c in candidate_ids if c not in absorbed]
                bench = candidate_ids or None
                # Refill the bench from the pool so a merge does not cost the
                # page a story: two cards became one, and the next-ranked
                # cluster takes the freed slot.
                for cid in select_bench(supabase, verbose=False):
                    if len(candidate_ids) >= CANDIDATES:
                        break
                    if cid not in candidate_ids and cid not in absorbed:
                        candidate_ids.append(cid)
                bench = candidate_ids or None
            print(f"  Merged {mm['merged']} pair(s) of {mm['examined']} examined; "
                  f"{mm['rejected']} near miss(es) logged; bench now "
                  f"{len(candidate_ids)}")
        except Exception as e:
            print(f"  [warn] Same-event merge failed (bench unchanged): {e}")

    # 8d.2 + 8d.3.
    survivors = list(candidate_ids)
    try:
        review = review_bench(supabase, candidate_ids, run_critique=run_critique,
                              entity_removed=entity_removed, fresh_ids=fresh_ids)
        metrics["editorial"] = {k: v for k, v in review.items()
                                if k != "survivors"}
        survivors = review["survivors"]
    except Exception as e:
        print(f"  [warn] Editorial review failed (bench kept whole): {e}")
    # Counts and ids for validation/rigor.py. `fresh_ids` is what F-2 reads: a
    # card written this run must ship against a pre-truncation record.
    _ed = metrics.get("editorial") or {}
    _rigor("note_run", "stage2", {
        "candidates": len(candidate_ids or []),
        "fresh_ids": sorted(fresh_ids),
        "reviewed": bool(_ed),
        "critique_read": _ed.get("critique_read", 0),
        "critique_unread": _ed.get("critique_unread",
                                   len(candidate_ids or []) if not _ed else 0),
        "cut_sentences": _ed.get("cut_sentences", 0),
        "cuts_by_reason": _ed.get("cuts_by_reason", {}),
        "regenerated": _ed.get("regenerated", 0),
        "dropped": len(_ed.get("dropped") or []),
        "kept_failing": _ed.get("kept_failing", 0),
        "ledes_repaired": _ed.get("ledes_repaired", 0),
    })

    # 8d.5.
    try:
        print("\n[8d.5] Final feed ordering (over the candidate bench)...")
        order_feed(supabase, sources, survivors)
    except Exception as e:
        print(f"  [warn] Final feed ordering failed (keeping 8c order): {e}")

    # 8d.6: the last resort.
    print("\n[8d.6] Final-order summary floor...")
    try:
        floor = ensure_top50_summary_floor(
            supabase, edition="world", limit=CANDIDATES,
            prefer_provider="gemini",
            candidate_ids=survivors or bench)
        metrics["floor"] = floor
        print(f"  Summary floor: {floor['checked']} cards needed a summary "
              f"(null OR raw excerpt) -> {floor['resummarized']} re-summarized "
              f"(LLM), {floor['sanitized']} cleaned (rule-based), "
              f"{floor.get('raw_excerpts_replaced', 0)} raw excerpts replaced, "
              f"{floor['still_null']} still without a summary")
    except Exception as e:
        print(f"  [warn] Final-order summary floor failed: {e}")

    # 8d.7: written cards first. tests/test_feed_buildable.py refuses the data
    # commit if this did not hold, so a failure here stops the edition rather
    # than shipping a rule-based card above a written one.
    print("\n[8d.7] Written cards first (rule-based excerpts after them)...")
    try:
        order_written_first(supabase, survivors or bench or [])
    except Exception as e:
        print(f"  [warn] Written-first ordering failed: {e}")

    # 8f, first half: the grounding index, from whole bodies, before main.py
    # step 10 truncates them (rev 85, P1-4).
    try:
        gi = write_bench_index(supabase, list(dict.fromkeys(
            list(survivors or []) + list(candidate_ids or []))))
        metrics["grounding_records"] = gi
        print(f"\n[8f] Grounding index: {gi} bench record(s) from whole bodies")
    except Exception as e:
        print(f"\n[8f] [warn] grounding index failed (the export will build "
              f"one from what remains): {e}")

    # 8f.1: the headline audit, against the record 8f just wrote, with the
    # F-1 gate's own functions, before the record is printed or exported.
    def _regen_head(arts, **kw):
        if not (llm_available() and calls_remaining() > 0):
            return None
        return summarize_cluster(arts, prefer_provider="gemini", **kw)
    try:
        print("\n[8f.1] Headline audit (F-1's check, before export)...")
        ha = audit_headlines(
            supabase, list(dict.fromkeys(list(survivors or []) + list(candidate_ids or []))),
            fresh_ids=fresh_ids, pre_titles=pre_titles, regenerate=_regen_head)
        metrics["headline_audit"] = {k: v for k, v in ha.items() if k != "rewrites"}
        print(f"  Headline audit: {ha['checked']} heads read, {ha['failing']} failing, "
              f"{ha['rewritten']} rewritten ({ha['regenerated']} regenerated, "
              f"{ha['clause_cut']} clause cut, {ha['pre_stage2_title']} pre-Stage 2 "
              f"title), {ha['unresolved']} unresolved, {ha['unconfirmable']} "
              f"could not be judged")
        _rigor("note_run", "headline_audit", {
            k: ha[k] for k in ("checked", "failing", "rewritten", "regenerated",
                               "clause_cut", "pre_stage2_title", "unresolved",
                               "regen_requests", "unconfirmable")})
    except Exception as e:
        print(f"  [warn] Headline audit failed (the export gate still holds "
              f"a wrong head): {e}")

    # 8f: the record.
    try:
        print(f"\n[8f] Printing the record (permanent top-{ARCHIVE_CAP} archive)...")
        from archive.print_archive import archive_printed_edition
        by_id = {s.get("db_id"): s for s in sources if s.get("db_id")}
        pa = archive_printed_edition(
            supabase, sources_by_id=by_id,
            edition_date=datetime.now(timezone.utc).date(),
            pipeline_run_id=run_id)
        metrics["printed"] = pa.get("stories", 0)
        print(f"  Printed {pa['stories']} stories "
              f"({pa.get('threads_continued', 0)} continuing, "
              f"{pa.get('threads_new', 0)} new threads); archive "
              f"{pa.get('stats', {}).get('total_mb')} MB, "
              f"{pa.get('stats', {}).get('kb_per_day')} KB/day")
    except Exception as e:
        print(f"  [warn] Print archive failed (non-fatal): {e}")

    metrics["seconds"] = round(time.time() - started, 1)
    return metrics
