#!/usr/bin/env python3
"""Axis pair test (WS4, 2026-12). Pre-registration: docs/audits/AXIS-PAIR-TEST-2026-12.md.

Holds the sensationalism and opinion axes to the lean test's bar (AUC 0.75 proceed,
0.65 stop) using an EXTERNAL label: outlet class from data/sources.json (tabloid vs
broadsheet) and opinion-section URL paths. Same event = same story cluster.

Corpus: every `frontend/public/data/deepdive/<cluster>.json` stored in git history
(newest version of each article wins). Reads scores and URLs; writes numbers only.

    python3 scripts/roster/axis_pair_test.py --out docs/data/axis-pair-test-2026-12.json
"""
from __future__ import annotations

import argparse
import json
import pathlib
import random
import re
import subprocess
from collections import defaultdict

ROOT = pathlib.Path(__file__).resolve().parents[2]
DEEPDIVE = "frontend/public/data/deepdive"
# main as checked out for WS4; the corpus is every deepdive commit reachable from it
PINNED = "b553a8b200ec"
PROCEED, STOP, MIN_UNITS, BOOT, SEED = 0.75, 0.65, 20, 2000, 11
ENGLISH = {"US", "GB", "IE", "AU", "NZ", "CA"}
OPINION_PATH = re.compile(
    r"/(opinion|opinions|commentary|comment|editorial|editorials|column|columnists|"
    r"op-ed|oped|views|viewpoint|perspective)(/|$)", re.I)


def _git(*a: str) -> str:
    return subprocess.check_output(["git", "-C", str(ROOT), *a], text=True)


def load_articles() -> dict[str, dict]:
    commits = _git("log", "--format=%h", PINNED, "--", DEEPDIVE).split()
    arts: dict[str, dict] = {}
    for c in reversed(commits):  # oldest first, so the newest overwrites
        for f in _git("ls-tree", "--name-only", c, DEEPDIVE + "/").split():
            try:
                d = json.loads(_git("show", f"{c}:{f}"))
            except Exception:
                continue
            cid = f.rsplit("/", 1)[-1][:-5]
            for x in d:
                a = x["article"]
                a["_cluster"] = cid
                arts[a["id"]] = a
    return arts


def auc(units: list[tuple[float, float]]) -> float | None:
    if not units:
        return None
    return sum(1.0 if a > b else 0.5 if a == b else 0.0 for a, b in units) / len(units)


def ci(units, rng):
    if len(units) < 5:
        return None
    v = sorted(auc([rng.choice(units) for _ in units]) for _ in range(BOOT))
    return [round(v[int(0.025 * BOOT)], 3), round(v[int(0.975 * BOOT)], 3)]


def verdict(a, n):
    if a is None or n < MIN_UNITS:
        return "insufficient"
    return "proceed" if a >= PROCEED else "stop" if a < STOP else "inconclusive"


def summarise(units, rng):
    a = auc(units)
    c = ci(units, rng)
    v = verdict(a, len(units))
    flag = bool(c and v != "insufficient" and
                ((c[0] < STOP <= c[1]) or (c[0] < PROCEED <= c[1])))
    ties = sum(1 for x, y in units if x == y)
    mean_gap = round(sum(x - y for x, y in units) / len(units), 2) if units else None
    return {"units": len(units), "auc": None if a is None else round(a, 3), "ci95": c,
            "verdict": v, "ci_straddles_a_threshold": flag, "tied_units": ties,
            "mean_gap_A_minus_B": mean_gap}


