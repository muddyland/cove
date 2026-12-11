"""Catalog sync: discover LinuxServer images, keep the catalog and the images
built from it current, and check pulled images for updates.

``run_sync`` (one at a time) does, in order:

1. fetch the LinuxServer API; a failure, or an answer with fewer than half of
   the last run's images, aborts with nothing changed;
2. probe each non-deprecated image's GitHub repo (Dockerfile ``FROM`` lines,
   autostart files) unless the cached probe is still good: same upstream
   version, younger than 7 days, and not a failure younger than an hour. A
   failed probe keeps the last good facts;
3. build catalog entries for the Selkies images (``catalog.build_entry_specs``);
4. diff them against ``catalog_entry``: insert, update, mark ``removed`` /
   ``deprecated`` (rows are never deleted);
5. link workspace images to entries by docker ref; on the first link every
   field the admin changed away from upstream becomes an override;
6. apply upstream to linked images, except overridden fields, where an
   upstream change is recorded as a conflict (``reset`` drops overrides and
   conflicts and applies upstream everywhere);
7. auto-add new entries per ``catalog_auto_add`` (the first sync on an empty
   install seeds the featured entries instead);
8. backfill logos and bake missing icons.

Nothing here deletes or disables an image, and an admin's edit is never
overwritten without ``reset``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Awaitable, Callable, Optional

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from server import capabilities, catalog, settings_store
from server.models import CatalogEntry, CatalogSource, ImageUpdateState, WorkspaceImage

logger = logging.getLogger(__name__)

# Fields a sync keeps in step with upstream on linked images (unless overridden).
SYNC_FIELDS = ("name", "description", "logo_url", "image_type", "internal_port", "url_env", "category")
# On the first link, an empty value here is "never set", not an admin choice.
_FILL_IF_EMPTY = ("description", "logo_url", "category")
# Entry columns refreshed from upstream on every sync.
_ENTRY_FIELDS = (
    "base_name", "tag", "tag_desc", "name", "image_type", "internal_port", "url_env", "description",
    "category", "logo_url", "project_url", "github_url", "architectures", "capabilities", "featured",
    "upstream_version", "stars", "monthly_pulls",
)
# Changes to these don't count as the entry "changing" (they move constantly).
_NOISY_FIELDS = ("upstream_version", "stars", "monthly_pulls")

RAW_GITHUB = "https://raw.githubusercontent.com"
PROBE_TTL = timedelta(days=7)
PROBE_RETRY_AFTER = timedelta(hours=1)
PROBE_CONCURRENCY = 6
PROBE_BUDGET_SECONDS = 150.0
PROBE_FILE_MAX_BYTES = 256 * 1024
PROBE_TIMEOUT = 10.0
PROBE_ATTEMPTS = 3
MIN_UPSTREAM_RATIO = 0.5

SCHEDULER_FIRST_DELAY = 120.0
SCHEDULER_TICK = 600.0
# A failed scheduled sync is retried after this long instead of a full interval.
FAILED_SYNC_RETRY = timedelta(hours=1)
UPDATE_CHECK_CONCURRENCY = 4


class SyncBusy(Exception):
    """A sync is already running."""


class ProbeError(Exception):
    """A GitHub file could not be fetched (network, 5xx, 429, other non-404)."""


_lock = threading.Lock()
_running_since: Optional[datetime] = None


def _now() -> datetime:
    """Naive UTC, which is what SQLite DateTime columns hand back."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _iso(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def _parse_iso(value: Any) -> Optional[datetime]:
    if not value or not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def is_running() -> bool:
    return _lock.locked()


def running_since() -> Optional[datetime]:
    return _running_since if _lock.locked() else None


# ── JSON columns ──────────────────────────────────────────────────────────────

def load_list(raw: Optional[str]) -> list[str]:
    if not raw:
        return []
    try:
        value = json.loads(raw)
    except ValueError:
        return []
    return [str(v) for v in value] if isinstance(value, list) else []


def dump_list(values) -> Optional[str]:
    values = sorted(set(values))
    return json.dumps(values) if values else None


def load_dict(raw: Optional[str]) -> dict:
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def dump_dict(values: dict) -> Optional[str]:
    return json.dumps(values, sort_keys=True) if values else None


