"use client";

import { useState } from "react";
import type { Story } from "../lib/types";
import Sigil from "./Sigil";
import { storyShapeLabel } from "../lib/biasColors";
import MobilePerspectivePeek from "./MobilePerspectivePeek";
import { hapticLight, hapticMedium } from "../lib/haptics";
import { BASE_PATH } from "../lib/utils";
import CardSummary from "./CardSummary";
import { useInView } from "../lib/sharedObserver";
import { withheldSummaryLine } from "../lib/summaryHygiene";
import SourceExcerpt from "./SourceExcerpt";
import { excerptView } from "../lib/excerpt";

interface MobileStoryCardProps {
  story: Story;
  index: number;
  onStoryClick?: (story: Story, rect: DOMRect) => void;
  globalIndex?: number;
  kbdFocused?: boolean;
  /** "hero" = lead story with summary; "compact" = headline + inline Sigil only */
  variant?: "hero" | "compact";
  /** v3 (2026-05-14): when true, this hero is one of a co-equal twin pair.
      Since 2026-08-06 this only adds a screen-reader-only "Top story" cue
      (the visual badge was removed; the accented divider carries the signal). */
  twin?: boolean;
}

/* ---------------------------------------------------------------------------
   MobileStoryCard — Space-efficient mobile card

   Hero: headline (Playfair) + xl Sigil (72px) + summary (text-only — image
         removed per CEO 2026-05-13).
   Compact: headline + inline sm Sigil (40px) + (optional) category row
   Phase 3 redesign: Sigil promoted as primary bias indicator (mixed hierarchy).
   --------------------------------------------------------------------------- */

