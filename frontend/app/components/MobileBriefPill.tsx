"use client";

import { useState } from "react";
import type { DailyBriefState } from "./DailyBrief";
import { useHeightMorph } from "../lib/useHeightMorph";
import type { EpisodeMeta } from "./AudioProvider";
import { ScaleIcon } from "./ScaleIcon";
import LogoIcon from "./LogoIcon";
import { hapticLight, hapticConfirm } from "../lib/haptics";
import { timeAgo } from "../lib/utils";
import { splitBriefParagraphs } from "../lib/briefText";
import { isUnverified, writtenAt, carriedLabel } from "../lib/verification";
import UnverifiedLabel from "./UnverifiedLabel";
import { episodeFromBrief, episodeMinutes, sameEpisode } from "../lib/episode";
import { AUDIO_ENABLED } from "../lib/audioGate";
import { opinionLensLabel } from "../lib/opinionLens";

const PlayIcon = () => (
  <svg width="11" height="13" viewBox="0 0 11 13" fill="currentColor" aria-hidden="true">
    <path d="M1 1.5v10l9-5z" />
  </svg>
);

const PauseIcon = () => (
  <svg width="10" height="12" viewBox="0 0 10 12" fill="currentColor" aria-hidden="true">
    <rect x="1" y="1" width="2.5" height="10" rx="0.5" />
    <rect x="6.5" y="1" width="2.5" height="10" rx="0.5" />
  </svg>
);

/* ---------------------------------------------------------------------------
   MobileBriefPill — Mobile skybox brief

   Promoted to skybox position (above hero). Shows TL;DR preview visible
   by default — no collapsed pill. Tap "Read more" to expand full text.
   OnAir play button integrated directly.
   --------------------------------------------------------------------------- */

function formatMobileEpTime(dateStr: string): string {
  const d = new Date(dateStr);
  const now = new Date();
  const diffDays = Math.floor((now.getTime() - d.getTime()) / (1000 * 60 * 60 * 24));
  const time = d.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", hour12: true });
  if (diffDays === 0) return time;
  if (diffDays === 1) return `Yesterday ${time}`;
  return d.toLocaleDateString("en-US", { weekday: "short" }) + " " + time;
}