def entry_detected(entry: Optional[CatalogEntry]) -> dict[str, bool]:
    if entry is None:
        return {}
    return {k: v for k, v in load_dict(entry.capabilities).items()
            if k in capabilities.CAPABILITIES and isinstance(v, bool)}


def entry_capabilities(entry: CatalogEntry) -> dict[str, bool]:
    """Effective capabilities an image added from this entry would have."""
    return capabilities.effective(
        SimpleNamespace(image_type=entry.image_type, url_env=entry.url_env, capabilities=entry.capabilities)
    )


def upstream_value(entry: CatalogEntry, field: str) -> Any:
    return getattr(entry, field)


def upstream_cap(row: WorkspaceImage, detected: dict[str, bool], name: str) -> bool:
    """What a capability is upstream for this row: the detected value, else the
    row's own base value."""
    if name in detected:
        return detected[name]
    return capabilities.base(row)[name]


# ── Probes ────────────────────────────────────────────────────────────────────

async def _fetch_text(client: httpx.AsyncClient, url: str) -> Optional[str]:
    """GET a raw GitHub file: its text (capped), None on 404. Retries network
    errors, 429 and 5xx with backoff; raises ProbeError when they persist."""
    delay = 0.5
    error = "unknown error"
    for attempt in range(PROBE_ATTEMPTS):
        try:
            async with client.stream("GET", url) as resp:
                if resp.status_code == 404:
                    return None
                if resp.status_code == 200:
                    buf = bytearray()
                    async for chunk in resp.aiter_bytes():
                        buf += chunk
                        if len(buf) >= PROBE_FILE_MAX_BYTES:
                            break
                    return bytes(buf[:PROBE_FILE_MAX_BYTES]).decode("utf-8", "replace")
                error = f"HTTP {resp.status_code} for {url}"
                if resp.status_code != 429 and resp.status_code < 500:
                    raise ProbeError(error)
        except httpx.HTTPError as exc:
            error = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
        if attempt + 1 < PROBE_ATTEMPTS:
            await asyncio.sleep(delay)
            delay *= 2
    raise ProbeError(error)


_GITHUB_REPO_RE = re.compile(r"^https?://github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", re.IGNORECASE)


def _repo_path(base_name: str, github_url: Optional[str]) -> str:
    match = _GITHUB_REPO_RE.match((github_url or "").strip())
    if match:
        return f"{match.group(1)}/{match.group(2)}"
    return f"linuxserver/docker-{base_name}"


def _changelog_text(img: dict) -> str:
    parts = []
    for item in img.get("changelog") or []:
        if isinstance(item, dict):
            parts.append(str(item.get("desc") or ""))
        elif isinstance(item, str):
            parts.append(item)
    return "\n".join(parts)


async def probe_source(client: httpx.AsyncClient, img: dict, sem: asyncio.Semaphore) -> dict:
    """Probe one image's repo. Returns facts; raises ProbeError when GitHub
    can't answer."""
    base_name = img["name"]
    repo = _repo_path(base_name, img.get("github_url"))

    async def get(branch: str, path: str) -> Optional[str]:
        async with sem:
            return await _fetch_text(client, f"{RAW_GITHUB}/{repo}/{branch}/{path}")

    dockerfile = None
    branch = "master"
    for branch in ("master", "main"):
        dockerfile = await get(branch, "Dockerfile")
        if dockerfile is not None:
            break
    if dockerfile is None:
        return {"is_selkies": False, "url_env": None, "engine": None, "wayland": None}
    if not catalog.is_selkies_dockerfile(dockerfile):
        return {"is_selkies": False, "url_env": None, "engine": None, "wayland": None}
    autostart, autostart_wayland, readme_vars = await asyncio.gather(
        get(branch, "root/defaults/autostart"),
        get(branch, "root/defaults/autostart_wayland"),
        get(branch, "readme-vars.yml"),
    )
    return {
        "is_selkies": True,
        "url_env": catalog.find_url_env(autostart, autostart_wayland),
        "engine": catalog.detect_engine(dockerfile, readme_vars),
        "wayland": catalog.detect_wayland(autostart_wayland is not None, dockerfile, _changelog_text(img)),
    }


