"""
Supabase client and helper functions for the void --news pipeline.

Loads credentials from environment variables and provides convenience
functions for common database operations.
"""

import os
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

# ---------------------------------------------------------------------------
# Backend selection (Cloudflare migration, 2026-08-30).
#
# When VOID_SQLITE_PATH is set, the ENTIRE pipeline runs against a local SQLite
# file (synced to Cloudflare R2 between runs) through a PostgREST-compatible
# shim, instead of the Supabase REST API. Every module imports `supabase` from
# here, so flipping this one factory moves the whole pipeline off Supabase with
# no change to the ~40 call-site files. See pgrest_sqlite.py + PORT_NOTES.md.
#
# When it is unset, the legacy Supabase REST client is used (kept for rollback).
# ---------------------------------------------------------------------------
_SQLITE_PATH = os.environ.get("VOID_SQLITE_PATH")

if _SQLITE_PATH:
    import sqlite3

    try:
        from utils.pgrest_sqlite import create_client as _create_sqlite_client
    except ImportError:  # imported as pipeline.utils.supabase_client
        from .pgrest_sqlite import create_client as _create_sqlite_client

    # Ensure the consolidated schema exists (idempotent; a fresh DB or one pulled
    # from R2 both end up correct). CREATE TABLE/INDEX IF NOT EXISTS throughout.
    _schema = Path(__file__).resolve().parents[2] / "migration" / "schema_pipeline.sql"
    if _schema.exists():
        _c = sqlite3.connect(_SQLITE_PATH)
        _c.executescript(_schema.read_text(encoding="utf-8"))
        _c.commit()
        # CREATE TABLE IF NOT EXISTS never adds a column to a table the cached
        # pipeline_state.db already has, so additive columns are applied here
        # with a guarded ALTER (SQLite has no ADD COLUMN IF NOT EXISTS).
        _ADDITIVE_COLUMNS = {
            # CEO 2026-12-17: a rule-based card prints as an attributed
            # excerpt ('excerpt' + the outlet) or headline only, carried
            # explicitly (pipeline/editorial/excerpt.py).
            "story_clusters": {
                "summary_kind": "TEXT",
                "excerpt_outlet": "TEXT",
            },
            "printed_stories": {
                "summary_kind": "TEXT",
                "excerpt_outlet": "TEXT",
            },
            "daily_briefs": {
                "audio_chapters": "TEXT",       # radio show chapters (JSON), 2026-09-18
                "news_start_seconds": "REAL",   # where STORY 1 begins, 2026-09-18
                # {"tldr","opinion","onair"} -> did the grounding pass
                # complete (JSON), rev 86. False renders "Not yet verified".
                "grounding_ran": "TEXT",
                # When the TL;DR / Opinion text was written (ISO), which for a
                # carried-forward brief is earlier than created_at. 2026-11-07.
                "written_at": "TEXT",
                "opinion_written_at": "TEXT",
            },
            "weekly_digests": {
                "departments": "TEXT",   # front-of-book essays (JSON), 2026-09-20
                "opinions": "TEXT",      # flat opinion array w/ lean+pair_id, 2026-09-20
                # "The Argument" chapter rail (JSON), 2026-09-20. The ALTER is
                # the one that matters: CREATE TABLE IF NOT EXISTS is a no-op
                # against the cached DB that CI restores, so a column added
                # only to the schema file never reaches production.
                "audio_chapters": "TEXT",
                "week_days": "TEXT",   # day-by-day rail (JSON), 2026-09-20
                # What the cover photograph IS. The cover image is a
                # top-level field, so it had no caption of its own and the page
                # borrowed the lead feature's, which describes a DIFFERENT
                # picture whenever the lead carries its own art. 2026-09-20.
                "cover_image_caption": "TEXT",
            },
        }
        for _table, _cols in _ADDITIVE_COLUMNS.items():
            try:
                _have = {r[1] for r in _c.execute(f'PRAGMA table_info("{_table}")').fetchall()}
            except sqlite3.Error:
                _have = set()
            if not _have:
                continue
            for _col, _type in _cols.items():
                if _col not in _have:
                    _c.execute(f'ALTER TABLE "{_table}" ADD COLUMN "{_col}" {_type}')
                    print(f"  [db] added {_table}.{_col}")
        _c.commit()
        _c.close()

    supabase = _create_sqlite_client(_SQLITE_PATH)
    SUPABASE_URL = f"sqlite://{_SQLITE_PATH}"
    SUPABASE_KEY = "local"
    print(f"  [db] SQLite backend: {_SQLITE_PATH}")