export default function MobileBriefPill({ state, className }: { state: DailyBriefState; className?: string }) {
  const {
    brief, isPlaying, play, nowPlaying,
    isPlayerVisible, setPlayerVisible,
    previousEpisodes, loadEpisode,
  } = state;

  // CEO 2026-05-13: mobile brief starts collapsed so TL;DR pill + Opinion
  // pill + Top Story all fit above the fold on any mobile resolution.
  // Tap the chevron (or any pill row) to expand.
  const [isExpanded, setIsExpanded] = useState(false);
  const [episodesExpanded, setEpisodesExpanded] = useState(false);
  /* Continuity (2026-08-11): teaser <-> full brief is a remount swap, which
     used to jump the pill's height in a single frame. The height morph animates
     the container between its two natural heights while the incoming content
     fades on the same timeline — one continuous expand/collapse. */
  const { ref: morphRef, capture: captureHeight } =
    useHeightMorph<HTMLDivElement>(isExpanded, 260);

  if (!brief) return (
    <div className={`mbp${className ? ` ${className}` : ""}`} role="complementary" aria-label="Daily brief: a summary of today's top stories">
      <button
        className="mbp__pill"
        type="button"
        aria-expanded={false}
        disabled
      >
        <span className="mbp__pill-cmd">The Brief</span>
        <span className="mbp__pill-sep" aria-hidden="true">/</span>
        <span className="mbp__pill-label mbp__pill-label--loading">Loading&hellip;</span>
      </button>
    </div>
  );

  const hasAudio = !!brief.audio_url;

  // One story per paragraph, blank-line separated (see lib/briefText).
  const tldrParagraphs = splitBriefParagraphs(brief.tldr_text);
  const tldrSentences = String(brief.tldr_text).split(/(?<=[.!?])\s+/).filter(Boolean);
  // Collapsed-teaser preview (CSS clamps it to one line). Take it from the
  // FIRST paragraph so the teaser is the lead story rather than a sentence
  // that has run on into the second story.
  const tldrPreview = (tldrParagraphs[0] || String(brief.tldr_text))
    .split(/(?<=[.!?])\s+/)
    .filter(Boolean)
    .slice(0, 3)
    .join(" ");

  /* The one press, on today's broadcast. It used to be
     `if (!isPlaying) handlePlayPause()`, so while audio played the control
     showed a pause icon that did nothing at all, and while ANOTHER programme
     played it offered to pause audio it did not own. */
  /* The control speaks for TODAY'S BROADCAST, so it only shows a pause state
     while that is what is playing. On bare `isPlaying` it announced "Playing"
     over a History documentary. */
  const ownsPlayback = isPlaying && sameEpisode(nowPlaying, episodeFromBrief(brief));

  const handleOnairClick = () => {
    hapticConfirm();
    setPlayerVisible(true);
    const ep = episodeFromBrief(brief);
    if (ep) play(ep);
  };

  const pillHeadline = brief.tldr_headline || tldrSentences[0] || "Daily Brief";
  const opinionHeadline = brief.opinion_headline || (brief.opinion_text || "").split(/(?<=[.!?])\s+/)[0] || null;
  /* The lens in words on the phone too (CEO 2026-12-25): the 390px brief
     printed only a coloured rule, so the lens had no name there. */
  const lensLabel = opinionLensLabel(brief.opinion_lean);
  const hasOpinion = !!(brief.opinion_text && opinionHeadline);

  /* Collapsed pill — TL;DR teaser (headline + preview) + Opinion teaser.
     CEO 2026-05-14: filter buried inside topics dropdown, freeing room for
     a richer brief teaser. Tap anywhere to expand into full skybox brief. */
  if (!isExpanded) {
    return (
      <div ref={morphRef} className={`mbp mbp--teaser${className ? ` ${className}` : ""}`} role="complementary" aria-label="Daily brief: a summary of today's top stories">
        <button
          className="mbp__teaser"
          type="button"
          onClick={() => { hapticLight(); captureHeight(); setIsExpanded(true); }}
          aria-expanded={false}
          aria-label="Expand daily brief"
        >
          <div className="mbp__teaser-tldr">
            <span className="mbp__teaser-cmd">The Brief <span className="mbp__teaser-desc">&middot; in one read</span></span>
            <span className="mbp__teaser-hl">{pillHeadline}</span>
            {/* The head is the teaser. A one-line preview under it always
                cut mid-sentence, and Opinion's repeated the same fact a
                third time above the lead story (2026-10-17). It stays only
                as the fallback for a brief with no head. */}
            {!brief.tldr_headline && <span className="mbp__teaser-preview">{tldrPreview}</span>}
          </div>

          {hasOpinion && (
            <div className={`mbp__teaser-opinion${brief.opinion_lean ? ` mbp__teaser-opinion--${brief.opinion_lean}` : ""}`}>
              <span className="mbp__teaser-cmd mbp__teaser-cmd--opinion">Opinion <span className="mbp__teaser-desc">&middot; {lensLabel ?? "one lens"}</span></span>
              <span className="mbp__teaser-hl mbp__teaser-hl--opinion">{opinionHeadline}</span>
            </div>
          )}

          <span className="mbp__teaser-chevron" aria-hidden="true">&#9662;</span>
        </button>
      </div>
    );
  }

  return (
    <div ref={morphRef} className={`mbp mbp--skybox${className ? ` ${className}` : ""}`} role="complementary" aria-label="Daily brief: a summary of today's top stories">
      {/* Header row: branding + OnAir button */}
      <div className="mbp__header">
        <LogoIcon size={14} animation="idle" />
        <span className="mbp__cmd">The Brief</span>
        {writtenAt(brief, "tldr") && <span className="mbp__time">{timeAgo(writtenAt(brief, "tldr") as string)}</span>}
        <div className="mbp__header-actions">
          <button
            className="mbp__pill-chevron-btn"
            type="button"
            onClick={() => { hapticLight(); captureHeight(); setIsExpanded(false); }}
            aria-label="Collapse daily brief"
          >
            <span className="mbp__pill-chevron mbp__pill--open" aria-hidden="true">&#9662;</span>
          </button>
          {AUDIO_ENABLED && hasAudio && (
            <button
              className={`mbp__play${ownsPlayback ? " mbp__play--active" : ""}`}
              onClick={handleOnairClick}
              type="button"
              aria-label={ownsPlayback ? "Pause the broadcast" : "Play broadcast"}
            >
              {ownsPlayback ? <PauseIcon /> : <PlayIcon />}
              <span className="mbp__play-label">{ownsPlayback ? "Playing" : "Listen"}</span>
            </button>
          )}
        </div>
      </div>

      <p className="mbp__desc">Today&rsquo;s top stories, in one read</p>

      {/* TL;DR — full text once the pill is expanded (no inner "Read more"). */}
      {brief.tldr_headline && <h3 className="mbp__hl mbp__hl--tldr">{brief.tldr_headline}</h3>}
      {isUnverified(brief, "tldr") && <UnverifiedLabel />}
      {carriedLabel(brief, "tldr") && <p className="mbp__carried">{carriedLabel(brief, "tldr")}. Today&rsquo;s brief could not be written; this one is kept until it can.</p>}
      <div className="mbp__preview mbp__preview--tldr">
        {tldrParagraphs.map((para, i) => <p key={i}>{para}</p>)}
      </div>

      {/* Opinion — re-introduced for mobile expanded brief (CEO 2026-05-13).
          User can collapse the whole brief; in expanded state TL;DR + Opinion
          both appear so the editorial moment is one tap away. /opinion route
          still exists for the deeper read. */}
      {hasOpinion && (
        <>
          <hr className="mbp__rule" />
          <div className={`mbp__opinion${brief.opinion_lean ? ` mbp__opinion--${brief.opinion_lean}` : ""}`}>
            <span className="mbp__cmd mbp__cmd--opinion">Opinion</span>
            {lensLabel && <span className={`mbp__lens mbp__lens--${brief.opinion_lean}`}>{lensLabel}</span>}
            <p className="mbp__desc mbp__desc--opinion">The day&rsquo;s coverage, argued from one lens</p>
            {opinionHeadline && <h3 className="mbp__hl mbp__hl--opinion">{opinionHeadline}</h3>}
            {isUnverified(brief, "opinion") && <UnverifiedLabel />}
            {carriedLabel(brief, "opinion") && <p className="mbp__carried">{carriedLabel(brief, "opinion")}. Today&rsquo;s opinion could not be written; this one is kept until it can.</p>}
            <div className="mbp__preview mbp__preview--opinion">
              {splitBriefParagraphs(brief.opinion_text).map((para, i) => <p key={i}>{para}</p>)}
            </div>
          </div>
        </>
      )}

      {/* Previous episodes — starts collapsed; tap "Episodes" to reveal.
           Progressive disclosure: OnAir content hidden by default to reduce
           initial cognitive load. Users tap to explore past broadcasts. */}
      {AUDIO_ENABLED && previousEpisodes.length > 1 && (
        <>
          <hr className="mbp__rule" />
          <button
            className="mbp__prev-toggle"
            onClick={() => { hapticLight(); setEpisodesExpanded(v => !v); }}
            type="button"
            aria-expanded={episodesExpanded}
            aria-label={episodesExpanded ? "Hide episodes" : "Show episodes"}
          >
            <span className="mbp__prev-label">Episodes ({previousEpisodes.length - 1})</span>
            <span className={`mbp__prev-arrow${episodesExpanded ? " mbp__prev-arrow--open" : ""}`}>&#9656;</span>
          </button>
          <div className={`mbp__expand${episodesExpanded ? " mbp__expand--open" : ""}`}>
            <div className="mbp__expand-inner">
              <div className="mbp__episodes">
                {previousEpisodes.filter(ep => ep.audio_url).map((ep) => {
                  const isCurrent = brief?.audio_url === ep.audio_url;
                  const dur = episodeMinutes(ep.audio_duration_seconds);
                  return (
                    <button
                      key={ep.id}
                      className={`mbp__ep${isCurrent ? " mbp__ep--current" : ""}`}
                      onClick={() => { if (!isCurrent) { hapticConfirm(); loadEpisode(ep); } }}
                      type="button"
                      disabled={isCurrent}
                    >
                      <span className="mbp__ep-time">{formatMobileEpTime(ep.created_at)}</span>
                      <span className="mbp__ep-hl">{ep.tldr_headline || "Daily Brief"}</span>
                      {dur && <span className="mbp__ep-dur">{dur}m</span>}
                      {isCurrent && <span className="mbp__ep-badge">Now</span>}
                    </button>
                  );
                })}
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
