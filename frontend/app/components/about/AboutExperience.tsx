"use client";

import { useEffect, useRef, useState, useCallback } from "react";
import { createPortal } from "react-dom";
import Link from "next/link";
import LogoIcon from "../LogoIcon";
import "../../styles/onboarding.css";
import { PRODUCT_FAMILY, TRANSPARENCY_TOOLS } from "../../film/data";
import type { ProductWorld } from "../../film/data";
import BeatVoid from "./beats/BeatVoid";
import BeatSigil from "./beats/BeatSigil";
import BeatEngine from "./beats/BeatEngine";
import BeatVerdict from "./beats/BeatVerdict";
import AboutMission from "./AboutMission";
import AboutPipeline from "./AboutPipeline";
import AboutFaq from "./AboutFaq";

/* ===========================================================================
   AboutExperience — ONE interactive experience, two presentations.

   presentation="page"     → the /about route (normal scroll document + footer)
   presentation="overlay"  → first-visit dialog (portal, focus trap, scroll-snap)

   The four beats are identical in both; only the chrome differs. Replaces the
   old manifesto-vs-prologue fork and the auto-advance carousel.
   =========================================================================== */

interface Props {
  presentation: "page" | "overlay";
  onClose?: () => void;
  onComplete?: () => void;
}

function Beats({ presentation, onComplete }: { presentation: "page" | "overlay"; onComplete?: () => void }) {
  return (
    <>
      <BeatVoid />
      <BeatSigil />
      <BeatEngine />
      <BeatVerdict presentation={presentation} onComplete={onComplete} />
    </>
  );
}

export default function AboutExperience({ presentation, onClose, onComplete }: Props) {
  if (presentation === "overlay") {
    return <Overlay onClose={onClose} onComplete={onComplete} />;
  }
  return <PageExperience />;
}

/* ── Shared card grid for the suite footer ───────────────────────────────── */

function WorldGrid({ worlds }: { worlds: ProductWorld[] }) {
  return (
    <ul className="about-x__worlds">
      {worlds.map((p) => (
        <li key={p.name}>
          <Link
            href={p.href}
            className="about-x__world"
            style={{ "--acc-l": p.accentLight, "--acc-d": p.accentDark } as React.CSSProperties}
          >
            <span className="about-x__world-name">
              {p.name}
              {p.comingSoon && (
                <span className="about-x__world-soon" title={p.soonNote}>Coming soon</span>
              )}
            </span>
            <span className="about-x__world-subtitle">{p.subtitle}</span>
            <span className="about-x__world-desc">{p.desc}</span>
          </Link>
        </li>
      ))}
    </ul>
  );
}

/* ── Page presentation — the /about route ────────────────────────────────── */

function PageExperience() {
  return (
    // <main>, not <div>: the skip link targets #main-content, and the hero
    // <header> and suite <footer> inside it are then not a second banner and
    // contentinfo beside the site's own masthead and footer.
    <main id="main-content" className="about-x about-x--page">
      <Link href="/" className="pwa-back" aria-label="Back to news feed">
        <span aria-hidden="true">&larr;</span> News Feed
      </Link>

      <header className="about-x__hero">
        <div className="about-x__hero-mark"><LogoIcon size={108} animation="idle" /></div>
        <h1 className="about-x__tagline">See through the void.</h1>
        <p className="about-x__sub">Every outlet spins the same events. Void prints one front page for everyone, ranked by importance, its summaries checked against the reporting they were written from. Political lean is the outlet&rsquo;s placement; sensationalism, opinion, rigor and framing are read from the words of a full article. Scroll to see how it works.</p>
        <span className="about-x__scroll" aria-hidden="true" />
      </header>

      <Beats presentation="page" />

      {/* Page-only deep sections (not in the overlay tour). */}
      <AboutMission />
      <AboutPipeline />
      <AboutFaq />

      {/* Page-only footer: the product family + the transparency tools
          (principles now live in the FAQ). */}
      <footer className="about-x__footer">
        <h2 className="about-x__footer-h">The Void suite</h2>
        <WorldGrid worlds={PRODUCT_FAMILY} />

        <h2 className="about-x__footer-h about-x__footer-h--sub">Transparency and feedback</h2>
        <WorldGrid worlds={TRANSPARENCY_TOOLS} />
      </footer>
    </main>
  );
}

/* ── Overlay presentation — first-visit dialog ───────────────────────────── */

function Overlay({ onClose, onComplete }: { onClose?: () => void; onComplete?: () => void }) {
  const [exiting, setExiting] = useState(false);
  const [progress, setProgress] = useState(0);
  const dialogRef = useRef<HTMLDivElement>(null);
  const scrollerRef = useRef<HTMLDivElement>(null);
  const prevFocus = useRef<HTMLElement | null>(null);

  // Body scroll lock (effects run client-only; no mount gate needed).
  useEffect(() => {
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { document.body.style.overflow = prev; };
  }, []);

  const dismiss = useCallback((cb?: () => void) => {
    if (exiting) return;
    setExiting(true);
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    setTimeout(() => { prevFocus.current?.focus(); cb?.(); }, reduced ? 0 : 360);
  }, [exiting]);

  const handleSkip = useCallback(() => dismiss(onClose), [dismiss, onClose]);
  const handleComplete = useCallback(() => dismiss(onComplete), [dismiss, onComplete]);

  const nudge = useCallback((dir: 1 | -1) => {
    const s = scrollerRef.current;
    if (!s) return;
    s.scrollBy({ top: dir * s.clientHeight, behavior: "smooth" });
  }, []);

  // Focus trap + keyboard
  useEffect(() => {
    prevFocus.current = document.activeElement as HTMLElement;
    const t = setTimeout(() => dialogRef.current?.querySelector<HTMLElement>("button, a[href]")?.focus(), 100);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") { handleSkip(); return; }
      if (e.key === "ArrowDown") { e.preventDefault(); nudge(1); }
      if (e.key === "ArrowUp") { e.preventDefault(); nudge(-1); }
      if (e.key === "Tab" && dialogRef.current) {
        const f = dialogRef.current.querySelectorAll<HTMLElement>('button:not([disabled]), a[href], input, [tabindex]:not([tabindex="-1"])');
        if (!f.length) return;
        const first = f[0], last = f[f.length - 1];
        if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
        else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
      }
    };
    document.addEventListener("keydown", onKey);
    return () => { clearTimeout(t); document.removeEventListener("keydown", onKey); };
  }, [handleSkip, nudge]);

  const onScroll = useCallback(() => {
    const s = scrollerRef.current;
    if (!s) return;
    const max = s.scrollHeight - s.clientHeight;
    setProgress(max > 0 ? Math.min(1, s.scrollTop / max) : 0);
  }, []);

  if (typeof document === "undefined") return null;

  return createPortal(
    <div className={`onb${exiting ? " onb--exiting" : ""}`}>
      <div className="onb__backdrop" aria-hidden="true" onClick={handleSkip} />
      <div ref={dialogRef} role="dialog" aria-modal="true" aria-label="How Void News works" className="onb__stage">
        <div className="onb__progress" aria-hidden="true"><div className="onb__progress-fill" style={{ width: `${progress * 100}%` }} /></div>
        <button className="onb__skip" onClick={handleSkip} aria-label="Skip tour">Skip</button>

        <div className="onb__scroller" ref={scrollerRef} onScroll={onScroll}>
          <Beats presentation="overlay" onComplete={handleComplete} />
        </div>

        <button className="onb__next" onClick={() => nudge(1)} aria-label="Next section">Next &darr;</button>
      </div>
    </div>,
    document.body,
  );
}