def _needs_probe(src: Optional[CatalogSource], version: Optional[str], now: datetime) -> bool:
    if src is None or src.probed_at is None:
        return True
    if not src.ok:
        return now - src.probed_at >= PROBE_RETRY_AFTER
    return src.version != version or now - src.probed_at >= PROBE_TTL


async def _probe_many(images: list[dict], budget: float) -> dict[str, Any]:
    """{base: facts | ProbeError | None (out of time)} for each image."""
    if not images:
        return {}
    sem = asyncio.Semaphore(PROBE_CONCURRENCY)
    out: dict[str, Any] = {}
    async with httpx.AsyncClient(timeout=PROBE_TIMEOUT, follow_redirects=True) as client:
        tasks = {asyncio.ensure_future(probe_source(client, img, sem)): img["name"] for img in images}
        done, pending = await asyncio.wait(tasks, timeout=budget)
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        for task, name in tasks.items():
            if task in pending:
                out[name] = None
                continue
            exc = task.exception()
            if exc is None:
                out[name] = task.result()
            else:
                out[name] = exc if isinstance(exc, ProbeError) else ProbeError(f"{type(exc).__name__}: {exc}")
    return out


def _facts_of(src: Optional[CatalogSource]) -> Optional[dict]:
    if src is None or src.last_ok_at is None:
        return None
    return {"is_selkies": bool(src.is_selkies), "url_env": src.url_env, "engine": src.engine,
            "wayland": src.wayland}


# ── Sync ──────────────────────────────────────────────────────────────────────

def _empty_result() -> dict:
    return {
        "ok": True, "error": None, "added": 0, "updated": 0, "conflicts": 0, "new_upstream": 0,
        "removed_upstream": 0, "deprecated": 0, "probe_failed": [], "warnings": [], "total_entries": 0,
        "duration_ms": 0, "icons_baked": 0, "total": 0,
    }


class _Ctx:
    """Per-run bookkeeping for applying upstream to workspace images."""

    def __init__(self, db: Session, result: dict):
        self.db = db
        self.result = result
        rows = db.scalars(select(WorkspaceImage)).all()
        self.rows = list(rows)
        self.names: dict[str, int] = {r.name: r.id for r in rows}

    def name_free(self, name: str, row_id: Optional[int]) -> bool:
        owner = self.names.get(name)
        return owner is None or owner == row_id

    def rename(self, row: WorkspaceImage, name: str) -> None:
        if self.names.get(row.name) == row.id:
            del self.names[row.name]
        row.name = name
        self.names[name] = row.id


def _first_link(row: WorkspaceImage, entry: CatalogEntry) -> None:
    """Link a row to its entry, turning every synced field the admin changed
    away from upstream into an override (their state is kept, no conflict)."""
    row.catalog_key = entry.key
    # "lscr.io/linuxserver/x" and "...:latest" are the same image; spell it out.
    if row.docker_image.strip().lower().startswith(catalog.LSIO_PREFIX) and ":" not in row.docker_image.rsplit(
        "/", 1
    )[-1]:
        row.docker_image = entry.key
    overrides = set(load_list(row.overrides))
    for field in SYNC_FIELDS:
        mine = getattr(row, field)
        up = upstream_value(entry, field)
        if field in _FILL_IF_EMPTY and mine in (None, ""):
            continue
        if field == "description" and mine and catalog.strip_markdown(mine) == up:
            continue  # the raw upstream markdown an older seed stored
        if field == "image_type" and mine == "desktop" and up == "app":
            # Older seeds had no app type: a known-wrong seed, not an admin choice.
            continue
        if field == "url_env" and mine == catalog.LEGACY_URL_ENVS.get(entry.base_name):
            continue  # likewise a start-URL variable the image never read
        if mine != up:
            overrides.add(field)
    detected = entry_detected(entry)
    for name, value in capabilities.explicit(row).items():
        if value != upstream_cap(row, detected, name):
            overrides.add(f"cap:{name}")
    row.overrides = dump_list(overrides)