else:
    import httpx
    from supabase import create_client, Client

    SUPABASE_URL = os.environ.get("SUPABASE_URL")
    SUPABASE_KEY = os.environ.get("SUPABASE_KEY")

    if not SUPABASE_URL or not SUPABASE_KEY:
        raise EnvironmentError(
            "SUPABASE_URL and SUPABASE_KEY must be set in the environment "
            "(or set VOID_SQLITE_PATH to use the local SQLite backend). "
            "Create a .env file or set them as GitHub Actions secrets."
        )

    supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)


# ---------------------------------------------------------------------------
# HTTP/2 stream exhaustion guard.
#
# postgrest-py and storage3 both hardcode ``http2=True`` on their httpx session
# (postgrest/_sync/client.py, storage3/_sync/client.py), and this module hands
# out ONE module-level client that every pipeline module imports by name and
# reuses for the whole run. A full daily run issues far more than 10,000
# PostgREST requests across ~2.5 hours, all multiplexed onto that single
# long-lived HTTP/2 connection. Client-initiated HTTP/2 streams are numbered
# 1, 3, 5, ..., so request ~10,000 lands on stream 19999 — at which point the
# edge sends GOAWAY and every subsequent request on that connection dies:
#
#   2026-08-13T14:18:56  [error] Failed to insert cluster:
#     <ConnectionTerminated error_code:0, last_stream_id:19999>
#
# That is what has been killing the daily pipeline: the 08-12 and 08-13
# scheduled runs both reached step 8 (storing clusters), lost the connection
# mid-write, and were cancelled at the job timeout having stored nothing. The
# feed went stale.
#
# Fix: move the session to HTTP/1.1, where httpx's connection pool transparently
# opens a fresh connection whenever the server closes one, so there is no
# per-connection request ceiling to exhaust. Add transport-level retries for
# connect failures on top. Throughput is unaffected in practice: PostgREST calls
# here are sequential-ish and pool-limited, not stream-multiplexed.
#
# Deliberately fail-open — if a future postgrest/storage3 release moves these
# internals, warn and keep the stock client rather than break the pipeline.
# ---------------------------------------------------------------------------
def _harden_http_session(api, label: str) -> bool:
    """Rebuild ``api.session`` on HTTP/1.1 with connect retries. Returns success."""
    old = getattr(api, "session", None)
    if old is None:
        return False
    try:
        new = type(old)(
            base_url=old.base_url,
            headers=old.headers,
            timeout=old.timeout,
            follow_redirects=True,
            http2=False,
            transport=httpx.HTTPTransport(retries=3),
        )
    except Exception as exc:  # pragma: no cover - defensive
        print(f"  [warn] Could not harden {label} HTTP session ({exc}); "
              f"leaving HTTP/2 session in place")
        return False
    api.session = new
    try:
        old.close()
    except Exception:
        pass
    return True


# Only the Supabase REST client has an httpx session to harden; the SQLite
# shim has no network layer, so skip this entirely in SQLite mode.
if not _SQLITE_PATH:
    for _api_attr, _label in (("postgrest", "postgrest"), ("storage", "storage")):
        try:
            _api = getattr(supabase, _api_attr, None)
            if _api is not None:
                _harden_http_session(_api, _label)
        except Exception as _exc:  # pragma: no cover - defensive
            print(f"  [warn] Skipped {_label} HTTP hardening: {_exc}")


def insert_article(article: dict) -> dict | None:
    """
    Insert an article into the articles table.

    Args:
        article: Dict with keys matching the articles table columns:
            source_id, url, title, summary, full_text, author,
            published_at, section, image_url, word_count

    Returns:
        The inserted row as a dict, or None if the insert failed
        (e.g., duplicate URL).
    """
    try:
        result = supabase.table("articles").insert(article).execute()
        if result.data:
            return result.data[0]
    except Exception as e:
        # Duplicate URL or other constraint violation
        if "duplicate" in str(e).lower() or "unique" in str(e).lower():
            print(f"  [skip] Duplicate article: {article.get('url', 'unknown')}")
        else:
            print(f"  [error] Failed to insert article: {e}")
    return None


def insert_bias_scores(scores: dict) -> dict | None:
    """
    Insert bias scores for an article.

    Args:
        scores: Dict with keys: article_id, political_lean, sensationalism,
            opinion_fact, factual_rigor, framing, confidence

    Returns:
        The inserted row as a dict, or None on failure.
    """
    try:
        result = supabase.table("bias_scores").insert(scores).execute()
        if result.data:
            return result.data[0]
    except Exception as e:
        print(f"  [error] Failed to insert bias scores: {e}")
    return None


