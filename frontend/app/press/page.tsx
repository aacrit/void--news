import type { Metadata } from "next";
import Link from "next/link";
import { FEED_DISPLAYED } from "../lib/feedConfig";
import { SITE_URL, pageMetadata, sectionTitle } from "../lib/siteMeta";
import { BASE_PATH } from "../lib/utils";
import CopyButton from "./CopyButton";
import "../styles/prose-page.css";
import "../privacy/privacy.css";
import "./press.css";
import { ROSTER_SOURCES_TEXT, ROSTER_COUNTRIES } from "../lib/rosterConfig";
import { FULL_TEXT_WORDS } from "../lib/leanBounds";
import { getWeeklyIssues } from "../lib/weeklyIssues";
import { argumentCadence } from "../lib/weeklyAudio";
import { issueLabel } from "../weekly/format";

export const metadata: Metadata = pageMetadata({
  title: sectionTitle("Press"),
  description:
    "Press room for Void News: one shared daily edition, the same for every reader, its summaries checked against the reporting they were written from. Boilerplate, facts, programmes, brand assets, and contacts for journalists.",
  path: "/press/",
});

/* The feed size in prose. The press boilerplate said "fifty" for two weeks
   after the feed became twenty, under a heading telling journalists to copy
   it as written. Every count on this page now comes from feed.json; this is
   the word form of the same number. */
const ONES = [
  "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
  "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen",
  "seventeen", "eighteen", "nineteen",
];
const TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"];
function numberWord(n: number): string {
  if (!Number.isInteger(n) || n < 0 || n > 99) return String(n);
  if (n < 20) return ONES[n];
  const rest = n % 10;
  return rest ? `${TENS[Math.floor(n / 10)]}-${ONES[rest]}` : TENS[Math.floor(n / 10)];
}

/* The boilerplate leads with what Void does that a reader can check: one
   edition for everyone, and summaries checked against the articles they
   were written from. Until 2026-12 it led
   with "scores every story on six axes" and "every score carries a written
   explanation". Political lean has been the outlet's placement since
   2026-11-04, and the other axes are read from the words only at
   FULL_TEXT_WORDS or more, so that sentence described an engine Void does not
   run. The verification line is scoped on purpose, because E-13 reads
   figures of two digits or more (grounding.numbers_in: "3 people" and "three
   people" yield nothing; "a 30km stretch" is 30 since 2026-12-07) and E-14 quotations of four
   words or more. A short surface says only that the summaries are checked;
   a long one gives that scope (tests/test_engine_health.py 4c). */
const BOILER_SHORT =
  `Void News is an independent daily news reader that publishes one shared edition of the ${FEED_DISPLAYED} most important stories, the same for every reader, drawn from ${ROSTER_SOURCES_TEXT} sources across ${ROSTER_COUNTRIES} countries. Before it publishes, its summaries are checked against the articles they were written from: figures of two digits or more and quotations of four words or more, not every claim.`;

const BOILER_LONG =
  `Void News is an independent daily news reader. Once a day it gathers reporting from ${ROSTER_SOURCES_TEXT} sources across ${ROSTER_COUNTRIES} countries, groups the coverage of each event, and ranks the ${numberWord(FEED_DISPLAYED)} most important stories into one edition, in the same order for every reader. There are no accounts, no trackers, and no personalized feed.\n\nEach story's summary is written from the articles that cover it. Figures of two digits or more and quotations of four words or more are checked against the source articles, and a sentence the check finds wrong is cut before the edition runs. Single-digit and spelled-out numbers, and claims with no figure or quotation, are not checked: it is a check on figures and quotations, not on every claim.\n\nEach story also shows who covered it. Every rated outlet is placed on a seven-point left-right roster and its articles take that placement; their words do not move it. Sensationalism, opinion versus reporting, factual rigor and framing are read from an article's own words once it runs to ${FULL_TEXT_WORDS} words. Void News is an independent product of Void, with no outside investors, published at news.voidvision.org.`;

/* The three programmes. Feed addresses are absolute because they are meant
   to be pasted into a podcast app. The cadence and the shape of each show
   are the facts here; no episode counts, nothing that goes stale. */