def apply_upstream(
    ctx: _Ctx, row: WorkspaceImage, entry: CatalogEntry, before: Optional[dict], reset: bool
) -> bool:
    """Bring a linked row in step with its entry. ``before`` is the entry's
    synced values before this sync (None for a new entry or a first link): an
    overridden field whose upstream value changed since then gets a conflict.
    Returns whether the row changed."""
    overrides = set(load_list(row.overrides))
    conflicts = load_dict(row.conflicts)
    if reset:
        overrides.clear()
        conflicts.clear()
    changed = False
    for field in SYNC_FIELDS:
        up = upstream_value(entry, field)
        mine = getattr(row, field)
        if field in overrides:
            if mine == up:
                overrides.discard(field)  # upstream caught up with the admin's value
                conflicts.pop(field, None)
            elif before is not None and before.get(field) != up and conflicts.get(field) != up:
                conflicts[field] = up
                ctx.result["conflicts"] += 1
            continue
        if mine == up:
            continue
        if field == "name":
            if not up or not ctx.name_free(up, row.id):
                ctx.result["warnings"].append(
                    f"{row.name}: upstream name {up!r} is used by another image; kept the current name"
                )
                continue
            ctx.rename(row, up)
        elif field in ("image_type", "internal_port") and up is None:
            continue
        else:
            setattr(row, field, up)
        if field == "logo_url":
            row.icon_png = None  # re-baked by refresh_image_icons
        changed = True

    detected = entry_detected(entry)
    explicit = capabilities.explicit(row)
    new_explicit = {k: v for k, v in explicit.items() if f"cap:{k}" in overrides}
    for name, value in detected.items():
        if f"cap:{name}" not in overrides:
            new_explicit[name] = value
    before_detected = (before or {}).get("detected") or {}
    for field in [o for o in overrides if o.startswith("cap:")]:
        name = field[4:]
        if name not in capabilities.CAPABILITIES:
            overrides.discard(field)
            continue
        up = upstream_cap(row, detected, name)
        mine = explicit.get(name, capabilities.base(row)[name])
        if mine == up:
            overrides.discard(field)
            conflicts.pop(field, None)
            new_explicit.pop(name, None)
            if name in detected:
                new_explicit[name] = detected[name]
        elif before is not None and before_detected.get(name) != detected.get(name) and conflicts.get(field) != up:
            conflicts[field] = up
            ctx.result["conflicts"] += 1
    if new_explicit != explicit:
        row.capabilities = capabilities.dump(new_explicit)
        changed = True

    new_overrides = dump_list(overrides)
    new_conflicts = dump_dict(conflicts)
    if new_overrides != row.overrides or new_conflicts != row.conflicts:
        row.overrides = new_overrides
        row.conflicts = new_conflicts
        changed = True
    return changed


def row_from_entry(entry: CatalogEntry, enabled: bool) -> WorkspaceImage:
    return WorkspaceImage(
        name=entry.name,
        docker_image=entry.key,
        image_type=entry.image_type,
        description=entry.description,
        internal_port=entry.internal_port or catalog.WEBTOP_PORT,
        url_env=entry.url_env,
        logo_url=entry.logo_url,
        category=entry.category,
        catalog_key=entry.key,
        capabilities=entry.capabilities or None,
        enabled=enabled,
    )


def add_entry_image(db: Session, entry: CatalogEntry, enabled: bool, names: Optional[set] = None) -> Optional[str]:
    """Add a workspace image for an entry. Returns a reason it was skipped, or
    None when added (the caller commits)."""
    if names is None:
        names = set(db.scalars(select(WorkspaceImage.name)).all())
    if db.scalar(select(WorkspaceImage.id).where(WorkspaceImage.catalog_key == entry.key).limit(1)):
        return "already added"
    if entry.name in names:
        return f"an image named {entry.name!r} already exists"
    db.add(row_from_entry(entry, enabled))
    names.add(entry.name)
    return None


def _snapshot(entry: CatalogEntry) -> dict:
    snap = {f: getattr(entry, f) for f in SYNC_FIELDS}
    snap["detected"] = entry_detected(entry)
    return snap


