"""Tests for server.catalog_sync: probes and their cache, the diff, linking,
overrides/conflicts, auto-add, the safety rails, the scheduler and update
checks. All network is faked (catalog_fakes)."""

import asyncio
import json
import threading
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest
from sqlalchemy import select

from server import catalog_sync, settings_store
from server.db import SessionLocal
from server.models import CatalogEntry, CatalogSource, ImageUpdateState, WorkspaceImage, Zone
from server.tests.catalog_fakes import FakeGitHub, api, lsio
from server.tests.helpers import add_image

# The real fetcher (the autouse fixture swaps the module attribute per test).
_REAL_FETCH_TEXT = catalog_sync._fetch_text

WEBTOP_TAGS = [{"tag": "latest", "desc": "XFCE Alpine"}, {"tag": "ubuntu-kde", "desc": "KDE Ubuntu"}]


def _upstream(**overrides):
    images = {
        "webtop": lsio("webtop", category="Remote Desktop", tags=WEBTOP_TAGS),
        "chromium": lsio("chromium", category="Web Browser"),
        "vscodium": lsio("vscodium", category="Programming"),
        "zen": lsio("zen", category="Web Browser", description="[Zen Browser](https://zen-browser.app/) calm"),
        "librewolf": lsio("librewolf", category="Web Browser"),
        "handbrake": lsio("handbrake", category="Video"),
        "nginx": lsio("nginx", category="Web Server"),
    }
    images.update(overrides)
    return [i for i in images.values() if i is not None]


def _github():
    gh = FakeGitHub()
    gh.selkies("webtop", wayland=True)
    gh.selkies("chromium", cli="CHROME_CLI", wayland=True)
    gh.selkies("vscodium", wayland=True)
    gh.selkies("zen", dockerfile_extra="RUN install zen-browser\n", wayland=True)
    gh.selkies("librewolf", cli="LIBREWOLF_CLI", dockerfile_extra="RUN install librewolf\n", wayland=True)
    gh.selkies("handbrake", branch="main")  # no wayland, main branch
    gh.plain("nginx")
    return gh


def _sync(images=None, reset=False, **kw):
    db = SessionLocal()
    try:
        images = _upstream() if images is None else images
        return asyncio.run(catalog_sync.run_sync(db, reset=reset, fetch=api(images), **kw))
    finally:
        db.close()


def _rows():
    db = SessionLocal()
    try:
        return {r.docker_image: r for r in db.scalars(select(WorkspaceImage)).all()}
    finally:
        db.close()


def _entries():
    db = SessionLocal()
    try:
        return {e.key: e for e in db.scalars(select(CatalogEntry)).all()}
    finally:
        db.close()


def _update(model, where, **values):
    db = SessionLocal()
    try:
        obj = db.scalar(select(model).where(where))
        for k, v in values.items():
            setattr(obj, k, v)
        db.commit()
    finally:
        db.close()


def _set(key, value):
    db = SessionLocal()
    try:
        settings_store.set_setting(db, key, value)
    finally:
        db.close()


K = "lscr.io/linuxserver/"


# ── Discovery and the first run ───────────────────────────────────────────────

def test_first_sync_discovers_entries_and_seeds_featured(monkeypatch):
    gh = _github().install(monkeypatch)
    result = _sync()
    assert result["ok"], result
    entries = _entries()
    assert set(entries) == {
        K + "webtop:latest", K + "webtop:ubuntu-kde", K + "chromium:latest", K + "vscodium:latest",
        K + "zen:latest", K + "librewolf:latest", K + "handbrake:latest",
    }
    assert result["new_upstream"] == 7 and result["total_entries"] == 7
    assert entries[K + "zen:latest"].image_type == "browser" and entries[K + "zen:latest"].url_env is None
    assert entries[K + "librewolf:latest"].url_env == "LIBREWOLF_CLI"
    assert json.loads(entries[K + "librewolf:latest"].capabilities) == {"dark": False, "fullscreen": False}
    assert json.loads(entries[K + "handbrake:latest"].capabilities) == {"wayland": False}
    assert entries[K + "webtop:ubuntu-kde"].name == "Webtop — KDE Ubuntu"
    # Empty install: the featured entries (curated sets) are added, enabled.
    rows = _rows()
    assert set(rows) == {K + "webtop:latest", K + "webtop:ubuntu-kde", K + "chromium:latest", K + "vscodium:latest"}
    assert all(r.enabled and r.catalog_key == r.docker_image for r in rows.values())
    assert rows[K + "chromium:latest"].url_env == "CHROME_CLI"
    assert result["added"] == 4
    # Probes used the image's GitHub repo, master then main.
    assert gh.url("handbrake", "main", "Dockerfile") in gh.calls
    db = SessionLocal()
    try:
        assert settings_store.get_catalog_baseline_at(db)
        last = settings_store.get_catalog_last_sync(db)
        assert last["result"]["ok"] and last["upstream_count"] == 7
    finally:
        db.close()


