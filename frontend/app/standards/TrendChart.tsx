import { shortDate, longDate, type SeriesPoint } from "../lib/standards";

/* The rigor series as three lines: the share of sentences tested against the
   sources, per build. A server component: the SVG is drawn at build time and
   carries no script. The plot stretches to its box (preserveAspectRatio none,
   strokes kept crisp with non-scaling-stroke); every label is HTML beside it,
   so text never scales with the drawing at 390 px. The table under it holds
   the same numbers for a screen reader and for anyone who wants them. */

const W = 1000;
const H = 300;

const LINES: { key: "summary" | "tldr" | "onair"; label: string; mod: string }[] = [
  { key: "summary", label: "Story summaries", mod: "summary" },
  { key: "tldr", label: "The Brief", mod: "tldr" },
  { key: "onair", label: "On Air", mod: "onair" },
];

function pathFor(series: SeriesPoint[], key: "summary" | "tldr" | "onair", t0: number, span: number): string {
  let d = "";
  let pen = false;
  for (const p of series) {
    const v = p[key];
    if (v === null) {
      pen = false;
      continue;
    }
    const x = span ? ((p.t - t0) / span) * W : W / 2;
    const y = H - (Math.max(0, Math.min(100, v)) / 100) * H;
    d += `${pen ? "L" : "M"}${x.toFixed(1)} ${y.toFixed(1)} `;
    pen = true;
  }
  return d.trim();
}

const fmt = (v: number | null): string => (v === null ? "" : `${Math.round(v)}%`);

export default function TrendChart({ series }: { series: SeriesPoint[] }) {
  const t0 = series[0].t;
  const span = series[series.length - 1].t - t0;
  return (
    <figure className="st-chart" data-st="trend" data-st-points={series.length}>
      <ul className="st-chart__legend">
        {LINES.map((l) => (
          <li key={l.key}>
            <span className={`st-chart__swatch st-chart__swatch--${l.mod}`} aria-hidden="true" />
            {l.label}
          </li>
        ))}
      </ul>
      <div className="st-chart__frame">
        <div className="st-chart__yaxis" aria-hidden="true">
          <span>100%</span>
          <span>50%</span>
          <span>0%</span>
        </div>
        <svg
          className="st-chart__plot"
          viewBox={`0 0 ${W} ${H}`}
          preserveAspectRatio="none"
          role="img"
          aria-label={`Share of sentences tested against the sources, per build, ${longDate(series[0].builtAt)} to ${longDate(series[series.length - 1].builtAt)}. The table below holds every value.`}
        >
          {[0, 25, 50, 75, 100].map((g) => (
            <line
              key={g}
              className={g === 0 ? "st-chart__base" : "st-chart__grid"}
              x1={0}
              x2={W}
              y1={H - (g / 100) * H}
              y2={H - (g / 100) * H}
              vectorEffect="non-scaling-stroke"
            />
          ))}
          {LINES.map((l) => (
            <path
              key={l.key}
              className={`st-chart__line st-chart__line--${l.mod}`}
              d={pathFor(series, l.key, t0, span)}
              vectorEffect="non-scaling-stroke"
            />
          ))}
        </svg>
      </div>
      <div className="st-chart__xaxis" aria-hidden="true">
        <span>{shortDate(series[0].builtAt)}</span>
        <span>{shortDate(series[series.length - 1].builtAt)}</span>
      </div>
      <figcaption className="st-chart__cap">
        A line breaks where a build recorded no sentences for that product.
      </figcaption>
      <details className="st-chart__data">
        <summary>Every build, as a table</summary>
        <div className="st-table-wrap">
          <table className="st-table">
            <caption className="st-vh">Share of sentences tested, per build</caption>
            <thead>
              <tr>
                <th scope="col">Build</th>
                {LINES.map((l) => (
                  <th key={l.key} scope="col" className="st-r">{l.label}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {series.slice().reverse().map((p) => (
                <tr key={p.builtAt}>
                  <th scope="row"><time dateTime={p.builtAt}>{longDate(p.builtAt)}</time></th>
                  <td className="st-r st-num">{fmt(p.summary)}</td>
                  <td className="st-r st-num">{fmt(p.tldr)}</td>
                  <td className="st-r st-num">{fmt(p.onair)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </figure>
  );
}
