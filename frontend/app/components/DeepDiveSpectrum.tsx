"use client";

import { useMemo } from "react";
import "../styles/bench.css";
import Bench, { type BenchSource } from "./Bench";
import { outletVotes } from "../lib/outletVotes";
import type { WingCounts } from "../lib/biasColors";
import type { LeanRationale } from "../lib/types";

/* ---------------------------------------------------------------------------
   DeepDiveSpectrum — the Deep Dive's lean panel.

   Since 2026-09-21 this is a thin wrapper: it filters the rows that were never
   measured and hands the rest to the Bench, which draws one mark per source in
   the column of the lean rung that source sits on.

   What it used to be, and why that went: a kernel density estimate over the
   0-100 lean axis, drawn as an ink wave with favicon pins strung along a line
   beneath it, plus an amber plumb line at the tier-weighted mean. Three things
   were wrong with it.

   The distribution is not continuous. The engine anchors every article on its
   outlet's baseline and moves it by what the text does, so 74% of measured
   articles land EXACTLY on one of the seven baselines and 87% within two
   points. A KDE over seven spikes paints hills between them that no article
   stands on, and the reader cannot count anything off a smoothed curve.

   The plumb line answered the wrong question. A mean returns the empty middle
   of a bimodal roster: 7 left / 2 centre / 8 right and 0 left / 11 centre /
   2 right both come out near 50, so a hollow centre and a genuine consensus
   drew the same line in the same place.

   And the pins were a second, disagreeing view of the same numbers: they sat
   at continuous lean positions on a strip under a curve, so nothing in the
   panel could be read as a count.

   The props are unchanged apart from the retired `aggregateLean`, which fed
   the plumb line and nothing else.
   --------------------------------------------------------------------------- */

export interface DeepDiveSpectrumSource {
  name: string;
  articleUrl: string;
  sourceUrl: string;
  tier: string;
  politicalLean: number;
  /** Factual rigor score 0-100 (from bias_scores) */
  factualRigor?: number;
  /** Raw confidence 0-1 from pipeline */
  confidence?: number;
  /** The article's own headline, where the calling surface carries one. */
  headline?: string;
  /** The engine did not measure this article's lean. Its stored value is 50,
   *  so it must not be placed on a column: see the filter below. */
  leanUnscored?: boolean;
  /** How the engine placed this article (outlet baseline, the points the
   *  words moved it, the words). Shown on the Bench mark's card. */
  leanRationale?: LeanRationale;
  /** True: a text reading is stored. False: none is, so the article sits on
   *  the outlet's record alone. Undefined: the surface does not carry it
   *  (an archived story), and the card says nothing either way. */
  leanRead?: boolean;
}

interface DeepDiveSpectrumProps {
  /** EVERY article row, not one per source: the outlet vote happens here
      (lib/outletVotes.ts), by the same rule the pipeline counted the card's
      histogram with. A caller that deduplicates first keeps an arbitrary
      article per outlet, which is how the Bench and the card came to print
      different words. */
  sources: DeepDiveSpectrumSource[];
  /** The story's own histogram, the one the card prints from. When it is a
      per-outlet histogram the Bench prints ITS word, so the two cannot
      differ by construction; the gate asserts the columns agree with it. */
  spread?: WingCounts | null;
  /** Mount already-drawn: no entrance choreography. Used where a parent owns
      the one continuous open motion (the inline Deep Dive accordion). */
  settled?: boolean;
  /** The story's stored per-outlet histogram, far left to far right, for a
      page that carries fewer outlets than the story (the shared Deep Dive of
      a capped archive row). The Bench counts its columns from it. */
  storedCounts?: number[] | null;
  /** How many of the story's outlets this surface carries, when it is not
      all of them. */
  listed?: { shown: number; total: number };
  /** State-affiliated outlets named by the caller, for a payload that does
      not carry `lean_state_outlets` (a printed archive row). */
  stateOutlets?: readonly string[];
}

export default function DeepDiveSpectrum({
  sources: allSources,
  spread = null,
  settled = false,
  storedCounts = null,
  listed,
  stateOutlets,
}: DeepDiveSpectrumProps) {
  /* One filter, in the one component that places sources on the ladder. An
     article whose lean was never measured carries the stored 50, so seating it
     in the centre column is a count of a reading nobody took, and enough of
     them build a centre spike out of nothing: 595 of the 737 rows on the
     2026-09-20 export were unmeasured. It is still a source that covered the
     story, so it keeps its place in the roster, the source count and the tier
     breakdown, and the Bench says out loud how many are being held back. */
  /* CEO decision 1: the pipeline names the story's state-affiliated outlets
     (`lean_state_outlets`); they leave the columns for their own rung. */
  const stateNames = useMemo(
    () => new Set([...(spread?.leanStateOutlets ?? []), ...(stateOutlets ?? [])]
      .map((n) => n.toLowerCase().trim())),
    [spread, stateOutlets],
  );

  const voted = useMemo<BenchSource[]>(
    () =>
      outletVotes(allSources).map(({ row: s, lean, articles }) => ({
        name: s.name,
        articleUrl: s.articleUrl,
        tier: s.tier,
        /* The outlet's position: the mean of its measured articles here. */
        politicalLean: lean,
        articles,
        headline: s.headline,
        /* Carried through, not dropped. This component declared `confidence`
           on its props and never read it, so a mark placed from a headline
           and one read off a full article drew identically. */
        confidence: s.confidence,
        state: stateNames.has(s.name.toLowerCase().trim()),
        /* The working of the article the mark links to (P1-13). */
        articleLean: s.politicalLean,
        leanRationale: s.leanRationale,
        leanRead: s.leanRead,
      })),
    [allSources, stateNames],
  );
  const measured = useMemo(() => voted.filter((v) => !v.state), [voted]);
  const stateSources = useMemo(() => voted.filter((v) => v.state), [voted]);

  /* Outlets that covered the story and were never measured on any article. */
  const unscoredCount = useMemo(() => {
    const placed = new Set(voted.map((m) => m.name.toLowerCase().trim()));
    const all = new Set(allSources.map((s) => s.name.toLowerCase().trim()));
    let n = 0;
    for (const k of all) if (!placed.has(k)) n += 1;
    return n;
  }, [allSources, voted]);

  return (
    <Bench
      sources={measured}
      unscoredCount={unscoredCount}
      stateSources={stateSources}
      storySpread={spread?.leanVote === "outlet" ? spread : null}
      settled={settled}
      storedCounts={storedCounts}
      listed={listed && listed.shown < listed.total ? listed : undefined}
    />
  );
}