const PROGRAMMES = [
  {
    title: "On Air",
    cadence: "Daily",
    line:
      "The day's top stories read for the ear by two anchors, then the Opinion, in under fifteen minutes.",
    feed: `${SITE_URL}/podcast-world.xml`,
    href: "/onair",
    section: "On Air",
  },
  {
    title: "The Argument",
    cadence: argumentCadence(getWeeklyIssues(), issueLabel),
    line:
      "The audio edition of Weekly. The week's cover story, then the two columnists who disagree about it, reading their own published words.",
    feed: `${SITE_URL}/podcast-weekly.xml`,
    href: "/weekly",
    section: "Weekly",
  },
  {
    title: "History",
    cadence: "One event per episode",
    line:
      "What happened, who said what at the time, and how the accounts still differ. Read from the written record, every claim sourced.",
    feed: `${SITE_URL}/podcast-history.xml`,
    href: "/history",
    section: "History",
  },
];

export default function PressPage() {
  return (
    <article className="press">
      <Link href="/" className="pwa-back" aria-label="Back to news feed">
        <span aria-hidden="true">&larr;</span> News feed
      </Link>

      {/* ── Masthead ─────────────────────────────────────────────────────── */}
      <header className="press__hdr">
        <p className="press__eyebrow">Void News / Press room</p>
        <img
          className="press__wordmark press__wordmark--light"
          src={`${BASE_PATH}/brand/logos/void-news-horizontal-color.svg`}
          alt="Void News"
          width={546}
          height={120}
        />
        <img
          className="press__wordmark press__wordmark--dark"
          src={`${BASE_PATH}/brand/logos/void-news-horizontal-reversed.svg`}
          alt="Void News"
          width={546}
          height={120}
          aria-hidden="true"
        />
        <h1 className="press__positioning">
          One shared edition of the day&rsquo;s news, the same for every
          reader, its summaries checked against the reporting they were
          written from.
        </h1>
        <p className="press__lede">
          The same stories, in the same order, for every reader. This page is
          for journalists, editors, and researchers. What is checked, and
          what is not, is set out on <Link href="/standards">/standards</Link>.
          Ask us anything.
        </p>
      </header>

      {/* ── Fast facts ───────────────────────────────────────────────────── */}
      <section className="press-block" aria-labelledby="press-facts">
        <p className="press-kicker">
          <span className="press-kicker__n">01</span> At a glance
        </p>
        <h2 id="press-facts" className="press-vh">
          Fast facts
        </h2>
        <div className="press-ledger" aria-label="Void News at a glance">
          <div className="press-stat">
            <div className="press-stat__n">{ROSTER_SOURCES_TEXT}</div>
            <div className="press-stat__l">Sources, across three credibility tiers</div>
          </div>
          <div className="press-stat">
            <div className="press-stat__n">158</div>
            <div className="press-stat__l">Countries represented in the feed</div>
          </div>
          <div className="press-stat">
            <div className="press-stat__n">7</div>
            <div className="press-stat__l">Rungs on the roster that places outlets left to right</div>
          </div>
          <div className="press-stat">
            <div className="press-stat__n">{FEED_DISPLAYED}</div>
            <div className="press-stat__l">Stories in one daily edition</div>
          </div>
          <div className="press-stat">
            <div className="press-stat__n">1&times;</div>
            <div className="press-stat__l">Published once a day, the same for everyone</div>
          </div>
          <div className="press-stat">
            <div className="press-stat__n">$0</div>
            <div className="press-stat__l">Free to read. No paywall, no trackers, no accounts</div>
          </div>
        </div>
      </section>

      {/* ── Boilerplate ──────────────────────────────────────────────────── */}
      <section className="press-block" aria-labelledby="press-boiler-h">
        <p className="press-kicker">
          <span className="press-kicker__n">02</span> For the record
        </p>
        <h2 id="press-boiler-h">Boilerplate</h2>
        <p className="press-boiler__hint">
          Approved language for editors and reporters. Copy it as written.
        </p>

        <div className="press-boiler">
          <div className="press-boiler__head">
            <p className="press-boiler__label">Short</p>
            <CopyButton text={BOILER_SHORT} />
          </div>
          <p>{BOILER_SHORT}</p>
        </div>

        <div className="press-boiler">
          <div className="press-boiler__head">
            <p className="press-boiler__label">Long</p>
            <CopyButton text={BOILER_LONG} />
          </div>
          {/* Rendered from the same string the button copies, so the text on
              the page and the text on the clipboard cannot disagree. */}
          {BOILER_LONG.split("\n\n").map((para) => (
            <p key={para.slice(0, 24)}>{para}</p>
          ))}
        </div>
      </section>

      {/* ── What you can cite ────────────────────────────────────────────── */}
      <section className="press-block" aria-labelledby="press-cite-h">
        <p className="press-kicker">
          <span className="press-kicker__n">03</span> Verified and quotable
        </p>
        <h2 id="press-cite-h">What you can cite</h2>
        <p>
          These are the plain facts about how Void News works. Every one is
          documented, and most are visible in the product itself.
        </p>
        <ul className="press-cite">
          <li>
            One shared edition of {FEED_DISPLAYED} stories, ranked once a day in the same
            order for every reader. No accounts, no personalization.
          </li>
          <li>
            Figures of two digits or more and quotations of four words or
            more in each story&rsquo;s summary are checked against the
            articles it was written from, and a sentence the check finds wrong
            is cut before the edition runs. Single-digit and spelled-out
            numbers, and claims with no figure or quotation, are not checked.
            See <Link href="/standards">/standards</Link>.
          </li>
          <li>
            Political lean is the outlet&rsquo;s placement on a seven-point
            left-right roster. An article&rsquo;s words do not move it.
          </li>
          <li>
            Sensationalism, opinion versus reporting, factual rigor and framing
            are read from an article&rsquo;s own words once it runs to{" "}
            {FULL_TEXT_WORDS} words. A shorter article carries fixed default
            scores on those axes.
          </li>
          <li>
            A published source roster of {ROSTER_SOURCES_TEXT} outlets across three
            credibility tiers and {ROSTER_COUNTRIES} countries. See{" "}
            <Link href="/sources">/sources</Link>.
          </li>
          <li>
            The full methodology, including which signals each axis reads. See{" "}
            <Link href="/sources#methodology">/sources</Link>.
          </li>
        </ul>
      </section>

      {/* ── How the method works ─────────────────────────────────────────── */}
      <section className="press-block" aria-labelledby="press-method-h">
        <p className="press-kicker">
          <span className="press-kicker__n">04</span> The method, plainly
        </p>
        <h2 id="press-method-h">How the bias read works</h2>
        <p>
          This is the part journalists ask about, so here it is plainly. Void&rsquo;s
          bias read has six axes, all set by written rules. Only one
          of them, political lean, decides where a story sits from left to
          right, and it is not read from the article at all. The full
          methodology is published at{" "}
          <Link href="/sources#methodology">/sources</Link>.
        </p>

        <div className="press-callout">
          <strong>
            Political lean is the outlet&rsquo;s placement, not a reading of the
            article.
          </strong>{" "}
          Every article takes its outlet&rsquo;s place on the left-right axis.
          We tested whether our language analysis could tell a left-leaning
          outlet&rsquo;s report of an event from a right-leaning outlet&rsquo;s
          report of the same event, and it did no better than chance, so the
          words no longer move the lean. An outlet we have not placed on the
          axis does not vote on which way a story leans. Sensationalism,
          opinion, factual rigor and framing are still read from the
          article&rsquo;s own words, once it runs to {FULL_TEXT_WORDS} words.
          A shorter article carries fixed default scores on those four.
        </div>

        <div
          className="press-spectrum"
          aria-label="Political lean spectrum: left is blue, center is green, right is red"
        >
          <div className="press-spectrum__bar" aria-hidden="true">
            <i style={{ flex: 1, background: "var(--bias-left)" }} />
            <i
              style={{
                flex: 1,
                background:
                  "linear-gradient(90deg, var(--bias-left), var(--bias-center))",
              }}
            />
            <i style={{ flex: 1, background: "var(--bias-center)" }} />
            <i
              style={{
                flex: 1,
                background:
                  "linear-gradient(90deg, var(--bias-center), var(--bias-right))",
              }}
            />
            <i style={{ flex: 1, background: "var(--bias-right)" }} />
          </div>
          <div className="press-spectrum__scale">
            <span>Left</span>
            <span>Center-left</span>
            <span>Center</span>
            <span>Center-right</span>
            <span>Right</span>
          </div>
        </div>

        <div className="press-axes">
          <div className="press-axis">
            <div className="press-axis__n">Axis 1</div>
            <h3>Political lean</h3>
            <p>
              Left to right placement of the outlet that published the story.
              The article&rsquo;s own language does not move it.
            </p>
          </div>
          <div className="press-axis">
            <div className="press-axis__n">Axis 2</div>
            <h3>Sensationalism</h3>
            <p>Measured, or reaching for the reader&rsquo;s pulse. Read from the words.</p>
          </div>
          <div className="press-axis">
            <div className="press-axis__n">Axis 3</div>
            <h3>Opinion vs reporting</h3>
            <p>Whether the piece is arguing a case or laying out events.</p>
          </div>
          <div className="press-axis">
            <div className="press-axis__n">Axis 4</div>
            <h3>Factual rigor</h3>
            <p>Sourcing, attribution, and hedging. The marks of careful reporting.</p>
          </div>
          <div className="press-axis">
            <div className="press-axis__n">Axis 5</div>
            <h3>Framing</h3>
            <p>Which facts are foregrounded, and which are left in the margins.</p>
          </div>
          <div className="press-axis">
            <div className="press-axis__n">Axis 6</div>
            <h3>Coverage over time</h3>
            <p>How an outlet tends to cover a given subject, not just today.</p>
          </div>
        </div>
      </section>

      {/* ── Programmes ───────────────────────────────────────────────────── */}
      <section className="press-block" aria-labelledby="press-prog-h">
        <p className="press-kicker">
          <span className="press-kicker__n">05</span> Listen
        </p>
        <h2 id="press-prog-h">Programmes</h2>
        <p>
          Void News publishes three audio programmes. Each is a podcast feed
          that any app can subscribe to, and each plays on its own section of
          the site. All three are read by synthetic voices from scripts the
          pipeline writes and checks; the addresses are listed on{" "}
          <Link href="/audio">/audio</Link>.
        </p>
        <div className="press-axes press-axes--programmes">
          {PROGRAMMES.map((p) => (
            <div className="press-axis press-programme" key={p.title}>
              <div className="press-axis__n">{p.cadence}</div>
              <h3>{p.title}</h3>
              <p>{p.line}</p>
              <div className="press-programme__links">
                <a className="press-kit__dl" href={p.feed}>
                  Podcast feed
                </a>
                <Link className="press-kit__dl" href={p.href}>
                  {p.section} on the site
                </Link>
              </div>
              <p className="press-programme__feed">{p.feed}</p>
            </div>
          ))}
        </div>
      </section>

      {/* ── Working with the press ───────────────────────────────────────── */}
      <section className="press-block" aria-labelledby="press-work-h">
        <p className="press-kicker">
          <span className="press-kicker__n">06</span> Ground rules
        </p>
        <h2 id="press-work-h">Working with the press</h2>
        <ul>
          <li>
            You see what every reader sees. We do not build custom or
            personalized feeds for demos.
          </li>
          <li>
            There is no private user data to request, because we do not collect
            any.
          </li>
          <li>
            Methodology questions get a real answer. The scoring is documented,
            and we will walk you through it.
          </li>
        </ul>
      </section>

      {/* ── The organization ─────────────────────────────────────────────── */}
      <section className="press-block" aria-labelledby="press-org-h">
        <p className="press-kicker">
          <span className="press-kicker__n">07</span> Independence
        </p>
        <h2 id="press-org-h">The organization</h2>
        <p className="press-org">
          Void News is an independent product of Void, the parent brand. There
          are no outside investors and no advertising. It answers to readers,
          not shareholders, and is built around a single rule: the same
          stories, in the same order, for everyone.
        </p>
      </section>

      {/* ── Brand assets ─────────────────────────────────────────────────── */}
      <section className="press-block" aria-labelledby="press-assets-h">
        <p className="press-kicker">
          <span className="press-kicker__n">08</span> Download
        </p>
        <h2 id="press-assets-h">Brand assets</h2>
        <p className="press-boiler__hint">
          Logos are vector SVG. Use the color version on light grounds and the
          reversed (white) version on dark or photographic grounds. Do not
          recolor the bias spectrum. History and Weekly are sections of Void
          News; their nameplates are set in the same lockup and are not
          separate brands.
        </p>
        <ul className="press-kit">
          <li className="press-kit__item">
            <span className="press-kit__name">Void News logo, horizontal (color)</span>
            <a
              className="press-kit__dl"
              href={`${BASE_PATH}/brand/logos/void-news-horizontal-color.svg`}
              download
            >
              SVG
            </a>
          </li>
          <li className="press-kit__item">
            <span className="press-kit__name">Void News logo, horizontal (reversed)</span>
            <a
              className="press-kit__dl"
              href={`${BASE_PATH}/brand/logos/void-news-horizontal-reversed.svg`}
              download
            >
              SVG
            </a>
          </li>
          <li className="press-kit__item">
            <span className="press-kit__name">Void News mark, Sigil icon (color)</span>
            <a
              className="press-kit__dl"
              href={`${BASE_PATH}/brand/logos/void-news-icon-color.svg`}
              download
            >
              SVG
            </a>
          </li>
          <li className="press-kit__item">
            <span className="press-kit__name">Void News mark, Sigil icon (reversed)</span>
            <a
              className="press-kit__dl"
              href={`${BASE_PATH}/brand/logos/void-news-icon-reversed.svg`}
              download
            >
              SVG
            </a>
          </li>
          <li className="press-kit__item">
            <span className="press-kit__name">Animated Sigil (bias-sweep)</span>
            <a
              className="press-kit__dl"
              href={`${BASE_PATH}/brand/void-news-sigil-animated.svg`}
              download
            >
              SVG
            </a>
          </li>
          <li className="press-kit__item">
            <span className="press-kit__name">History section nameplate, horizontal (color)</span>
            <a
              className="press-kit__dl"
              href={`${BASE_PATH}/brand/logos/void-history-horizontal-color.svg`}
              download
            >
              SVG
            </a>
          </li>
          <li className="press-kit__item">
            <span className="press-kit__name">History section nameplate, horizontal (reversed)</span>
            <a
              className="press-kit__dl"
              href={`${BASE_PATH}/brand/logos/void-history-horizontal-reversed.svg`}
              download
            >
              SVG
            </a>
          </li>
          <li className="press-kit__item">
            <span className="press-kit__name">Weekly section nameplate, horizontal (color)</span>
            <a
              className="press-kit__dl"
              href={`${BASE_PATH}/brand/logos/void-weekly-horizontal-color.svg`}
              download
            >
              SVG
            </a>
          </li>
          <li className="press-kit__item">
            <span className="press-kit__name">Weekly section nameplate, horizontal (reversed)</span>
            <a
              className="press-kit__dl"
              href={`${BASE_PATH}/brand/logos/void-weekly-horizontal-reversed.svg`}
              download
            >
              SVG
            </a>
          </li>
          <li className="press-kit__item">
            <span className="press-kit__name">Podcast cover, On Air (3000 &times; 3000)</span>
            <a className="press-kit__dl" href={`${BASE_PATH}/podcast-cover-world.jpg`} download>
              JPG
            </a>
          </li>
          <li className="press-kit__item">
            <span className="press-kit__name">Podcast cover, The Argument (3000 &times; 3000)</span>
            <a className="press-kit__dl" href={`${BASE_PATH}/podcast-cover-weekly.jpg`} download>
              JPG
            </a>
          </li>
          <li className="press-kit__item">
            <span className="press-kit__name">Podcast cover, History (3000 &times; 3000)</span>
            <a className="press-kit__dl" href={`${BASE_PATH}/podcast-cover-history.jpg`} download>
              JPG
            </a>
          </li>
          <li className="press-kit__item">
            <span className="press-kit__name">Color reference, all palettes (hex)</span>
            <a className="press-kit__dl" href={`${BASE_PATH}/brand/colors.md`} download>
              MD
            </a>
          </li>
          <li className="press-kit__item">
            <span className="press-kit__name">Social share card, Open Graph (1200 &times; 630)</span>
            <a className="press-kit__dl" href={`${BASE_PATH}/og-image.png`} download>
              PNG
            </a>
          </li>
        </ul>
      </section>

      {/* ── Reference pages ──────────────────────────────────────────────── */}
      <section className="press-block" aria-labelledby="press-ref-h">
        <p className="press-kicker">
          <span className="press-kicker__n">09</span> Read more
        </p>
        <h2 id="press-ref-h">Reference pages</h2>
        <ul className="press-kit press-kit--links">
          <li className="press-kit__item">
            <span className="press-kit__name">Mission and manifesto</span>
            <Link className="press-kit__dl" href="/about">
              /about
            </Link>
          </li>
          <li className="press-kit__item">
            <span className="press-kit__name">Methodology, how each score is set</span>
            <Link className="press-kit__dl" href="/sources#methodology">
              /sources
            </Link>
          </li>
          <li className="press-kit__item">
            <span className="press-kit__name">Source list, all {ROSTER_SOURCES_TEXT} outlets</span>
            <Link className="press-kit__dl" href="/sources">
              /sources
            </Link>
          </li>
          <li className="press-kit__item">
            <span className="press-kit__name">On Air, the daily radio edition</span>
            <Link className="press-kit__dl" href="/onair">
              /onair
            </Link>
          </li>
          <li className="press-kit__item">
            <span className="press-kit__name">Weekly, the Sunday magazine</span>
            <Link className="press-kit__dl" href="/weekly">
              /weekly
            </Link>
          </li>
          <li className="press-kit__item">
            <span className="press-kit__name">History, one event at a time</span>
            <Link className="press-kit__dl" href="/history">
              /history
            </Link>
          </li>
          <li className="press-kit__item">
            <span className="press-kit__name">Audio, every programme and the three podcast feeds</span>
            <Link className="press-kit__dl" href="/audio">
              /audio
            </Link>
          </li>
        </ul>
      </section>

      {/* ── Contact ──────────────────────────────────────────────────────── */}
      <section className="press-block" aria-labelledby="press-contact-h">
        <p className="press-kicker">
          <span className="press-kicker__n">10</span> Get in touch
        </p>
        <h2 id="press-contact-h">Contact</h2>
        <div className="press-contact">
          <div className="press-contact__row">
            <span className="press-contact__k">Press inquiries</span>
            <a className="press-contact__v" href="mailto:press@voidvision.org">
              press@voidvision.org
            </a>
          </div>
          <div className="press-contact__row">
            <span className="press-contact__k">Methodology questions</span>
            <a className="press-contact__v" href="mailto:methodology@voidvision.org">
              methodology@voidvision.org
            </a>
          </div>
          <div className="press-contact__row">
            <span className="press-contact__k">Instagram</span>
            <a
              className="press-contact__v"
              href="https://instagram.com/voidvision.media"
              rel="noopener noreferrer"
            >
              @voidvision.media
            </a>
          </div>
          <div className="press-contact__row">
            <span className="press-contact__k">X</span>
            <a
              className="press-contact__v"
              href="https://x.com/voidvisionx"
              rel="noopener noreferrer"
            >
              @voidvisionx
            </a>
          </div>
          <div className="press-contact__row">
            <span className="press-contact__k">Bluesky</span>
            <a
              className="press-contact__v"
              href="https://bsky.app/profile/voidvisionmedia.bsky.social"
              rel="noopener noreferrer"
            >
              @voidvisionmedia
            </a>
          </div>
        </div>
      </section>

      <p className="press__footer">
        Privacy questions: <Link href="/privacy">/privacy</Link>.
      </p>
    </article>
  );
}