export default function MobileStoryCard({
  story, index, onStoryClick, globalIndex, kbdFocused, variant = "compact", twin = false,
}: MobileStoryCardProps) {
  const [cardRef, visible] = useInView<HTMLElement>();
  const [showPerspectivePeek, setShowPerspectivePeek] = useState(false);
  const [longPressTimerRef, setLongPressTimerRef] = useState<NodeJS.Timeout | null>(null);

  const isHero = variant === "hero";

  /* One tab stop per card (audit 2 F10). The Sigil leaves the Tab order, so
     the link says what the Sigil would have: the card's coverage word and its
     source count, from the same rule the Sigil prints (storyShapeLabel). The
     Deep Dive it opens carries the full reading; the label legend sits in
     the feed header. */
  const coverage = storyShapeLabel(story.sigilData.biasSpread, !!story.sigilData.unscored);
  const linkName = `Open deep dive for: ${story.title}. Coverage: ${coverage.text}. ${story.sigilData.sourceCount} sources.`;

  const handleSigilPointerDown = () => {
    const timer = setTimeout(() => {
      hapticMedium();
      setShowPerspectivePeek(true);
    }, 500);
    setLongPressTimerRef(timer);
  };

  const handleSigilPointerUp = () => {
    if (longPressTimerRef) {
      clearTimeout(longPressTimerRef);
      setLongPressTimerRef(null);
    }
  };

  return (
    <article
      ref={cardRef}
      data-story-index={globalIndex}
      data-story-id={story.id}
      className={`msc msc--${variant}${twin ? " msc--twin" : ""}${isHero ? " anim-cold-open-hero" : " anim-stagger"}${!isHero && visible ? " anim-stagger--visible" : ""}${kbdFocused ? " story-card--kbd-focus" : ""}`}
      style={{ animationDelay: isHero ? "0ms" : `${Math.min(index * 40, 200)}ms` }}
    >
      {/* Stretched link covers entire card. Progressive enhancement: a real
          <a href> when the story is archived (crawlable, copy-link); plain tap
          still opens the full-page Deep Dive via preventDefault. Archive miss
          falls back to the button. The long-press Sigil peek is unaffected —
          it lives on the inner Sigil wrapper, not this overlay. */}
      {story.permalink ? (
        <a
          href={`${BASE_PATH}${story.permalink}`}
          className="story-card__stretch-link"
          aria-label={linkName}
          onClick={(e) => {
            if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
            e.preventDefault();
            hapticLight();
            onStoryClick?.(story, cardRef.current?.getBoundingClientRect() ?? new DOMRect());
          }}
          onKeyDown={(e) => {
            if (e.key === " ") {
              e.preventDefault();
              hapticLight();
              onStoryClick?.(story, cardRef.current?.getBoundingClientRect() ?? new DOMRect());
            }
          }}
        />
      ) : (
        <button
          type="button"
          className="story-card__stretch-link"
          aria-label={linkName}
          onClick={() => {
            if (cardRef.current && onStoryClick) {
              hapticLight();
              onStoryClick(story, cardRef.current.getBoundingClientRect());
            }
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              hapticLight();
              onStoryClick?.(story, new DOMRect());
            }
          }}
        />
      )}

      {isHero ? (
        /* Hero layout: headline + xl Sigil (72px, Phase 3) + summary.
           Text-only per CEO 2026-05-13 — no photograph. The Sigil + Playfair
           headline carry the editorial moment. */
        <>
          {/* Visual "Top Story" badge removed 2026-08-06 — the accented
              "Today's Top Stories" divider + position now carry the signal,
              so the per-card badge was a redundant third marker. The semantic
              cue is preserved for assistive tech only. */}
          {twin && <span className="sr-only">Top story. </span>}
          {/* Hero headline is page <h1> when this card is rank 0 (the
              feed's top story on mobile). Falls back to <h2> for any other
              "hero" usage. UAT 2026-05-13 P0-5 — zero-<h1> page outline. */}
          {/* The phone's leads wear the compact card's anatomy (2026-12-06):
              head at full measure, a hairline, one slug line, then the
              summary. The 72px dial in a margin column beside them gave the
              two leads different text widths (the column was as wide as each
              caption) and a narrower summary than every card below. Only the
              headline size marks the rank now. */}
          {(() => {
            const Head = globalIndex === 0 ? "h1" : "h2";
            return (
              <Head className="msc__headline msc__headline--compact msc__headline--hero">
                <span>{story.title}</span>
                <div
                  className="msc__sigil-wrapper"
                  onPointerDown={handleSigilPointerDown}
                  onPointerUp={handleSigilPointerUp}
                  onPointerLeave={handleSigilPointerUp}
                >
                  <Sigil data={story.sigilData} size="sm" instant tabbable={false} />
                </div>
              </Head>
            );
          })()}
          {story.summary?.trim() && excerptView(story) && (
            <p className="msc__summary msc__summary--compact msc__summary--hero source-excerpt"><SourceExcerpt {...story} /></p>
          )}
          {story.summary?.trim() && !excerptView(story) && <p className="msc__summary msc__summary--compact msc__summary--hero"><CardSummary text={story.summary} max={140} /></p>}
          {!story.summary?.trim() && story.summaryWithheld && (
            <p className="msc__summary msc__summary--compact story-card__summary--withheld">
              {withheldSummaryLine(story.source.count)}
            </p>
          )}
          {!story.summary?.trim() && !story.summaryWithheld && (
            <p className="msc__summary msc__summary--compact msc__summary--pending">
              {story.source.count} source{story.source.count !== 1 ? 's' : ''} covering this story
            </p>
          )}
        </>
      ) : (
        /* Compact layout: headline + inline sm Sigil (40px) + (optional) category row.
           Phase 3: Sigil now sits inline with the headline as the primary
           bias signal. The lean-dot row only renders when needed:
             - story.sigilData.unscored (need explicit "unscored" label since
               the Sigil renders gray and the absence of color carries no signal)
             - story.category present (so the row has companion content) */
        <>
          <h3 className="msc__headline msc__headline--compact">
            <span>{story.title}</span>
            <div
              className="msc__sigil-wrapper"
              onPointerDown={handleSigilPointerDown}
              onPointerUp={handleSigilPointerUp}
              onPointerLeave={handleSigilPointerUp}
            >
              <Sigil data={story.sigilData} size="sm" instant tabbable={false} />
            </div>
          </h3>
          {(story.sigilData.unscored || story.category) && (
            <div className="msc__sigil-row">
              {story.sigilData.unscored && (
                <>
                  <span
                    className="msc__lean-dot"
                    style={{ "--lean-dot-color": undefined } as React.CSSProperties}
                    aria-hidden="true"
                  />
                  <span className="msc__lean-label">unscored</span>
                </>
              )}
              {/* Category removed: cut from compact cards per Kill List.
                 Pure metadata noise on a compact card. (Filter UI was also
                 removed in 2026-05-15 redesign — no client-side filtering.) */}
            </div>
          )}
          {story.summary?.trim() && excerptView(story) && (
            <p className="msc__summary msc__summary--compact source-excerpt"><SourceExcerpt {...story} /></p>
          )}
          {story.summary?.trim() && !excerptView(story) && <p className="msc__summary msc__summary--compact"><CardSummary text={story.summary} max={95} /></p>}
        </>
      )}

      {/* Long-press Sigil → Perspective Peek Modal (mobile only) */}
      {showPerspectivePeek && (
        <div className="msc__modal-backdrop" onClick={() => setShowPerspectivePeek(false)}>
          <div className="msc__modal-content">
            <MobilePerspectivePeek
              story={story}
              onClose={() => setShowPerspectivePeek(false)}
              onOpenDeepDive={() => {
                setShowPerspectivePeek(false);
                if (cardRef.current && onStoryClick) {
                  onStoryClick(story, cardRef.current.getBoundingClientRect());
                }
              }}
            />
          </div>
        </div>
      )}
    </article>
  );
}