def test_upgrade_with_existing_rows_does_not_seed(monkeypatch):
    _github().install(monkeypatch)
    add_image(name="Mine", docker_image="example/mine:1")
    result = _sync()
    assert result["ok"] and result["added"] == 0
    assert set(_rows()) == {"example/mine:1"}


def test_probe_cache_hits_and_reprobes(monkeypatch):
    gh = _github().install(monkeypatch)
    _sync()
    first = len(gh.calls)
    assert first > 0
    gh.calls.clear()
    _sync()
    assert gh.calls == [], "cached probes must not hit GitHub"
    # A new upstream version re-probes that image only.
    _sync(_upstream(chromium=lsio("chromium", category="Web Browser", version="2.0-ls2")))
    assert gh.calls and all("/docker-chromium/" in u for u in gh.calls)
    # A probe older than 7 days is redone.
    gh.calls.clear()
    old = catalog_sync._now() - timedelta(days=8)
    _update(CatalogSource, CatalogSource.base_name == "vscodium", probed_at=old)
    _sync(_upstream(chromium=lsio("chromium", category="Web Browser", version="2.0-ls2")))
    assert gh.calls and all("/docker-vscodium/" in u for u in gh.calls)


def test_failed_probe_keeps_last_good_and_retries_after_an_hour(monkeypatch):
    gh = _github().install(monkeypatch)
    _sync()
    gh.failing.add("librewolf")
    bumped = _upstream(librewolf=lsio("librewolf", category="Web Browser,Privacy", version="9-ls9"))
    result = _sync(bumped)
    assert result["ok"] and result["probe_failed"] == ["librewolf"]
    entry = _entries()[K + "librewolf:latest"]
    # Built from the last good facts: still there, and the API's changes applied.
    assert entry.status == "available" and entry.url_env == "LIBREWOLF_CLI"
    assert entry.category == "Web Browser,Privacy" and entry.upstream_version == "9-ls9"
    db = SessionLocal()
    try:
        src = db.get(CatalogSource, "librewolf")
        assert src.ok is False and "503" in src.error and src.url_env == "LIBREWOLF_CLI"
    finally:
        db.close()
    # Within the hour: no retry.
    gh.calls.clear()
    _sync(bumped)
    assert not any("/docker-librewolf/" in u for u in gh.calls)
    # After an hour: retried (and it works again).
    gh.failing.clear()
    _update(CatalogSource, CatalogSource.base_name == "librewolf", probed_at=catalog_sync._now() - timedelta(hours=2))
    result = _sync(bumped)
    assert result["probe_failed"] == []
    db = SessionLocal()
    try:
        assert db.get(CatalogSource, "librewolf").ok is True
    finally:
        db.close()


def test_never_probed_images_are_skipped_but_curated_ones_fall_back(monkeypatch):
    gh = _github().install(monkeypatch)
    gh.failing.update({"handbrake", "chromium"})
    result = _sync()
    assert result["ok"]
    assert result["probe_failed"] == ["chromium", "handbrake"]
    entries = _entries()
    assert K + "handbrake:latest" not in entries
    # Curated: known Selkies, with the curated start-URL variable.
    assert entries[K + "chromium:latest"].url_env == "CHROME_CLI"


def test_probe_time_budget(monkeypatch):
    gh = _github()

    async def slow(_client, url):
        if "/docker-handbrake/" in url:
            await asyncio.sleep(5)
        return await gh.fetch(_client, url)

    monkeypatch.setattr(catalog_sync, "_fetch_text", slow)
    result = _sync(probe_budget=0.5)
    assert result["ok"] and "handbrake" in result["probe_failed"]
    db = SessionLocal()
    try:
        assert db.get(CatalogSource, "handbrake") is None  # nothing cached for it
        assert db.get(CatalogSource, "librewolf").ok
    finally:
        db.close()


