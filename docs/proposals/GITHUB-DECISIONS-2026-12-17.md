# .github changes for the CEO decisions of 2026-12-17 (hand merge)

Auto-merge never takes a `.github/` change, so these two ship as a patch:

```bash
git apply docs/proposals/GITHUB-DECISIONS-2026-12-17.patch
```

1. **`archive-phrase-corpus.yml`** (new, manual only). Copies a pipeline run's `void-phrase-snapshot` artifact into a GitHub Release, which does not expire. Defaults to run 50036386461, the 2026-12-17 corpus (16,197,920 counts; SHA-256 `b588d20cffbf5f1a2f2771e7fc2b0a9e02760ad9e62129052ed9348c0335e9cb`). It checks integrity and that no phrase is over three words before publishing. Run it once from the Actions tab after merging. Until then the corpus is safe: every daily run re-uploads the snapshot with 90-day retention, paused or not.
2. **`weekly-digest.yml`**: a step after generation that reports whether The Argument was recorded, as a warning annotation and in the run summary. Deliberately a warning, not a failure: the recording is paused by decision, and a red job every Sunday would read as a red main.

The phrase pause itself does NOT need this patch: it is the committed file `data/phrase_recording.json`, read by `pipeline/analyzers/phrase_counts.py`.

`python3 tests/test_workflow_hygiene.py` passes with both applied.