def score_of(a: dict, axis: str, text_only: bool = False):
    """Stored axis score, or (text_only) the score rebuilt from the stored sub-scores
    with every non-text input removed.

    opinion_fact: the engine adds `metadata` (the URL/section/title marker, weight
    0.12) to the weighted sum, floors the result at 70 when the URL says opinion,
    then lifts short copy toward a tier/source-type baseline. text_only is the
    weighted sum of the seven text signals alone (weights from opinion_detector.py).
    sensationalism: the engine lifts short copy toward a tier baseline; text_only
    is 0.5 headline + 0.5 body, stretched, floor 3, no tier blend."""
    bs = (a.get("bias_scores") or [{}])[0]
    rat = bs.get("rationale") or {}
    for _ in range(3):  # 1,241 stored rationales are JSON text (some doubly encoded)
        if isinstance(rat, str):
            try:
                rat = json.loads(rat)
            except ValueError:
                rat = {}
    if not isinstance(rat, dict):
        rat = {}
    key = {"sensationalism": "sensationalism", "opinion_fact": "opinion"}[axis]
    if not isinstance(rat.get(key), dict):
        return None  # default-scored (under 150 words): never a measurement
    if not text_only:
        v = bs.get(axis)
        return None if v is None else float(v)
    r = rat[key]
    if axis == "opinion_fact":
        w = (("pronoun_score", .12), ("subjectivity_score", .18), ("modal_score", .12),
             ("hedging_score", .06), ("attribution_score", .15),
             ("value_judgment_score", .06), ("absolutist_assertion_score", .19))
        return max(0.0, min(100.0, sum(r[k] * x for k, x in w)))
    comb = 0.5 * r["headline_score"] + 0.5 * r["body_score"]
    st = comb * (50.0 / 22.0) if comb <= 22 else 50.0 + (comb - 22.0) * (50.0 / 78.0)
    return max(3.0, min(100.0, st))