# ── Safety rails ──────────────────────────────────────────────────────────────

def test_api_failure_changes_nothing(monkeypatch):
    _github().install(monkeypatch)
    _sync()
    before_rows = {k: (r.name, r.enabled) for k, r in _rows().items()}

    async def boom():
        raise httpx.ConnectError("down")

    db = SessionLocal()
    try:
        result = asyncio.run(catalog_sync.run_sync(db, fetch=boom))
        assert result["ok"] is False and "down" in result["error"]
        last = settings_store.get_catalog_last_sync(db)
        assert last["result"]["ok"] is False and last["upstream_count"] == 7
    finally:
        db.close()
    assert {k: (r.name, r.enabled) for k, r in _rows().items()} == before_rows
    assert all(e.status == "available" for e in _entries().values())


def test_partial_upstream_answer_is_refused(monkeypatch):
    _github().install(monkeypatch)
    _sync()
    result = _sync([lsio("webtop", category="Remote Desktop", tags=WEBTOP_TAGS), lsio("chromium")])
    assert result["ok"] is False and "under half" in result["error"]
    assert all(e.status == "available" for e in _entries().values())
    # Empty answers are refused too, even on a first run.
    assert _sync([])["ok"] is False


def test_concurrent_sync_is_refused():
    assert catalog_sync._lock.acquire(blocking=False)
    try:
        with pytest.raises(catalog_sync.SyncBusy):
            _sync()
        assert catalog_sync.is_running()
    finally:
        catalog_sync._lock.release()
    assert not catalog_sync.is_running()


# ── Upstream changes ──────────────────────────────────────────────────────────

def test_removed_and_deprecated_upstream_never_touch_images(monkeypatch):
    _github().install(monkeypatch)
    _sync()
    images = _upstream(vscodium=None, webtop=lsio("webtop", category="Remote Desktop", tags=[WEBTOP_TAGS[0]]))
    images.append(lsio("chromium", category="Web Browser", deprecated=True))
    images = [i for i in images if not (i["name"] == "chromium" and not i["deprecated"])]
    result = _sync(images)
    assert result["ok"]
    assert result["removed_upstream"] == 2 and result["deprecated"] == 1
    entries = _entries()
    assert entries[K + "vscodium:latest"].status == "removed"
    assert entries[K + "webtop:ubuntu-kde"].status == "removed"
    assert entries[K + "chromium:latest"].status == "deprecated"
    rows = _rows()
    assert len(rows) == 4 and all(r.enabled for r in rows.values())
    # They come back: available again.
    result = _sync()
    assert result["ok"]
    assert all(e.status == "available" for e in _entries().values())


def test_not_selkies_anymore_is_removed(monkeypatch):
    gh = _github().install(monkeypatch)
    _sync()
    gh.plain("handbrake", branch="main")
    _sync(_upstream(handbrake=lsio("handbrake", category="Video", version="2-ls2")))
    assert _entries()[K + "handbrake:latest"].status == "removed"


def test_linked_rows_follow_upstream_and_logo_change_clears_icon(monkeypatch):
    _github().install(monkeypatch)
    _sync()
    _update(WorkspaceImage, WorkspaceImage.docker_image == K + "vscodium:latest", icon_png=b"png")
    changed = lsio("vscodium", category="Programming,IDE", logo="https://logo.example/new.png",
                   description="[VSCodium Editor](u) **free**")
    result = _sync(_upstream(vscodium=changed))
    assert result["ok"] and result["updated"] >= 1
    row = _rows()[K + "vscodium:latest"]
    assert row.logo_url == "https://logo.example/new.png" and row.icon_png is None
    assert row.category == "Programming,IDE"
    assert row.description == "VSCodium Editor free"
    assert row.name == "VSCodium"  # curated name wins over the description's


# ── Linking, overrides and conflicts ──────────────────────────────────────────