def insert_cluster(cluster: dict) -> dict | None:
    """
    Insert a story cluster.

    Args:
        cluster: Dict with keys: title, summary, consensus_points,
            divergence_points, category, section, importance_score,
            source_count, first_published

    Returns:
        The inserted row as a dict, or None on failure.
    """
    try:
        result = supabase.table("story_clusters").insert(cluster).execute()
        if result.data:
            return result.data[0]
    except Exception as e:
        print(f"  [error] Failed to insert cluster: {e}")
    return None


def link_article_to_cluster(cluster_id: str, article_id: str) -> bool:
    """
    Link an article to a story cluster via the junction table.

    Returns:
        True if successful, False otherwise.
    """
    try:
        supabase.table("cluster_articles").insert({
            "cluster_id": cluster_id,
            "article_id": article_id,
        }).execute()
        return True
    except Exception as e:
        print(f"  [error] Failed to link article to cluster: {e}")
        return False


def create_pipeline_run() -> dict | None:
    """
    Create a new pipeline run record with status 'running'.

    Returns:
        The inserted row as a dict, or None on failure.
    """
    try:
        result = supabase.table("pipeline_runs").insert({
            "status": "running",
        }).execute()
        if result.data:
            return result.data[0]
    except Exception as e:
        print(f"  [error] Failed to create pipeline run: {e}")
    return None


def update_pipeline_run(
    run_id: str,
    status: str = "completed",
    articles_fetched: int = 0,
    articles_analyzed: int = 0,
    clusters_created: int = 0,
    errors: list | None = None,
    duration_seconds: float | None = None,
    llm_metrics: dict | None = None,
) -> dict | None:
    """
    Update a pipeline run record with final results.

    Args:
        run_id: UUID of the pipeline run to update.
        status: 'completed' or 'failed'.
        articles_fetched: Total articles fetched this run.
        articles_analyzed: Total articles with bias scores.
        clusters_created: Total story clusters formed.
        errors: List of error dicts [{source, error, timestamp}].
        duration_seconds: Total pipeline duration.
        llm_metrics: Optional dict with per-run LLM telemetry (call counts,
            cache hits, cost estimate). Persisted to pipeline_runs.llm_metrics.

    Returns:
        The updated row as a dict, or None on failure.
    """
    update_data = {
        "status": status,
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "articles_fetched": articles_fetched,
        "articles_analyzed": articles_analyzed,
        "clusters_created": clusters_created,
        # Merge, never clobber: claude_client failure latches and the step-8
        # insert-failure marker append to this column mid-run; a finalize
        # that overwrites with fetch_errors erases those signals.
        "errors": _merge_run_errors(run_id, errors or []),
    }
    if duration_seconds is not None:
        update_data["duration_seconds"] = duration_seconds
    if llm_metrics is not None:
        update_data["llm_metrics"] = llm_metrics

    try:
        result = (
            supabase.table("pipeline_runs")
            .update(update_data)
            .eq("id", run_id)
            .execute()
        )
        if result.data:
            return result.data[0]
    except Exception as e:
        print(f"  [error] Failed to update pipeline run: {e}")
    return None


def _merge_run_errors(run_id: str, new_errors: list, cap: int = 50) -> list:
    """Return existing pipeline_runs.errors with new_errors appended (deduped,
    capped). Best-effort: on any read failure, fall back to new_errors alone."""
    try:
        prev = (
            supabase.table("pipeline_runs")
            .select("errors")
            .eq("id", run_id)
            .limit(1)
            .execute()
        )
        existing = (prev.data[0].get("errors") or []) if prev.data else []
    except Exception:
        existing = []
    merged = list(existing)
    for err in new_errors:
        if err not in merged:
            merged.append(err)
    return merged[:cap]


def append_pipeline_run_errors(run_id: str, new_errors: list) -> None:
    """Append error dicts to pipeline_runs.errors without clobbering what
    other writers (claude_client latch reports, step markers) already put
    there. Best-effort; never raises."""
    if not run_id or not new_errors:
        return
    try:
        supabase.table("pipeline_runs").update(
            {"errors": _merge_run_errors(run_id, new_errors)}
        ).eq("id", run_id).execute()
    except Exception as e:
        print(f"  [warn] append_pipeline_run_errors failed: {e}")


def get_active_sources() -> list[dict]:
    """
    Fetch all active sources from the database.

    Returns:
        List of source dicts.
    """
    try:
        result = (
            supabase.table("sources")
            .select("*")
            .eq("is_active", True)
            .execute()
        )
        return result.data or []
    except Exception as e:
        print(f"  [error] Failed to fetch sources: {e}")
        return []