def mean(xs):
    return sum(xs) / len(xs)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    args = ap.parse_args()
    rng = random.Random(SEED)
    ros = json.loads((ROOT / "data" / "sources.json").read_text(encoding="utf-8"))
    byname = {r["name"]: r for r in ros}
    arts = load_articles()
    report: dict = {"corpus": {"articles": len(arts),
                               "clusters": len({a["_cluster"] for a in arts.values()})},
                    "thresholds": {"proceed": PROCEED, "stop": STOP, "min_units": MIN_UNITS},
                    "bootstrap": {"n": BOOT, "seed": SEED, "unit": "story cluster"}}

    # ---- Test 1: sensationalism, tabloid (A) vs broadsheet (B)
    cl: dict[str, dict] = defaultdict(lambda: {"A": [], "B": []})
    for a in arts.values():
        r = byname.get(a["source"]["name"])
        if not r or r["country"] not in ENGLISH:
            continue
        s = score_of(a, "sensationalism")
        if s is None:
            continue
        side = "A" if r["type"] == "tabloid" else "B" if r["type"] == "broadsheet" else None
        if side:
            cl[a["_cluster"]][side].append((s, r["id"], r["country"]))
    units = [(mean([x[0] for x in d["A"]]), mean([x[0] for x in d["B"]]))
             for d in cl.values() if d["A"] and d["B"]]
    t1 = {"axis": "sensationalism", "A": "tabloid", "B": "broadsheet",
          "analysed_tabloid_articles": sum(len(d["A"]) for d in cl.values()),
          "analysed_broadsheet_articles": sum(len(d["B"]) for d in cl.values()),
          "primary": summarise(units, rng)}
    # secondary: same country
    same = []
    for d in cl.values():
        for c in {x[2] for x in d["A"]}:
            a_ = [x[0] for x in d["A"] if x[2] == c]
            b_ = [x[0] for x in d["B"] if x[2] == c]
            if a_ and b_:
                same.append((mean(a_), mean(b_)))
    t1["secondary_same_country"] = summarise(same, rng)
    # secondary: article level, cluster bootstrap
    cl_pairs = [[(x[0], y[0]) for x in d["A"] for y in d["B"]]
                for d in cl.values() if d["A"] and d["B"]]
    flat = [p for c in cl_pairs for p in c]
    a_all = auc(flat)
    vals = []
    for _ in range(BOOT):
        s = [p for c in (rng.choice(cl_pairs) for _ in cl_pairs) for p in c]
        vals.append(auc(s))
    vals.sort()
    t1["secondary_article_level"] = {
        "pairs": len(flat), "clusters": len(cl_pairs),
        "auc": None if a_all is None else round(a_all, 3),
        "ci95_cluster_bootstrap": [round(vals[int(0.025 * BOOT)], 3), round(vals[int(0.975 * BOOT)], 3)]}
    # per tabloid outlet
    per = {}
    for oid in ("new-york-post", "daily-mail", "the-sun-uk", "daily-express"):
        u = []
        for d in cl.values():
            a_ = [x[0] for x in d["A"] if x[1] == oid]
            if a_ and d["B"]:
                u.append((mean(a_), mean([x[0] for x in d["B"]])))
        per[oid] = summarise(u, rng)
    t1["per_tabloid_outlet"] = per
    report["sensationalism"] = t1

    # ---- Test 2: opinion URL path (A) vs other news in the same cluster (B)
    cl2: dict[str, dict] = defaultdict(lambda: {"A": [], "B": []})
    nA = nredirect = 0
    for a in arts.values():
        url = a["url"].split("?")[0]
        if "news.google.com" in a["url"]:
            nredirect += 1
            continue
        s = score_of(a, "opinion_fact")
        side = "A" if OPINION_PATH.search(url) else "B"
        if side == "A":
            nA += 1
        if s is None:
            continue
        cl2[a["_cluster"]][side].append(s)
    units2 = [(mean(d["A"]), mean(d["B"])) for d in cl2.values() if d["A"] and d["B"]]
    report["opinion"] = {
        "axis": "opinion_fact", "A": "opinion-section URL", "B": "other direct-URL article of the cluster",
        "opinion_path_articles_in_corpus": nA, "google_redirect_articles_excluded": nredirect,
        "analysed_opinion_articles": sum(len(d["A"]) for d in cl2.values()),
        "primary": summarise(units2, rng),
        "validity": "CIRCULAR: the label is the URL path and opinion_detector.py reads the "
                    "URL (metadata 90 when it says opinion) and floors the score at 70. "
                    "This number measures that rule, not the words. Kept for the record."}

    # ---- Sensitivity runs on text-only scores (non-text inputs removed; see score_of)
    units_o = defaultdict(lambda: {"A": [], "B": []})
    for a in arts.values():
        if "news.google.com" in a["url"]:
            continue
        s = score_of(a, "opinion_fact", text_only=True)
        if s is None:
            continue
        units_o[a["_cluster"]]["A" if OPINION_PATH.search(a["url"].split("?")[0]) else "B"].append(s)
    uo = [(mean(d["A"]), mean(d["B"])) for d in units_o.values() if d["A"] and d["B"]]
    report["opinion_text_only"] = {
        "axis": "opinion_fact rebuilt from the seven text sub-scores, metadata term, floor and "
                "tier/type baseline removed",
        "primary": summarise(uo, rng),
        "mean_text_only_opinion_path": round(mean([x for d in units_o.values() for x in d["A"]]), 2),
        "mean_text_only_other": round(mean([x for d in units_o.values() for x in d["B"]]), 2),
}
    cls2 = defaultdict(lambda: {"A": [], "B": []})
    agree = tot = 0
    for a in arts.values():
        r = byname.get(a["source"]["name"])
        if not r or r["country"] not in ENGLISH:
            continue
        s = score_of(a, "sensationalism", text_only=True)
        if s is None:
            continue
        stored = score_of(a, "sensationalism")
        tot += 1
        agree += abs(round(s) - stored) <= 1
        side = "A" if r["type"] == "tabloid" else "B" if r["type"] == "broadsheet" else None
        if side:
            cls2[a["_cluster"]][side].append(s)
    us = [(mean(d["A"]), mean(d["B"])) for d in cls2.values() if d["A"] and d["B"]]
    report["sensationalism_text_only"] = {
        "axis": "sensationalism before the tier-baseline blend",
        "primary": summarise(us, rng),
        "share_stored_equals_text_only_within_1": round(agree / tot, 3)}

    txt = json.dumps(report, indent=1) + "\n"
    if args.out:
        pathlib.Path(args.out).write_text(txt, encoding="utf-8")
    print(txt)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