def test_first_link_turns_admin_changes_into_overrides(monkeypatch):
    _github().install(monkeypatch)
    add_image(name="My Chrome", docker_image=K + "chromium", image_type="browser", url_env="CHROME_CLI",
              logo_url=None)
    _update(WorkspaceImage, WorkspaceImage.name == "My Chrome",
            description="[Chromium](https://x.org) does things")  # raw markdown from an old seed
    add_image(name="VSCodium", docker_image=K + "vscodium:latest", image_type="desktop")  # wrong old seed
    add_image(name="Custom", docker_image="example/custom:1")
    result = _sync()
    assert result["ok"] and result["conflicts"] == 0
    rows = _rows()
    chrome = rows[K + "chromium:latest"]  # tagless ref spelled out
    assert chrome.catalog_key == K + "chromium:latest"
    assert json.loads(chrome.overrides) == ["name"]
    assert chrome.name == "My Chrome"
    assert chrome.logo_url == "https://logo.example/chromium.png"  # empty: filled in
    assert chrome.description == "Chromium does things"
    assert chrome.category == "Web Browser"
    code = rows[K + "vscodium:latest"]
    assert code.image_type == "app" and code.overrides is None
    assert rows["example/custom:1"].catalog_key is None


def test_first_link_corrects_the_old_edge_start_url_variable(monkeypatch):
    gh = _github()
    gh.selkies("msedge", cli="EDGE_CLI", wayland=True).install(monkeypatch)
    add_image(name="Edge", docker_image=K + "msedge:latest", image_type="browser", url_env="MSEDGE_CLI")
    add_image(name="Librewolf", docker_image=K + "librewolf:latest", image_type="browser", url_env="MY_CLI")
    assert _sync(_upstream(msedge=lsio("msedge", category="Web Browser")))["ok"]
    rows = _rows()
    assert rows[K + "msedge:latest"].url_env == "EDGE_CLI" and rows[K + "msedge:latest"].overrides is None
    # Only the old seed value is corrected; an admin's own value is an override.
    assert rows[K + "librewolf:latest"].url_env == "MY_CLI"
    assert json.loads(rows[K + "librewolf:latest"].overrides) == ["url_env"]


def test_upstream_change_to_an_overridden_field_is_a_conflict(monkeypatch):
    _github().install(monkeypatch)
    add_image(name="My Chrome", docker_image=K + "chromium:latest", image_type="browser", url_env="CHROME_CLI")
    _sync()
    renamed = lsio("chromium", category="Web Browser,Privacy", version="2")
    result = _sync(_upstream(chromium=renamed))
    assert result["conflicts"] == 0  # name upstream didn't change (curated "Chromium")
    row = _rows()[K + "chromium:latest"]
    assert row.category == "Web Browser,Privacy"  # not overridden: applied
    # Override the category, then upstream changes it again.
    _update(WorkspaceImage, WorkspaceImage.id == row.id, category="Mine",
            overrides=json.dumps(["category", "name"]))
    result = _sync(_upstream(chromium=lsio("chromium", category="Web Browser", version="3")))
    assert result["conflicts"] == 1
    row = _rows()[K + "chromium:latest"]
    assert row.category == "Mine"
    assert json.loads(row.conflicts) == {"category": "Web Browser"}
    # Same upstream again: no new conflict counted.
    assert _sync(_upstream(chromium=lsio("chromium", category="Web Browser", version="3")))["conflicts"] == 0
    # Reset applies upstream everywhere.
    result = _sync(_upstream(chromium=lsio("chromium", category="Web Browser", version="3")), reset=True)
    row = _rows()[K + "chromium:latest"]
    assert row.category == "Web Browser" and row.name == "Chromium"
    assert row.overrides is None and row.conflicts is None


def test_upstream_catching_up_with_an_override_drops_it(monkeypatch):
    _github().install(monkeypatch)
    _sync()
    _update(WorkspaceImage, WorkspaceImage.docker_image == K + "vscodium:latest", category="IDE",
            overrides=json.dumps(["category"]))
    _sync(_upstream(vscodium=lsio("vscodium", category="IDE", version="2")))
    row = _rows()[K + "vscodium:latest"]
    assert row.overrides is None and row.conflicts is None


def test_name_collision_keeps_current_name_with_a_warning(monkeypatch):
    _github().install(monkeypatch)
    add_image(name="Firefox thing", docker_image=K + "librewolf:latest", image_type="browser",
              url_env="LIBREWOLF_CLI")
    add_image(name="Librewolf", docker_image="example/other:1")
    _sync()
    _update(WorkspaceImage, WorkspaceImage.docker_image == K + "librewolf:latest", overrides=None)
    result = _sync()
    assert any("Librewolf" in w for w in result["warnings"])
    assert _rows()[K + "librewolf:latest"].name == "Firefox thing"