def _backfill_logos(rows: list[WorkspaceImage], images: list[dict]) -> int:
    """Logos for unlinked LinuxServer images (added by hand) that have none."""
    logos = {i.get("name"): i.get("project_logo") for i in images if isinstance(i, dict)}
    updated = 0
    for row in rows:
        if row.logo_url or row.catalog_key:
            continue
        base = catalog.linuxserver_base_name(row.docker_image)
        if base and logos.get(base):
            row.logo_url = logos[base]
            updated += 1
    return updated


def _record(db: Session, started: datetime, result: dict, upstream_count: Optional[int]) -> None:
    previous = settings_store.get_catalog_last_sync(db)
    if upstream_count is None:
        upstream_count = previous.get("upstream_count")
    settings_store.set_catalog_last_sync(db, {
        "started_at": _iso(started),
        "finished_at": _iso(_now()),
        "result": result,
        "upstream_count": upstream_count,
    })


async def run_sync(
    db: Session,
    reset: bool = False,
    fetch: Optional[Callable[[], Awaitable[list[dict]]]] = None,
    probe_budget: float = PROBE_BUDGET_SECONDS,
) -> dict:
    """Run one catalog sync (see the module docstring). Raises SyncBusy when one
    is already running."""
    global _running_since
    if not _lock.acquire(blocking=False):
        raise SyncBusy()
    started = _now()
    _running_since = started
    t0 = time.monotonic()
    result = _empty_result()
    try:
        try:
            result = await _run_sync(db, reset, fetch or catalog.fetch_linuxserver_images, probe_budget, started)
        except Exception as exc:
            logger.exception("Catalog sync failed")
            db.rollback()
            result = {**_empty_result(), "ok": False, "error": f"{type(exc).__name__}: {exc}"}
        result["duration_ms"] = int((time.monotonic() - t0) * 1000)
        upstream_count = result.pop("_upstream_count", None)
        try:
            _record(db, started, result, upstream_count)
        except Exception as exc:  # pragma: no cover - bookkeeping must not mask the result
            logger.warning("Could not record the catalog sync result: %s", exc)
            db.rollback()
        return result
    finally:
        _running_since = None
        _lock.release()


