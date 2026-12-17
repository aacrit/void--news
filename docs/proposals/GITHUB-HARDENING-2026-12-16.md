# .github hardening from the 2026-12-16 evaluation (hand merge)

Auto-merge never merges `.github/`. Apply the patch beside this file by hand:

    git apply docs/proposals/GITHUB-HARDENING-2026-12-16.patch

It carries four changes, each checked against the workflow it edits:

1. **auto-merge-claude.yml: read-only by default.** The gate jobs run the
   pushed branch's code (`npm ci`, `next build`, ~60 test files) and inherited
   `contents: write` with persisted credentials, so any `claude/*` push could
   `git push origin main` past every gate. Only the `auto-merge` job pushes
   (its `git push origin main`), so it alone gets `contents: write`.
2. **pipeline.yml: the conflict resolver covers `podcast-*.xml`.** The commit
   step stages it; the resolver did not list it, so on 2026-12-09
   (run 48288763050) a concurrent History audio push failed the data commit.
3. **pipeline.yml: scrub the state DB before the snapshot.** The
   `void-state-snapshot` artifact is public (public repo) and held up to
   19.7M characters of article text; held runs never reach step 10.
   `scripts/scrub_state.py` cuts every body to 300 characters with
   `secure_delete` and VACUUMs, and exits 1 if any remain.
4. **pipeline.yml: `VOID_SQLITE_PATH` on the pre-commit gate**, so
   `tests/test_grounding.py`'s state-DB check actually runs on the path that
   writes.

After it lands and one run has uploaded a scrubbed snapshot, delete the older
`void-state-snapshot` artifacts (they still carry the text).

## Not in the patch (each its own change)

- `deploy-worker.yml`: `CLOUDFLARE_API_TOKEN` only on the wrangler steps,
  `npm ci --ignore-scripts`.
- `alert-on-failure.yml`: open or update an issue when `ALERT_WEBHOOK_URL` is
  unset (0 of 25 failure alerts reached anyone, 2026-11-16..12-16).
- W-06 derived from every workflow that stages `frontend/` (render-history-
  audio, stitch-promos, history-audio-store, anchor-pairs, pair-test push to
  main without the four gates); `eval.yml` success guard.
- Replace the stand-down's early cancel with a job that waits until 08:05 UTC
  and dispatches (16 starts thrown away in 30 days).
- `inputs.*` through `env:` rather than pasted into `run:`.