def test_detected_capabilities_respect_cap_overrides(monkeypatch):
    gh = _github().install(monkeypatch)
    add_image(name="HB", docker_image=K + "handbrake:latest", image_type="app")
    _sync()
    row = _rows()[K + "handbrake:latest"]
    assert json.loads(row.capabilities) == {"wayland": False}
    # Admin overrides wayland on; upstream later gains wayland -> overrides converge.
    _update(WorkspaceImage, WorkspaceImage.id == row.id, capabilities=json.dumps({"wayland": True}),
            overrides=json.dumps(["cap:wayland"]))
    gh.selkies("handbrake", branch="main", wayland=True)
    _sync(_upstream(handbrake=lsio("handbrake", category="Video", version="2")))
    row = _rows()[K + "handbrake:latest"]
    assert row.overrides is None and row.capabilities is None
    # Admin turns it off; upstream loses wayland again -> conflict, value kept.
    _update(WorkspaceImage, WorkspaceImage.id == row.id, capabilities=json.dumps({"wayland": False}),
            overrides=json.dumps(["cap:wayland"]))
    gh.selkies("handbrake", branch="main", wayland=False)
    gh.files.pop(gh.url("handbrake", "main", "root/defaults/autostart_wayland"))
    result = _sync(_upstream(handbrake=lsio("handbrake", category="Video", version="3")))
    row = _rows()[K + "handbrake:latest"]
    # Upstream now agrees with the admin (wayland off): override dropped, no conflict.
    assert result["conflicts"] == 0 and row.overrides is None
    assert json.loads(row.capabilities) == {"wayland": False}


def test_cap_conflict_when_upstream_moves_away(monkeypatch):
    gh = _github().install(monkeypatch)
    add_image(name="HB", docker_image=K + "handbrake:latest", image_type="app")
    _sync()
    row = _rows()[K + "handbrake:latest"]
    _update(WorkspaceImage, WorkspaceImage.id == row.id, capabilities=json.dumps({"wayland": False, "gpu": False}),
            overrides=json.dumps(["cap:gpu", "cap:wayland"]))
    gh.selkies("handbrake", branch="main", wayland=True)
    result = _sync(_upstream(handbrake=lsio("handbrake", category="Video", version="2")))
    row = _rows()[K + "handbrake:latest"]
    assert result["conflicts"] == 1
    assert json.loads(row.conflicts) == {"cap:wayland": True}
    assert json.loads(row.capabilities) == {"gpu": False, "wayland": False}


# ── Auto-add and hiding ───────────────────────────────────────────────────────

def test_new_upstream_entries_per_auto_add(monkeypatch):
    gh = _github().install(monkeypatch)
    _sync()
    gh.selkies("obsidian2", wayland=True)
    gh.selkies("kdenlive2", wayland=True)
    result = _sync(_upstream(obsidian2=lsio("obsidian2")))
    assert result["new_upstream"] == 1 and result["added"] == 0  # 'off'
    db = SessionLocal()
    try:
        assert catalog_sync.status(db)["new_count"] == 1
    finally:
        db.close()
    _set(settings_store.KEY_CATALOG_AUTO_ADD, "disabled")
    result = _sync(_upstream(obsidian2=lsio("obsidian2"), kdenlive2=lsio("kdenlive2")))
    assert result["added"] == 1
    assert _rows()[K + "kdenlive2:latest"].enabled is False
    assert K + "obsidian2:latest" not in _rows()  # not new this run


def test_entries_already_known_are_never_auto_added(monkeypatch):
    """Only entries first seen in this run are auto-added: one the admin hid
    (deleted its image) stays out."""
    gh = _github().install(monkeypatch)
    _sync()
    _set(settings_store.KEY_CATALOG_AUTO_ADD, "enabled")
    gh.selkies("newapp")
    db = SessionLocal()
    try:
        db.add(CatalogEntry(key=K + "newapp:latest", base_name="newapp", tag="latest", name="Newapp",
                            image_type="app", internal_port=3000, status="available", hidden=True,
                            featured=False, first_seen_at=catalog_sync._now(),
                            last_seen_at=catalog_sync._now(), changed_at=catalog_sync._now()))
        db.commit()
    finally:
        db.close()
    result = _sync(_upstream(newapp=lsio("newapp")))
    assert result["added"] == 0 and K + "newapp:latest" not in _rows()


def test_hand_added_lsio_image_gets_a_logo(monkeypatch):
    _github().install(monkeypatch)
    add_image(name="Nginx", docker_image=K + "nginx:latest", logo_url=None)
    _sync()
    row = _rows()[K + "nginx:latest"]
    assert row.logo_url == "https://logo.example/nginx.png" and row.catalog_key is None