async def _run_sync(db: Session, reset: bool, fetch, probe_budget: float, now: datetime) -> dict:
    result = _empty_result()
    previous = settings_store.get_catalog_last_sync(db)
    prev_count = previous.get("upstream_count") or 0
    try:
        raw = await fetch()
    except Exception as exc:
        return {**result, "ok": False, "error": f"LinuxServer API: {type(exc).__name__}: {exc}"}
    images = [i for i in (raw or []) if isinstance(i, dict) and isinstance(i.get("name"), str) and i["name"]]
    if not images:
        return {**result, "ok": False, "error": "LinuxServer API returned no images; nothing changed"}
    if prev_count and len(images) < prev_count * MIN_UPSTREAM_RATIO:
        return {**result, "ok": False, "error": (
            f"LinuxServer API returned {len(images)} images, under half of the last run's {prev_count}; "
            "refusing a partial catalog, nothing changed"
        )}

    # 2. Probes.
    sources = {s.base_name: s for s in db.scalars(select(CatalogSource)).all()}
    live = [i for i in images if not i.get("deprecated")]
    to_probe = [i for i in live if _needs_probe(sources.get(i["name"]), _version(i), now)]
    outcomes = await _probe_many(to_probe, probe_budget)
    failed_now: dict[str, str] = {}
    by_name = {i["name"]: i for i in images}
    for base_name, outcome in outcomes.items():
        src = sources.get(base_name)
        if outcome is None:
            failed_now[base_name] = "out of time"
            continue
        if src is None:
            src = CatalogSource(base_name=base_name, ok=False)
            db.add(src)
            sources[base_name] = src
        src.probed_at = now
        if isinstance(outcome, Exception):
            src.ok = False
            src.error = str(outcome)[:500]
            failed_now[base_name] = src.error
            continue
        src.ok = True
        src.error = None
        src.version = _version(by_name[base_name])
        src.last_ok_at = now
        src.is_selkies = outcome["is_selkies"]
        src.url_env = outcome["url_env"]
        src.engine = outcome["engine"]
        src.wayland = outcome["wayland"]

    facts: dict[str, dict] = {}
    unknown: set[str] = set()
    for img in live:
        name = img["name"]
        fact = _facts_of(sources.get(name))
        if name in failed_now:
            result["probe_failed"].append(name)
        if fact is None:
            fact = catalog.curated_facts(name)
        if fact is None:
            unknown.add(name)
            if name not in failed_now:
                result["probe_failed"].append(name)
            continue
        facts[name] = fact
    result["probe_failed"].sort()

    # 3-4. Entries.
    specs = catalog.build_entry_specs(images, facts)
    deprecated_bases = {i["name"] for i in images if i.get("deprecated")}
    entries = {e.key: e for e in db.scalars(select(CatalogEntry)).all()}
    before: dict[str, dict] = {}
    new_keys: list[str] = []
    seen: set[str] = set()
    for spec in specs:
        key = spec["key"]
        seen.add(key)
        values = {f: spec.get(f) for f in _ENTRY_FIELDS}
        values["capabilities"] = dump_dict(spec.get("capabilities") or {})
        entry = entries.get(key)
        if entry is None:
            entry = CatalogEntry(key=key, status="available", hidden=False, first_seen_at=now, last_seen_at=now,
                                 changed_at=now, **values)
            db.add(entry)
            entries[key] = entry
            new_keys.append(key)
            result["new_upstream"] += 1
            continue
        before[key] = _snapshot(entry)
        changed = False
        for field, value in values.items():
            if getattr(entry, field) != value:
                setattr(entry, field, value)
                if field not in _NOISY_FIELDS:
                    changed = True
        if entry.status != "available":
            entry.status = "available"
            changed = True
        if changed:
            entry.changed_at = now
        entry.last_seen_at = now
    for key, entry in entries.items():
        if key in seen:
            continue
        if entry.base_name in deprecated_bases:
            if entry.status != "deprecated":
                entry.status = "deprecated"
                entry.changed_at = now
                result["deprecated"] += 1
        elif entry.base_name in unknown:
            continue  # never probed successfully: can't tell, leave it as it was
        elif entry.status != "removed":
            entry.status = "removed"
            entry.changed_at = now
            result["removed_upstream"] += 1
    db.flush()

    # 5-6. Link and apply.
    ctx = _Ctx(db, result)
    image_count_before = len(ctx.rows)
    updated_ids: set[int] = set()
    for row in ctx.rows:
        entry = None
        snap = None
        if row.catalog_key is None:
            key = catalog.canonical_ref(row.docker_image)
            entry = entries.get(key) if key else None
            if entry is None:
                continue
            _first_link(row, entry)
            updated_ids.add(row.id)
        else:
            entry = entries.get(row.catalog_key)
            if entry is None:
                continue
            snap = before.get(entry.key)
        if apply_upstream(ctx, row, entry, snap, reset):
            updated_ids.add(row.id)

    # 7. Auto-add / first-run seed.
    baseline = settings_store.get_catalog_baseline_at(db)
    names = set(ctx.names)
    to_add: list[tuple[CatalogEntry, bool]] = []
    if baseline is None and image_count_before == 0:
        to_add = [(e, True) for e in entries.values() if e.featured and e.status == "available" and not e.hidden]
    elif baseline is not None:
        mode = settings_store.get_catalog_auto_add(db)
        if mode != "off":
            to_add = [(entries[k], mode == "enabled") for k in new_keys
                      if not entries[k].hidden and entries[k].status == "available"]
    for entry, enabled in sorted(to_add, key=lambda pair: pair[0].key):
        reason = add_entry_image(db, entry, enabled, names)
        if reason is None:
            result["added"] += 1
        elif reason != "already added":
            result["warnings"].append(f"Not added {entry.key}: {reason}")

    # 8. Logos for hand-added LinuxServer images.
    result["updated"] = len(updated_ids) + _backfill_logos(ctx.rows, images)
    db.commit()
    from server import icons

    result["icons_baked"] = await icons.refresh_image_icons(db, only_missing=True)
    if baseline is None:
        settings_store.set_setting(db, settings_store.KEY_CATALOG_BASELINE_AT, _iso(_now()) or "")
    result["total_entries"] = db.scalar(select(func.count()).select_from(CatalogEntry)) or 0
    result["total"] = db.scalar(select(func.count()).select_from(WorkspaceImage)) or 0
    result["_upstream_count"] = len(images)
    return result


