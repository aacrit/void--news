import type { Metadata } from "next";
import Link from "next/link";
import "../styles/prose-page.css";
import "./standards.css";
import { pageMetadata, sectionTitle } from "../lib/siteMeta";
import {
  PRODUCT_ROWS,
  FLOOR_WORDS,
  PRODUCT_WORDS,
  anchorList,
  anchorOr,
  share,
  reasonRows,
  sumValues,
  gateLabel,
  longDate,
  getRigor,
  getExportCuts,
  getSeries,
  getCorrections,
  getWeeklyCorrections,
  getPairTest,
  type RunCuts,
} from "../lib/standards";
import TrendChart from "./TrendChart";

export const metadata: Metadata = pageMetadata({
  title: sectionTitle("Standards"),
  description:
    "How Void News checks itself: what the checks read, what they cut from the latest edition, the corrections we have published, and a test we failed.",
  path: "/standards/",
});

/* /standards: the accuracy record, read at build time from the files the
   pipeline commits (app/lib/standards.ts names each one). A server component
   with no client JavaScript. Every number below is read from data; the only
   literals are dates of decisions, which do not change. The page never prints
   the text of a cut sentence: the check could not stand behind it, and
   printing it again would publish it a second time. A cut is never called
   "confirmed wrong" here (ST-06, copy-facts): the final check cuts what it
   cannot match, which is not the same as proving it false.
   scripts/verify_sections.py ST-01..ST-06
   checks the served page against the same files. */

function CutList({ by }: { by: Record<string, number> | undefined }) {
  const rows = reasonRows(by);
  if (!rows.length) return null;
  return (
    <ul className="st-reasons">
      {rows.map((r) => (
        <li key={r.reason}>
          <span className="st-num">{r.count}</span> {r.reason}
        </li>
      ))}
    </ul>
  );
}

function plural(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}

/** "6 lines the check could not stand behind were cut,": never "confirmed
    wrong" (ST-06). The check cuts what it cannot match to the sources. */
function cutLines(n: number): string {
  return n === 1
    ? "1 line the check could not stand behind was cut,"
    : `${n} lines the check could not stand behind were cut,`;
}

