"use client";

import { FEED_DISPLAYED } from "../../lib/feedConfig";
import Link from "next/link";
import { useReveal } from "./useReveal";
import { FULL_TEXT_WORDS } from "../../lib/leanBounds";

/* ---------------------------------------------------------------------------
   About — "What void is, and is not." A compact, honest FAQ. Covers the fixed
   principles (no personalization, no account, free to read, every score traces
   to words) plus the honest limits (experimental, rule-based, not a human board
   and not an AI judge). Replaces the old footer principles list so the same
   promise is never printed twice on the page.
   --------------------------------------------------------------------------- */

const QA = [
  {
    q: "Does Void learn what I like?",
    a: `No. There is no personalization. The same ${FEED_DISPLAYED} stories, in the same order, for every reader. A front page, not a feed.`,
  },
  {
    q: "Do I need an account?",
    a: "No account, no login, no cookies that follow you. Nothing about you is collected, profiled, or sold.",
  },
  {
    q: "What does it cost?",
    a: "The daily edition is free to read. No paywall, no tracking, no feed tuned to you.",
  },
];

export default function AboutFaq() {
  const { rootRef, register } = useReveal<HTMLElement>();

  return (
    <section className="about-sec about-sec--faq" ref={rootRef} aria-labelledby="about-faq-h">
      <p className="about-sec__eyebrow" ref={register(0)} style={{ opacity: 0 }}>What Void is, and is not</p>
      <h2 id="about-faq-h" className="about-sec__h" ref={register(1)} style={{ opacity: 0 }}>
        A few things, said plainly.
      </h2>

      <dl className="faq">
        {QA.map((item, i) => (
          <div className="faq__item" key={item.q} ref={register(2 + i)} style={{ opacity: 0 }}>
            <dt className="faq__q">{item.q}</dt>
            <dd className="faq__a">{item.a}</dd>
          </div>
        ))}

        <div className="faq__item" ref={register(2 + QA.length)} style={{ opacity: 0 }}>
          <dt className="faq__q">Can I check a bias score?</dt>
          <dd className="faq__a">
            Yes. Political lean is the outlet&rsquo;s placement on the left-right axis. Sensationalism, opinion,
            factual rigor and framing are read from the article&rsquo;s own words once it runs to{" "}
            {FULL_TEXT_WORDS}{" "}words; a shorter article carries fixed default scores on those four.{" "}
            <Link href="/sources#methodology" className="faq__link">Read the methodology</Link>.
          </dd>
        </div>

        <div className="faq__item" ref={register(3 + QA.length)} style={{ opacity: 0 }}>
          <dt className="faq__q">Are the summaries checked?</dt>
          <dd className="faq__a">
            Partly. Figures of two digits or more and quotations of four words or more are checked against
            the articles a summary was written from, and a sentence the check finds wrong is cut before the
            edition runs. Single-digit and spelled-out numbers, and claims with no figure or quotation, are
            not checked. It is a check on figures and quotations, not on every claim.{" "}
            <Link href="/standards" className="faq__link">What is checked</Link>.
          </dd>
        </div>

        <div className="faq__item" ref={register(3 + QA.length)} style={{ opacity: 0 }}>
          <dt className="faq__q">Is a person deciding what I see?</dt>
          <dd className="faq__a">
            No human editorial board picks the stories, and no AI decides what leads. The order of the feed, how
            stories are grouped, and every bias score all come from fixed rules that run the same way for every
            reader, and each score shows its work. The only place we use AI is to write the words: the short summary
            under each story and the daily brief, and it is told to use only what the source articles say. The rules
            are open, imperfect, and improving.
          </dd>
        </div>
      </dl>
    </section>
  );
}