def _version(img: dict) -> Optional[str]:
    v = img.get("version")
    return str(v) if v is not None else None


# ── Status ────────────────────────────────────────────────────────────────────

def baseline_at(db: Session) -> Optional[datetime]:
    return _parse_iso(settings_store.get_catalog_baseline_at(db))


def is_new(entry: CatalogEntry, baseline: Optional[datetime]) -> bool:
    return baseline is not None and entry.first_seen_at is not None and entry.first_seen_at > baseline


def next_run_at(db: Session) -> Optional[datetime]:
    interval = settings_store.get_catalog_sync_interval_hours(db)
    if interval <= 0:
        return None
    last = settings_store.get_catalog_last_sync(db)
    started = _parse_iso(last.get("started_at"))
    if started is None:
        return _now()
    result = last.get("result") or {}
    if result.get("ok") is False:
        return started + min(FAILED_SYNC_RETRY, timedelta(hours=interval))
    return started + timedelta(hours=interval)


def sync_due(db: Session, now: Optional[datetime] = None) -> bool:
    nxt = next_run_at(db)
    return nxt is not None and (now or _now()) >= nxt


def status(db: Session) -> dict:
    last = settings_store.get_catalog_last_sync(db)
    baseline = baseline_at(db)
    linked = set(db.scalars(select(WorkspaceImage.catalog_key).where(WorkspaceImage.catalog_key.is_not(None))).all())
    new_count = 0
    if baseline is not None:
        for entry in db.scalars(select(CatalogEntry).where(CatalogEntry.first_seen_at > baseline)).all():
            if not entry.hidden and entry.status != "removed" and entry.key not in linked:
                new_count += 1
    conflict_count = 0
    for raw in db.scalars(select(WorkspaceImage.conflicts).where(WorkspaceImage.conflicts.is_not(None))).all():
        if load_dict(raw):
            conflict_count += 1
    nxt = next_run_at(db)
    return {
        "running": is_running(),
        "last_started_at": last.get("started_at"),
        "last_finished_at": last.get("finished_at"),
        "last_result": last.get("result"),
        "next_run_at": _iso(nxt),
        "interval_hours": settings_store.get_catalog_sync_interval_hours(db),
        "auto_add": settings_store.get_catalog_auto_add(db),
        "new_count": new_count,
        "conflict_count": conflict_count,
    }


# ── Image update checks ───────────────────────────────────────────────────────

def check_image(dm, ref: str, remote_lookup: Optional[Callable[[str], Optional[str]]] = None) -> Optional[dict]:
    """Compare a zone's local copy of ``ref`` with what the registry serves at
    the tag now. None when the image isn't on that zone."""
    from server import registry

    info = dm.image_info(ref)
    if not info:
        return None
    local = registry.local_digest(info.get("repo_digests") or [], ref)
    remote = (remote_lookup or registry.remote_digest)(ref)
    if not local or not remote:
        return {
            "up_to_date": None, "local_digest": local, "remote_digest": remote,
            "detail": "Registry did not answer" if not remote else "Local image has no registry digest",
        }
    return {"up_to_date": local == remote, "local_digest": local, "remote_digest": remote, "detail": None}


def store_check(db: Session, image_id: int, zone_id: int, outcome: Optional[dict]) -> None:
    """Write (or, for an image not on the zone, drop) the cached check. The
    caller commits."""
    state = db.get(ImageUpdateState, (image_id, zone_id))
    if outcome is None:
        if state is not None:
            db.delete(state)
        return
    if state is None:
        state = ImageUpdateState(image_id=image_id, zone_id=zone_id, checked_at=_now())
        db.add(state)
    state.up_to_date = outcome["up_to_date"]
    state.local_digest = outcome["local_digest"]
    state.remote_digest = outcome["remote_digest"]
    state.detail = outcome["detail"]
    state.checked_at = _now()


def reachable_zone_ids(db: Session) -> list[int]:
    from server.models import Zone

    return [0] + sorted(db.scalars(select(Zone.id).where(Zone.status == "enrolled", Zone.id != 0)).all())