export default function StandardsPage() {
  const rigor = getRigor();
  const exportCuts = getExportCuts();
  const series = getSeries();
  const corrections = getCorrections();
  const weekly = getWeeklyCorrections();
  const pair = getPairTest();

  const summary = rigor?.products.card_summary;
  const edition = rigor ? longDate(rigor.builtAt) : "";
  const run = rigor?.run ?? null;
  const stage2: RunCuts | undefined = run?.stage2;
  const sameRunCuts = !!exportCuts && !!rigor && exportCuts.builtAt === rigor.builtAt;
  const audit = rigor?.audit.shipped ?? {};
  const confirmed = sumValues(audit["confirmed"]);
  const cannot = sumValues(audit["cannot confirm"]);
  const advisory = sumValues(audit["advisory"]);
  const confirmable = rigor?.evidence.states["confirmable"] ?? 0;
  const shipped = rigor?.evidence.shipped ?? 0;
  const noticed = corrections.filter((c) => c.notice);
  const wordingOnly = corrections.length - noticed.length;

  return (
    <main id="main-content">
    <article className="standards" data-built-at={rigor?.builtAt ?? ""}>
      <Link href="/" className="pwa-back" aria-label="Back to news feed">
        <span aria-hidden="true">&larr;</span> News feed
      </Link>

      <header className="standards__hdr">
        <p className="standards__eyebrow">Void News / Standards</p>
        <h1>How Void checks itself</h1>
        <p className="standards__lede">
          A language model writes Void&rsquo;s summaries. Before an edition
          ships, rules read what it wrote against the articles it was written
          from. This page prints what those rules covered, what they cut, what
          we corrected after publication, and a test we failed.
        </p>
        {edition && (
          <p className="standards__updated">
            The record below is the edition built {edition}. It is rebuilt with
            every edition.
          </p>
        )}
      </header>

      {/* ── 01 What is checked ──────────────────────────────────────────── */}
      <section aria-labelledby="st-what">
        <p className="st-kicker"><span className="st-kicker__n">01</span> The checks</p>
        <h2 id="st-what">What is checked, and what is not</h2>
        <ul>
          <li>
            <strong>Numbers.</strong> Every number of two digits or more in a
            story card must appear in the source articles. A number the sources
            give to something else fails too. From the edition of 8 December
            2026, a number joined to its unit (&ldquo;30km&rdquo;,
            &ldquo;$40bn&rdquo;) is read as the number, in the card and in the
            sources; in earlier editions it was not checked. Single digits and numbers spelled out
            as words are not read, so they are not checked.
          </li>
          <li>
            <strong>Quotations.</strong> Every quotation of four words or more
            must appear in a source article word for word, with the same
            punctuation between the words.
          </li>
          <li>
            <strong>A change of subject.</strong> A sentence that opens
            &ldquo;Separately,&rdquo; or &ldquo;Meanwhile, in&rdquo; is cut, with
            the sentences after it until one returns to the card&rsquo;s
            subject.
          </li>
          <li>
            <strong>The Brief, Opinion and On Air</strong> are checked for
            numbers, names, dates and quotations against the stories they were
            written from.
          </li>
        </ul>
        <p>
          A sentence that fails while it is being written is cut, or the
          summary is written again. At the end of each build the check runs
          once more over everything about to ship. A sentence it could not
          stand behind is cut and the rest of the story ships. Nothing is
          written in its place. A headline it could not stand behind is not
          cut: it stops the edition.
        </p>
        <p>
          <strong>&ldquo;Cannot confirm.&rdquo;</strong> Void keeps a compact
          index of each story&rsquo;s sources (the numbers they carry and a
          fingerprint of their wording), not the articles themselves. When that
          index covers less of the articles than the writer read, the check
          cannot prove a number is missing from them. It reports that it cannot
          confirm, and it does not cut.
        </p>
        {summary && summary.sentences > 0 && (
          <div className="st-callout" data-st="coverage" data-st-coverage={`${summary.checked}/${summary.sentences}`}>
            <p className="st-callout__big">
              <span className="st-num">{summary.checked}</span> of{" "}
              <span className="st-num">{summary.sentences}</span>{" "}
              summary sentences ({share(summary.checked, summary.sentences)})
            </p>
            <p>
              in the latest edition carried a {anchorOr(summary.anchorTypes)} that
              was tested against the source articles. Another{" "}
              {summary.anchored - summary.checked}{" "}carried one, but their
              story&rsquo;s stored index could not confirm or refute it. The
              other {summary.sentences - summary.anchored} carried neither, and
              no rule checked them against the sources. The model that wrote
              them is told to use only the articles it was given. An
              instruction is not a check.
            </p>
            <p>
              A sentence counts as tested when at least one number or quotation
              in it was. The rest of that sentence was not. For story cards
              this count covers numbers and quotations only; names and dates
              are not part of it.
            </p>
          </div>
        )}
      </section>

      {/* ── 02 The latest edition ───────────────────────────────────────── */}
      {rigor && (
        <section aria-labelledby="st-latest">
          <p className="st-kicker"><span className="st-kicker__n">02</span> The record</p>
          <h2 id="st-latest">The latest edition</h2>
          <p>Edition built {edition}. Each row counts published sentences.</p>
          <div className="st-table-wrap">
            <table className="st-table" data-st="products">
              <caption className="st-vh">Sentences tested against the sources, by product</caption>
              <thead>
                <tr>
                  <th scope="col">Product</th>
                  <th scope="col">Checked for</th>
                  <th scope="col" className="st-r">Sentences</th>
                  <th scope="col" className="st-r">Tested</th>
                  <th scope="col" className="st-r">Share</th>
                </tr>
              </thead>
              <tbody>
                {PRODUCT_ROWS.map((row) => {
                  const p = rigor.products[row.key];
                  if (!p) return null;
                  const notRun = row.what === "derived" && p.groundingRan === false;
                  return (
                    <tr key={row.key} data-st-product={row.key} data-st-sentences={p.sentences} data-st-checked={p.checked}>
                      <th scope="row">{row.label}</th>
                      <td>{anchorList(p.anchorTypes)}</td>
                      <td className="st-r st-num">{p.sentences}</td>
                      <td className="st-r st-num">{p.checked}</td>
                      <td className="st-r st-num">
                        {notRun ? "Not yet verified" : share(p.checked, p.sentences)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p className="st-note">
            Points of agreement and dispute that Void&rsquo;s own bias engine
            writes (&ldquo;Sources differ in political framing&rdquo;) are a
            measurement, not a claim about the story, and are not counted.
            Of the {shipped} stories shipped, {confirmable} had an index
            complete enough to prove a number missing.
          </p>

          <h3>What was cut</h3>
          {stage2 && (
            <div className="st-cutblock" data-st="cuts-stage2">
              <p>
                <strong>While the story summaries were written:</strong>{" "}
                {plural(sumValues(stage2.cuts_by_reason), "sentence", "sentences")} cut
                {typeof stage2.candidates === "number" && (
                  <> across the {stage2.candidates} candidate stories considered for the edition</>
                )}
                .
                {typeof stage2.dropped === "number" && stage2.dropped > 0 && (
                  <> {plural(stage2.dropped, "candidate was", "candidates were")} left out of the edition by these checks.</>
                )}
              </p>
              <CutList by={stage2.cuts_by_reason} />
            </div>
          )}
          {run?.brief && (
            <div className="st-cutblock" data-st="cuts-brief">
              <p>
                <strong>The Brief, Opinion and their audio script:</strong>{" "}
                {plural(sumValues(run.brief.cuts_by_reason), "sentence", "sentences")} cut.
              </p>
              <CutList by={run.brief.cuts_by_reason} />
            </div>
          )}
          {run?.onair && (
            <div className="st-cutblock" data-st="cuts-onair">
              <p>
                <strong>On Air:</strong>{" "}
                {plural(sumValues(run.onair.cuts_by_reason), "sentence", "sentences")} cut.
              </p>
              <CutList by={run.onair.cuts_by_reason} />
            </div>
          )}
          {exportCuts && (
            <div className="st-cutblock" data-st="cuts-export">
              <p>
                <strong>At the final check{sameRunCuts ? "" : ` (build of ${longDate(exportCuts.builtAt)})`}:</strong>{" "}
                {exportCuts.cards.length === 0
                  ? "nothing was cut."
                  : `${cutLines(exportCuts.cards.reduce((a, c) => a + c.sentences + c.points, 0))} from these stories. We do not reprint what was cut.`}
              </p>
              {exportCuts.cards.length > 0 && (
                <ul className="st-cutcards">
                  {exportCuts.cards.map((c) => (
                    <li key={c.title} data-st-cut={c.sentences + c.points}>
                      <span className="st-cutcards__title">{c.title}</span>{" "}
                      <span className="st-cutcards__what">
                        {[
                          c.sentences ? plural(c.sentences, "summary sentence", "summary sentences") : "",
                          c.points ? plural(c.points, "point", "points") : "",
                        ].filter(Boolean).join(" and ")}
                        , {c.rules.join(", ")}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}

          <h3>After the cuts</h3>
          <p data-st="audit">
            On what shipped, the check confirmed{" "}
            <span className="st-num">{confirmed}</span>{" "}
            {confirmed === 1 ? "error" : "errors"}. It could not confirm{" "}
            <span className="st-num">{cannot}</span>{" "}
            {cannot === 1 ? "number or quotation" : "numbers or quotations"} either
            way, and <span className="st-num">{advisory}</span>{" "}
            {advisory === 1 ? "number in a point sits" : "numbers in points sit"}{" "}beside
            an outlet&rsquo;s name, which a source sentence never carries
            because outlets do not name themselves. Those are reported, not
            counted as errors.
          </p>
          <ul className="st-floors" data-st="floors">
            {Object.entries(FLOOR_WORDS).map(([id, words]) => {
              const v = rigor.floors[id];
              if (!v) return null;
              const pass = v === "pass";
              return (
                <li key={id} className={pass ? "st-floor st-floor--pass" : "st-floor st-floor--fail"}>
                  <span className="st-floor__state">{pass ? "Held" : "Failed"}</span>
                  <span>{words}.</span>
                </li>
              );
            })}
          </ul>
          <p className="st-note">These are measured on every build.</p>
        </section>
      )}

      {/* ── 03 Over time ────────────────────────────────────────────────── */}
      {series.length >= 2 && (
        <section aria-labelledby="st-trend">
          <p className="st-kicker"><span className="st-kicker__n">03</span> Over time</p>
          <h2 id="st-trend">Every edition since the record began</h2>
          <p>
            The share of sentences tested against the sources, one point per
            build, from {longDate(series[0].builtAt)} to{" "}
            {longDate(series[series.length - 1].builtAt)}: {series.length} builds.
            Each point is printed as recorded.
          </p>
          <TrendChart series={series} />
        </section>
      )}

      {/* ── 04 Corrections ──────────────────────────────────────────────── */}
      <section aria-labelledby="st-corrections">
        <p className="st-kicker"><span className="st-kicker__n">04</span> Corrections</p>
        <h2 id="st-corrections">What we corrected after publication</h2>
        <p>
          A correction is kept in one ledger and applied to every copy of the
          page on every build, so a later run cannot undo it. Each names the
          check that now catches that kind of error. A recording that spoke an
          error is withdrawn until it is made again.
        </p>
        <p data-st="corrections" data-st-count={corrections.length}>
          {plural(corrections.length, "entry", "entries")} in the ledger.{" "}
          {noticed.length} corrected a fact
          {wordingOnly > 0 && <>; {wordingOnly} changed wording and corrected no fact</>}.
        </p>
        {noticed.length > 0 && (
          <ol className="st-corrections">
            {noticed.map((c) => (
              <li key={c.id}>
                <p className="st-corrections__meta">
                  <time dateTime={c.date}>{longDate(c.date)}</time>
                  <span aria-hidden="true"> &middot; </span>
                  {PRODUCT_WORDS[c.product] ?? c.product}
                  <span aria-hidden="true"> &middot; </span>
                  now caught by <code>{gateLabel(c.gate)}</code>
                </p>
                <p className="st-corrections__text">
                  {c.notice!.charAt(0).toUpperCase() + c.notice!.slice(1)}.
                </p>
              </li>
            ))}
          </ol>
        )}
        {weekly.length > 0 && (
          <p>
            Weekly prints its corrections at the foot of the issue they
            correct:{" "}
            {weekly.map((w, i) => (
              <span key={w.week}>
                {i > 0 && (i === weekly.length - 1 ? " and " : ", ")}
                <Link href={`/weekly/${w.week}/`}>
                  the issue of {longDate(w.week)}
                </Link>{" "}
                ({w.count})
              </span>
            ))}
            .
          </p>
        )}
      </section>

      {/* ── 05 The test we failed ───────────────────────────────────────── */}
      {pair && (
        <section aria-labelledby="st-failed" data-st="pair-test">
          <p className="st-kicker"><span className="st-kicker__n">05</span> On the record</p>
          <h2 id="st-failed">The test we failed</h2>
          <p>
            Void used to let an article&rsquo;s own words move its political
            lean, within a set number of points, away from its outlet&rsquo;s
            placement. We tested
            whether the words could do that job. We took pairs of articles about
            the same event, one from an outlet placed on the left and one from
            an outlet placed on the right, and asked how often the words put the
            right-leaning article further right. A tie counts as half. A coin
            toss scores 0.5; a perfect reader scores 1.
          </p>
          <p>
            The bar: {pair.first.proceed} or better to go on, under{" "}
            {pair.first.stop} to stop.
          </p>
          <div className="st-callout">
            <p className="st-callout__big">
              <span className="st-num" data-st-auc={pair.first.auc}>{pair.first.auc}</span>
            </p>
            <p>
              over {pair.first.pairs} pairs, scored {longDate(pair.first.date)}
              {pair.first.ci && (
                <> (95% interval {pair.first.ci[0]} to {pair.first.ci[1]})</>
              )}
              . Below a coin toss.
              {pair.first.tabloids && (
                <>
                  {" "}In {pair.first.tabloids.bothAt50} of the{" "}
                  {pair.first.tabloids.scored} {pair.first.tabloids.right} and{" "}
                  {pair.first.tabloids.left} pairs, the words scored both
                  articles exactly at the centre.
                </>
              )}
            </p>
          </div>
          {pair.derived && (
            <p>
              On {longDate(pair.derived.date)} we tried again with word lists
              derived from the coverage itself: {pair.derived.lists} lists, each scored two ways, over{" "}
              {pair.derived.pairs} pairs. They scored{" "}
              {pair.derived.min.toFixed(2)} to {pair.derived.max.toFixed(2)}.
              The original word list scored {pair.derived.hand.toFixed(2)} on the
              same articles. None reached the bar.
            </p>
          )}
          <p>
            <strong>What changed.</strong> Since 4 November 2026 the words do
            not move political lean. Every article takes its outlet&rsquo;s
            placement, and an outlet we have not placed does not vote on which
            way a story leans. Sensationalism, opinion, factual rigor and
            framing are still read from the article&rsquo;s own words. Letting
            the words back in would take, at the least, a word list that
            passes this test. The
            method is on <Link href="/sources#methodology">Sources</Link>.
          </p>
        </section>
      )}
    </article>
    </main>
  );
}
