import { excerptView } from "../lib/excerpt";

/* ---------------------------------------------------------------------------
   SourceExcerpt: a card with no summary Void wrote prints one sentence from
   one source, as that outlet's words (CEO 2026-12-17, lib/excerpt.ts). A
   small "From <Outlet>" label, then the sentence in quotation marks. Rendered
   inside the surface's own summary element, so it inherits that surface's
   measure and clamp; it only adds the label and the quotation.
   --------------------------------------------------------------------------- */

export default function SourceExcerpt({
  summary,
  summaryKind,
  excerptOutlet,
}: {
  summary?: string | null;
  summaryKind?: string | null;
  excerptOutlet?: string | null;
}) {
  const ex = excerptView({ summary, summaryKind, excerptOutlet });
  if (!ex) return null;
  return (
    <>
      <span className="source-excerpt__from">{ex.from}</span>{" "}
      <span className="source-excerpt__text">{ex.quoted}</span>
    </>
  );
}