def run_update_checks(zone_ids: Optional[list[int]] = None, image_ids: Optional[list[int]] = None) -> int:
    """Check every image present on each zone (default: the local zone and the
    online ones) and cache the answers in image_update_state. Blocking; one
    registry lookup per ref per run. Returns how many images were checked."""
    from server import registry
    from server.db import SessionLocal
    from server.docker_manager import get_docker_manager

    db = SessionLocal()
    checked = 0
    try:
        if zone_ids is None:
            zone_ids = reachable_zone_ids(db)
        query = select(WorkspaceImage.id, WorkspaceImage.docker_image)
        if image_ids is not None:
            query = query.where(WorkspaceImage.id.in_(image_ids))
        images = list(db.execute(query).all())
        cache: dict[str, Optional[str]] = {}
        cache_lock = threading.Lock()

        def remote(ref: str) -> Optional[str]:
            with cache_lock:
                if ref in cache:
                    return cache[ref]
            value = registry.remote_digest(ref)
            with cache_lock:
                cache[ref] = value
            return value

        for zone_id in zone_ids:
            try:
                dm = get_docker_manager(zone_id)
                dm.ping()
            except Exception as exc:
                logger.info("Update check: zone %s unreachable: %s", zone_id, exc)
                continue

            def one(item, dm=dm):
                try:
                    return item[0], check_image(dm, item[1], remote), None
                except Exception as exc:
                    return item[0], None, exc

            with ThreadPoolExecutor(max_workers=UPDATE_CHECK_CONCURRENCY) as ex:
                outcomes = list(ex.map(one, images))
            for image_id, outcome, error in outcomes:
                if error is not None:
                    logger.info("Update check of image %s on zone %s failed: %s", image_id, zone_id, error)
                    continue
                store_check(db, image_id, zone_id, outcome)
                if outcome is not None:
                    checked += 1
            db.commit()
        return checked
    finally:
        db.close()


def update_outdated(zone_id: int, image_ids: list[int]) -> None:
    """Pull each outdated image on a zone, one after another, then re-check."""
    from server.db import SessionLocal
    from server.docker_manager import get_docker_manager

    db = SessionLocal()
    try:
        refs = [r for (r,) in db.execute(
            select(WorkspaceImage.docker_image).where(WorkspaceImage.id.in_(image_ids))
        ).all()]
    finally:
        db.close()
    dm = get_docker_manager(zone_id)
    for ref in dict.fromkeys(refs):
        try:
            if not dm.is_pulling(ref):
                dm.pull_image_blocking(ref)
        except Exception as exc:
            logger.warning("Updating %s on zone %s failed: %s", ref, zone_id, exc)
    run_update_checks([zone_id], image_ids)


# ── Scheduler ─────────────────────────────────────────────────────────────────

def _fresh_install(db: Session) -> bool:
    return (
        settings_store.get_catalog_baseline_at(db) is None
        and not db.scalar(select(func.count()).select_from(WorkspaceImage))
    )


async def scheduler_tick(force: bool = False) -> Optional[dict]:
    """One scheduler wake-up: when a sync is due, run it, then the update
    checks. Returns the sync result (None when nothing was due)."""
    from server.db import SessionLocal

    db = SessionLocal()
    try:
        if not force and not sync_due(db):
            return None
        try:
            result = await run_sync(db)
        except SyncBusy:
            return None
    finally:
        db.close()
    loop = asyncio.get_running_loop()
    try:
        await loop.run_in_executor(None, run_update_checks)
    except Exception as exc:
        logger.warning("Scheduled image update checks failed: %s", exc)
    return result


async def scheduler(first_delay: float = SCHEDULER_FIRST_DELAY, tick: float = SCHEDULER_TICK) -> None:
    """Lifespan task: seed a fresh install right away, then wake every ``tick``
    seconds (first check after ``first_delay``) and sync when due."""
    from server.db import SessionLocal

    try:
        db = SessionLocal()
        try:
            fresh = _fresh_install(db)
        finally:
            db.close()
        if fresh:
            await scheduler_tick(force=True)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.warning("Catalog first-run seed failed: %s", exc)
    await asyncio.sleep(first_delay)
    while True:
        try:
            await scheduler_tick()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Catalog scheduler error: %s", exc)
        await asyncio.sleep(tick)