# ── _fetch_text (the real one, against a fake transport) ──────────────────────

def _client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_fetch_text_404_retry_cap_and_give_up(monkeypatch):
    async def no_sleep(_s):
        return None

    monkeypatch.setattr(catalog_sync.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(catalog_sync, "PROBE_ATTEMPTS", 3)
    calls = {"n": 0}

    def flaky(request):
        calls["n"] += 1
        if request.url.path.endswith("/missing"):
            return httpx.Response(404)
        if request.url.path.endswith("/big"):
            return httpx.Response(200, content=b"x" * (catalog_sync.PROBE_FILE_MAX_BYTES + 5000))
        if request.url.path.endswith("/down"):
            return httpx.Response(503)
        if request.url.path.endswith("/forbidden"):
            return httpx.Response(403)
        return httpx.Response(200, text="ok") if calls["n"] >= 2 else httpx.Response(502)

    async def run():
        async with _client(flaky) as client:
            assert await _REAL_FETCH_TEXT(client, "https://raw.example/missing") is None
            calls["n"] = 0
            assert await _REAL_FETCH_TEXT(client, "https://raw.example/flaky") == "ok"
            assert calls["n"] == 2
            assert len(await _REAL_FETCH_TEXT(client, "https://raw.example/big")) == catalog_sync.PROBE_FILE_MAX_BYTES
            calls["n"] = 0
            with pytest.raises(catalog_sync.ProbeError):
                await _REAL_FETCH_TEXT(client, "https://raw.example/down")
            assert calls["n"] == 3
            with pytest.raises(catalog_sync.ProbeError):
                await _REAL_FETCH_TEXT(client, "https://raw.example/forbidden")

    asyncio.run(run())


def test_probe_uses_github_url_repo_and_main_branch(monkeypatch):
    files = {
        "https://raw.githubusercontent.com/linuxserver/docker-firefox-esr/main/Dockerfile":
            "FROM ghcr.io/linuxserver/baseimage-selkies:x\nRUN firefox-esr\n",
        "https://raw.githubusercontent.com/linuxserver/docker-firefox-esr/main/root/defaults/autostart":
            "firefox ${FIREFOXESR_CLI}",
    }

    def handler(request):
        text = files.get(str(request.url))
        return httpx.Response(200, text=text) if text is not None else httpx.Response(404)

    async def run():
        async with _client(handler) as client:
            img = lsio("ffesr", github_url="https://github.com/linuxserver/docker-firefox-esr",
                       changelog=[{"date": "1", "desc": "Add wayland support"}])
            return await catalog_sync.probe_source(client, img, asyncio.Semaphore(2))

    monkeypatch.setattr(catalog_sync, "_fetch_text", _REAL_FETCH_TEXT)
    facts = asyncio.run(run())
    assert facts == {"is_selkies": True, "url_env": "FIREFOXESR_CLI", "engine": "firefox", "wayland": True}


# ── Scheduler ─────────────────────────────────────────────────────────────────

def test_sync_due_and_next_run(monkeypatch):
    db = SessionLocal()
    try:
        assert catalog_sync.sync_due(db)  # never synced
        now = catalog_sync._now()
        settings_store.set_catalog_last_sync(db, {"started_at": catalog_sync._iso(now), "result": {"ok": True}})
        assert not catalog_sync.sync_due(db)
        assert catalog_sync.sync_due(db, now + timedelta(hours=24, minutes=1))
        settings_store.set_catalog_last_sync(db, {"started_at": catalog_sync._iso(now), "result": {"ok": False}})
        assert catalog_sync.sync_due(db, now + timedelta(hours=1, minutes=1))  # failed: retry after an hour
        settings_store.set_setting(db, settings_store.KEY_CATALOG_SYNC_INTERVAL_HOURS, "0")
        assert catalog_sync.next_run_at(db) is None and not catalog_sync.sync_due(db, now + timedelta(days=30))
    finally:
        db.close()


def test_scheduler_tick_runs_sync_then_update_checks(monkeypatch):
    _github().install(monkeypatch)
    monkeypatch.setattr("server.catalog.fetch_linuxserver_images", api(_upstream()))
    checks = []
    monkeypatch.setattr(catalog_sync, "run_update_checks", lambda *a, **k: checks.append(a) or 0)
    result = asyncio.run(catalog_sync.scheduler_tick())
    assert result and result["ok"] and checks == [()]
    # Not due again right after.
    assert asyncio.run(catalog_sync.scheduler_tick()) is None
    assert len(checks) == 1


class _Stop(Exception):
    pass


def test_scheduler_seeds_a_fresh_install_then_waits(monkeypatch):
    calls = []
    sleeps = []

    async def fake_tick(force=False):
        calls.append(force)

    async def stop_sleep(seconds):
        sleeps.append(seconds)
        raise _Stop()

    monkeypatch.setattr(catalog_sync, "scheduler_tick", fake_tick)
    monkeypatch.setattr(catalog_sync.asyncio, "sleep", stop_sleep)
    with pytest.raises(_Stop):
        asyncio.run(catalog_sync.scheduler())
    assert calls == [True] and sleeps == [catalog_sync.SCHEDULER_FIRST_DELAY]
    calls.clear()
    add_image()
    with pytest.raises(_Stop):
        asyncio.run(catalog_sync.scheduler())
    assert calls == []


# ── Update checks ─────────────────────────────────────────────────────────────

def _fake_dm(present: dict[str, list[str]], unreachable=False):
    dm = MagicMock()
    if unreachable:
        dm.ping.side_effect = RuntimeError("zone down")
    dm.image_info.side_effect = lambda ref: (
        {"size": 1, "updated_at": None, "repo_digests": present[ref]} if ref in present else None
    )
    return dm


def test_run_update_checks_writes_state_per_zone(monkeypatch):
    a = add_image(name="A", docker_image="example/a:1")
    b = add_image(name="B", docker_image="example/b:1")
    c = add_image(name="C", docker_image="example/c:1")
    db = SessionLocal()
    try:
        db.add(Zone(id=5, name="z5", status="enrolled"))
        db.add(Zone(id=6, name="z6", status="offline"))
        db.add(ImageUpdateState(image_id=c, zone_id=0, up_to_date=True, checked_at=catalog_sync._now()))
        db.commit()
    finally:
        db.close()
    managers = {
        0: _fake_dm({"example/a:1": ["example/a@sha256:old"], "example/b:1": ["example/b@sha256:same"]}),
        5: _fake_dm({}, unreachable=True),
    }
    monkeypatch.setattr("server.docker_manager.get_docker_manager", lambda zone_id=0: managers[zone_id])
    lookups = []
    lock = threading.Lock()

    def remote(ref):
        with lock:
            lookups.append(ref)
        return {"example/a:1": "sha256:new", "example/b:1": "sha256:same"}.get(ref)

    monkeypatch.setattr("server.registry.remote_digest", remote)
    assert catalog_sync.run_update_checks() == 2
    db = SessionLocal()
    try:
        states = {(s.image_id, s.zone_id): s for s in db.scalars(select(ImageUpdateState)).all()}
    finally:
        db.close()
    assert states[(a, 0)].up_to_date is False and states[(a, 0)].remote_digest == "sha256:new"
    assert states[(b, 0)].up_to_date is True
    assert (c, 0) not in states  # no longer on the zone: dropped
    assert not any(z == 5 for _, z in states)
    assert sorted(lookups) == ["example/a:1", "example/b:1"]
    db = SessionLocal()
    try:
        assert catalog_sync.reachable_zone_ids(db) == [0, 5]
    finally:
        db.close()


def test_update_outdated_pulls_sequentially_then_rechecks(monkeypatch):
    a = add_image(name="A", docker_image="example/a:1")
    dm = _fake_dm({"example/a:1": ["example/a@sha256:new"]})
    dm.is_pulling.return_value = False
    monkeypatch.setattr("server.docker_manager.get_docker_manager", lambda zone_id=0: dm)
    monkeypatch.setattr("server.registry.remote_digest", lambda ref: "sha256:new")
    catalog_sync.update_outdated(0, [a])
    dm.pull_image_blocking.assert_called_once_with("example/a:1")
    db = SessionLocal()
    try:
        assert db.get(ImageUpdateState, (a, 0)).up_to_date is True
    finally:
        db.close()


def test_entry_capabilities_effective():
    entry = SimpleNamespace(image_type="browser", url_env=None, capabilities=None)
    caps = catalog_sync.entry_capabilities(entry)
    assert caps["start_url"] is False and caps["kiosk"] is False
