"""API tests for the dynamic image catalog: /manage, PATCH overrides and
capabilities, resolve, delete/hide, bulk, Browse catalog, sync status and
settings, update checks. Network is faked (catalog_fakes)."""

import json

from sqlalchemy import select

import server.routers.images as images_router
from server import catalog_sync
from server.db import SessionLocal
from server.models import CatalogEntry, ImageUpdateState, WorkspaceImage
from server.tests.catalog_fakes import FakeGitHub, api, lsio
from server.tests.helpers import add_image, auth_header, create_user_via_admin, login, setup_admin

K = "lscr.io/linuxserver/"


def _upstream():
    return [
        lsio("webtop", category="Remote Desktop",
             tags=[{"tag": "latest", "desc": "XFCE Alpine"}, {"tag": "ubuntu-kde", "desc": "KDE Ubuntu"}]),
        lsio("chromium", category="Web Browser"),
        lsio("vscodium", category="Programming"),
        lsio("zen", category="Web Browser", description="[Zen Browser](https://zen-browser.app/) calm"),
        lsio("handbrake", category="Video"),
    ]


def _install(monkeypatch, images=None):
    gh = FakeGitHub()
    gh.selkies("webtop", wayland=True)
    gh.selkies("chromium", cli="CHROME_CLI", wayland=True)
    gh.selkies("vscodium", wayland=True)
    gh.selkies("zen", dockerfile_extra="RUN zen-browser\n", wayland=True)
    gh.selkies("handbrake")
    gh.install(monkeypatch)
    monkeypatch.setattr(images_router, "fetch_linuxserver_images", api(images or _upstream()))
    return gh


def _synced(client, monkeypatch, images=None):
    """Admin token after a first sync (which seeds webtop x2, chromium, vscodium)."""
    token, _ = setup_admin(client)
    _install(monkeypatch, images)
    resp = client.post("/api/images/sync", headers=auth_header(token))
    assert resp.status_code == 200 and resp.json()["ok"], resp.text
    return token


def _user_token(client, admin_token, name="alice"):
    create_user_via_admin(client, admin_token, name)
    client.cookies.clear()
    return login(client, name, "password123").json()["access_token"]


def _manage(client, token):
    resp = client.get("/api/images/manage", headers=auth_header(token))
    assert resp.status_code == 200, resp.text
    return {i["docker_image"]: i for i in resp.json()}


def _row(image_id):
    db = SessionLocal()
    try:
        return db.get(WorkspaceImage, image_id)
    finally:
        db.close()


# ── Listing ───────────────────────────────────────────────────────────────────

def test_manage_lists_disabled_images_but_the_user_list_does_not(client, monkeypatch):
    token = _synced(client, monkeypatch)
    rows = _manage(client, token)
    code = rows[K + "vscodium:latest"]
    resp = client.patch(f"/api/images/{code['id']}", json={"enabled": False}, headers=auth_header(token))
    assert resp.status_code == 200
    assert code["id"] in {i["id"] for i in client.get("/api/images/manage", headers=auth_header(token)).json()}
    assert code["id"] not in {i["id"] for i in client.get("/api/images", headers=auth_header(token)).json()}


def test_manage_shape(client, monkeypatch):
    token = _synced(client, monkeypatch)
    add_image(name="Custom", docker_image="registry.example/team/app:v2")
    rows = _manage(client, token)
    chrome = rows[K + "chromium:latest"]
    assert chrome["catalog_key"] == K + "chromium:latest"
    assert chrome["base_name"] == "chromium" and chrome["tag"] == "latest"
    assert chrome["category"] == "Web Browser"
    assert chrome["upstream"]["status"] == "available"
    assert chrome["upstream"]["architectures"] == ["x86_64", "arm64"]
    assert chrome["upstream"]["version"] == "1.0-ls1"
    assert chrome["overrides"] == [] and chrome["conflicts"] == {}
    assert chrome["capabilities"]["start_url"] is True
    assert chrome["capabilities_explicit"] == {} and chrome["capabilities_detected"] == {}
    assert chrome["capabilities_base"]["kiosk"] is True
    custom = rows["registry.example/team/app:v2"]
    assert custom["upstream"] is None and custom["catalog_key"] is None
    assert custom["base_name"] == "app" and custom["tag"] == "v2"


def test_manage_and_catalog_require_admin(client, monkeypatch):
    token = _synced(client, monkeypatch)
    user = _user_token(client, token)
    for path in ("/api/images/manage", "/api/images/catalog", "/api/images/sync-status", "/api/images/updates"):
        assert client.get(path, headers=auth_header(user)).status_code == 403, path
    assert client.post("/api/images/catalog/add", json={"keys": []}, headers=auth_header(user)).status_code == 403
    assert client.post("/api/images/bulk", json={"ids": [], "action": "enable"},
                       headers=auth_header(user)).status_code == 403
    # Capability descriptions are for everyone.
    caps = client.get("/api/images/capabilities", headers=auth_header(user))
    assert caps.status_code == 200 and "start_url" in caps.json() and "wayland" in caps.json()


# ── PATCH: overrides and capabilities ─────────────────────────────────────────

def test_patch_tracks_overrides(client, monkeypatch):
    token = _synced(client, monkeypatch)
    code = _manage(client, token)[K + "vscodium:latest"]
    resp = client.patch(f"/api/images/{code['id']}", json={"name": "Code", "internal_port": 3000},
                        headers=auth_header(token))
    assert resp.status_code == 200, resp.text
    assert resp.json()["overrides"] == ["name"]  # port unchanged: no override
    resp = client.patch(f"/api/images/{code['id']}", json={"name": "VSCodium"}, headers=auth_header(token))
    assert resp.json()["overrides"] == []
    # A sync leaves an overridden field alone.
    client.patch(f"/api/images/{code['id']}", json={"name": "Code"}, headers=auth_header(token))
    client.post("/api/images/sync", headers=auth_header(token))
    assert _row(code["id"]).name == "Code"


def test_patch_name_clash_is_409(client, monkeypatch):
    token = _synced(client, monkeypatch)
    rows = _manage(client, token)
    resp = client.patch(f"/api/images/{rows[K + 'vscodium:latest']['id']}", json={"name": "Chromium"},
                        headers=auth_header(token))
    assert resp.status_code == 409


def test_patch_capabilities_on_a_catalog_image(client, monkeypatch):
    token = _synced(client, monkeypatch)
    chrome = _manage(client, token)[K + "chromium:latest"]
    url = f"/api/images/{chrome['id']}"
    resp = client.patch(url, json={"capabilities": {"kiosk": False, "gpu": None}}, headers=auth_header(token))
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["capabilities"]["kiosk"] is False
    assert body["capabilities_explicit"] == {"kiosk": False}
    assert body["overrides"] == ["cap:kiosk"]
    # Same as upstream (base) again: no longer an override.
    resp = client.patch(url, json={"capabilities": {"kiosk": True}}, headers=auth_header(token))
    assert resp.json()["overrides"] == [] and resp.json()["capabilities_explicit"] == {}
    client.patch(url, json={"capabilities": {"kiosk": False}}, headers=auth_header(token))
    resp = client.patch(url, json={"capabilities": {"kiosk": None}}, headers=auth_header(token))
    assert resp.json()["overrides"] == [] and resp.json()["capabilities"]["kiosk"] is True
    assert client.patch(url, json={"capabilities": {"teleport": True}}, headers=auth_header(token)).status_code == 400


def test_patch_capability_back_to_detected_keeps_the_detected_value(client, monkeypatch):
    token = _synced(client, monkeypatch)
    resp = client.post("/api/images/catalog/add", json={"keys": [K + "handbrake:latest"]}, headers=auth_header(token))
    hb = resp.json()["added"][0]
    assert hb["capabilities_detected"] == {"wayland": False} and hb["capabilities_explicit"] == {"wayland": False}
    url = f"/api/images/{hb['id']}"
    body = client.patch(url, json={"capabilities": {"wayland": True}}, headers=auth_header(token)).json()
    assert body["overrides"] == ["cap:wayland"] and body["capabilities"]["wayland"] is True
    body = client.patch(url, json={"capabilities": {"wayland": None}}, headers=auth_header(token)).json()
    assert body["overrides"] == [] and body["capabilities_explicit"] == {"wayland": False}


def test_patch_capabilities_on_a_custom_image(client):
    token, _ = setup_admin(client)
    img = add_image(name="Custom", docker_image="example/custom:1", image_type="desktop")
    body = client.patch(f"/api/images/{img}", json={"capabilities": {"docker": False}},
                        headers=auth_header(token)).json()
    assert body["capabilities_explicit"] == {"docker": False} and body["capabilities"]["docker"] is False
    assert body["overrides"] == []
    body = client.patch(f"/api/images/{img}", json={"capabilities": {"docker": None}},
                        headers=auth_header(token)).json()
    assert body["capabilities_explicit"] == {}


def test_patch_docker_image_unlinks(client, monkeypatch):
    token = _synced(client, monkeypatch)
    code = _manage(client, token)[K + "vscodium:latest"]
    client.patch(f"/api/images/{code['id']}", json={"name": "Code"}, headers=auth_header(token))
    body = client.patch(f"/api/images/{code['id']}", json={"docker_image": "example/code:1"},
                        headers=auth_header(token)).json()
    assert body["catalog_key"] is None and body["overrides"] == [] and body["upstream"] is None


def test_patch_empty_url_env_clears_it(client):
    token, _ = setup_admin(client)
    img = add_image(name="B", image_type="browser", url_env="CHROME_CLI")
    body = client.patch(f"/api/images/{img}", json={"url_env": ""}, headers=auth_header(token)).json()
    assert body["url_env"] is None and body["capabilities"]["start_url"] is False


def test_patch_explicit_null_clears_and_omitted_keeps(client):
    # The SPA sends null to clear an optional field; leaving it out keeps it.
    token, _ = setup_admin(client)
    img = add_image(name="B", image_type="browser", url_env="CHROME_CLI")
    client.patch(f"/api/images/{img}", json={"description": "words", "logo_url": "https://x/l.png"},
                 headers=auth_header(token))
    body = client.patch(f"/api/images/{img}", json={"description": None, "name": "B2"},
                        headers=auth_header(token)).json()
    assert body["description"] is None
    assert body["logo_url"] == "https://x/l.png" and body["url_env"] == "CHROME_CLI"
    # null on a required field is ignored, not an error.
    body = client.patch(f"/api/images/{img}", json={"name": None}, headers=auth_header(token)).json()
    assert body["name"] == "B2"


def test_resolve_upstream_resets_an_override_without_conflict(client, monkeypatch):
    # Edit's "reset to upstream" on a plain override.
    token = _synced(client, monkeypatch)
    code = _manage(client, token)[K + "vscodium:latest"]
    client.patch(f"/api/images/{code['id']}", json={"name": "Code"}, headers=auth_header(token))
    resp = client.post(f"/api/images/{code['id']}/resolve", json={"field": "name", "use": "upstream"},
                       headers=auth_header(token))
    assert resp.status_code == 200, resp.text
    assert resp.json()["name"] == "VSCodium" and resp.json()["overrides"] == []
    # "mine" still needs a real conflict, and unknown fields stay 404.
    assert client.post(f"/api/images/{code['id']}/resolve", json={"field": "name", "use": "mine"},
                       headers=auth_header(token)).status_code == 404
    assert client.post(f"/api/images/{code['id']}/resolve", json={"field": "description", "use": "upstream"},
                       headers=auth_header(token)).status_code == 404


# ── Conflicts ─────────────────────────────────────────────────────────────────

def _conflicted(client, monkeypatch):
    token = _synced(client, monkeypatch)
    code = _manage(client, token)[K + "vscodium:latest"]
    client.patch(f"/api/images/{code['id']}", json={"category": "Mine", "description": "my words"},
                 headers=auth_header(token))
    changed = [i for i in _upstream() if i["name"] != "vscodium"]
    changed.append(lsio("vscodium", category="IDE", description="new words", version="2"))
    monkeypatch.setattr(images_router, "fetch_linuxserver_images", api(changed))
    result = client.post("/api/images/sync", headers=auth_header(token)).json()
    assert result["conflicts"] == 2, result
    return token, code["id"]


def test_conflicts_show_mine_and_upstream_and_resolve(client, monkeypatch):
    token, image_id = _conflicted(client, monkeypatch)
    body = _manage(client, token)[K + "vscodium:latest"]
    assert body["conflicts"] == {
        "category": {"mine": "Mine", "upstream": "IDE"},
        "description": {"mine": "my words", "upstream": "new words"},
    }
    status = client.get("/api/images/sync-status", headers=auth_header(token)).json()
    assert status["conflict_count"] == 1
    url = f"/api/images/{image_id}/resolve"
    body = client.post(url, json={"field": "category", "use": "upstream"}, headers=auth_header(token)).json()
    assert body["category"] == "IDE" and "category" not in body["overrides"]
    assert list(body["conflicts"]) == ["description"]
    body = client.post(url, json={"field": "description", "use": "mine"}, headers=auth_header(token)).json()
    assert body["description"] == "my words" and body["overrides"] == ["description"]
    assert body["conflicts"] == {}
    assert client.post(url, json={"field": "name", "use": "mine"}, headers=auth_header(token)).status_code == 404


def test_resolve_all_with_upstream(client, monkeypatch):
    token, image_id = _conflicted(client, monkeypatch)
    body = client.post(f"/api/images/{image_id}/resolve", json={"field": None, "use": "upstream"},
                       headers=auth_header(token)).json()
    assert body["conflicts"] == {} and body["overrides"] == []
    assert body["category"] == "IDE" and body["description"] == "new words"


def test_sync_reset_drops_overrides(client, monkeypatch):
    token, image_id = _conflicted(client, monkeypatch)
    result = client.post("/api/images/sync?reset=true", headers=auth_header(token)).json()
    assert result["ok"]
    row = _row(image_id)
    assert row.overrides is None and row.conflicts is None and row.category == "IDE"


# ── Delete, hide, Browse catalog ──────────────────────────────────────────────

def test_delete_hides_the_entry_and_sync_does_not_bring_it_back(client, monkeypatch, fake_docker_manager):
    token = _synced(client, monkeypatch)
    code = _manage(client, token)[K + "vscodium:latest"]
    assert client.delete(f"/api/images/{code['id']}", headers=auth_header(token)).status_code == 204
    client.put("/api/images/catalog/settings", json={"interval_hours": 24, "auto_add": "enabled"},
               headers=auth_header(token))
    client.post("/api/images/sync", headers=auth_header(token))
    assert K + "vscodium:latest" not in _manage(client, token)
    entries = {e["key"]: e for e in client.get("/api/images/catalog", headers=auth_header(token)).json()["entries"]}
    assert entries[K + "vscodium:latest"]["hidden"] is True
    assert entries[K + "vscodium:latest"]["image_id"] is None
    # Add it back from Browse catalog: unhidden and added (disabled on request).
    resp = client.post("/api/images/catalog/add", json={"keys": [K + "vscodium:latest"], "enabled": False},
                       headers=auth_header(token))
    assert resp.status_code == 200, resp.text
    added = resp.json()["added"]
    assert [a["docker_image"] for a in added] == [K + "vscodium:latest"] and added[0]["enabled"] is False
    entries = {e["key"]: e for e in client.get("/api/images/catalog", headers=auth_header(token)).json()["entries"]}
    assert entries[K + "vscodium:latest"]["hidden"] is False
    assert entries[K + "vscodium:latest"]["image_enabled"] is False


def test_catalog_add_skips(client, monkeypatch):
    token = _synced(client, monkeypatch)
    add_image(name="Handbrake", docker_image="example/hb:1")
    db = SessionLocal()
    try:
        db.scalar(select(CatalogEntry).where(CatalogEntry.key == K + "zen:latest")).status = "removed"
        db.commit()
    finally:
        db.close()
    keys = [K + "chromium:latest", K + "handbrake:latest", K + "zen:latest", "nope:1"]
    body = client.post("/api/images/catalog/add", json={"keys": keys}, headers=auth_header(token)).json()
    assert body["added"] == []
    assert {s["key"]: s["reason"] for s in body["skipped"]} == {
        K + "chromium:latest": "already added",
        K + "handbrake:latest": "an image named 'Handbrake' already exists",
        K + "zen:latest": "removed upstream",
        "nope:1": "not in the catalog",
    }


def test_catalog_listing_and_hide(client, monkeypatch):
    token = _synced(client, monkeypatch)
    body = client.get("/api/images/catalog", headers=auth_header(token)).json()
    entries = {e["key"]: e for e in body["entries"]}
    assert len(entries) == 6
    zen = entries[K + "zen:latest"]
    assert zen["image_type"] == "browser" and zen["capabilities"]["start_url"] is False
    assert zen["category"] == ["Web Browser"] and zen["featured"] is False and zen["image_id"] is None
    assert zen["is_new"] is False and zen["status"] == "available"
    assert entries[K + "chromium:latest"]["featured"] is True and entries[K + "chromium:latest"]["image_enabled"]
    assert body["sync"]["running"] is False and body["sync"]["last_result"]["ok"] is True
    resp = client.post("/api/images/catalog/hide", json={"keys": [K + "zen:latest", K + "handbrake:latest"],
                                                         "hidden": True}, headers=auth_header(token))
    assert resp.json() == {"updated": 2}
    entries = {e["key"]: e for e in client.get("/api/images/catalog", headers=auth_header(token)).json()["entries"]}
    assert entries[K + "zen:latest"]["hidden"] and entries[K + "handbrake:latest"]["hidden"]


def test_new_entries_are_flagged_and_counted(client, monkeypatch):
    token = _synced(client, monkeypatch)
    gh = _install(monkeypatch, _upstream() + [lsio("kdenlive2", category="Video")])
    gh.selkies("kdenlive2", wayland=True)
    result = client.post("/api/images/sync", headers=auth_header(token)).json()
    assert result["new_upstream"] == 1 and result["added"] == 0
    body = client.get("/api/images/catalog", headers=auth_header(token)).json()
    entries = {e["key"]: e for e in body["entries"]}
    assert entries[K + "kdenlive2:latest"]["is_new"] is True
    assert body["sync"]["new_count"] == 1
    client.post("/api/images/catalog/add", json={"keys": [K + "kdenlive2:latest"]}, headers=auth_header(token))
    assert client.get("/api/images/sync-status", headers=auth_header(token)).json()["new_count"] == 0


# ── Bulk ──────────────────────────────────────────────────────────────────────

def test_bulk_enable_disable_delete(client, monkeypatch, fake_docker_manager):
    token = _synced(client, monkeypatch)
    rows = _manage(client, token)
    ids = [rows[K + "vscodium:latest"]["id"], rows[K + "chromium:latest"]["id"]]
    body = client.post("/api/images/bulk", json={"ids": ids + [9999], "action": "disable"},
                       headers=auth_header(token)).json()
    assert body["done"] == ids and body["failed"] == [{"id": 9999, "detail": "Image not found"}]
    assert not any(_row(i).enabled for i in ids)
    body = client.post("/api/images/bulk", json={"ids": ids, "action": "enable"}, headers=auth_header(token)).json()
    assert body["done"] == ids and all(_row(i).enabled for i in ids)
    fake_docker_manager.remove_image.side_effect = lambda ref: "in_use" if "chromium" in ref else "removed"
    body = client.post("/api/images/bulk", json={"ids": ids, "action": "delete", "remove_image": True},
                       headers=auth_header(token)).json()
    assert body["done"] == [ids[0]]
    assert body["failed"][0]["id"] == ids[1] and "in use" in body["failed"][0]["detail"]
    assert _row(ids[0]) is None and _row(ids[1]) is not None
    entries = {e["key"]: e for e in client.get("/api/images/catalog", headers=auth_header(token)).json()["entries"]}
    assert entries[K + "vscodium:latest"]["hidden"] is True
    assert entries[K + "chromium:latest"]["hidden"] is False


# ── Sync endpoint, status, settings ───────────────────────────────────────────

def test_sync_result_shape_and_409_while_running(client, monkeypatch):
    token = _synced(client, monkeypatch)
    result = client.post("/api/images/sync", headers=auth_header(token)).json()
    for key in ("ok", "error", "added", "updated", "conflicts", "new_upstream", "removed_upstream", "deprecated",
                "probe_failed", "warnings", "total_entries", "duration_ms"):
        assert key in result, key
    assert catalog_sync._lock.acquire(blocking=False)
    try:
        assert client.post("/api/images/sync", headers=auth_header(token)).status_code == 409
        assert client.get("/api/images/sync-status", headers=auth_header(token)).json()["running"] is True
    finally:
        catalog_sync._lock.release()


def test_sync_failure_is_reported_not_raised(client, monkeypatch):
    token, _ = setup_admin(client)
    # The autouse fixture's fetcher fails like an unreachable API.
    resp = client.post("/api/images/sync", headers=auth_header(token))
    assert resp.status_code == 200
    assert resp.json()["ok"] is False and "disabled in tests" in resp.json()["error"]
    status = client.get("/api/images/sync-status", headers=auth_header(token)).json()
    assert status["last_result"]["ok"] is False and status["last_finished_at"]


def test_catalog_settings(client):
    token, _ = setup_admin(client)
    status = client.get("/api/images/sync-status", headers=auth_header(token)).json()
    assert status["interval_hours"] == 24 and status["auto_add"] == "off" and status["next_run_at"]
    resp = client.put("/api/images/catalog/settings", json={"interval_hours": 0, "auto_add": "disabled"},
                      headers=auth_header(token))
    assert resp.status_code == 200
    assert resp.json()["interval_hours"] == 0 and resp.json()["auto_add"] == "disabled"
    assert resp.json()["next_run_at"] is None
    for bad in ({"interval_hours": 169, "auto_add": "off"}, {"interval_hours": 1, "auto_add": "always"}):
        assert client.put("/api/images/catalog/settings", json=bad, headers=auth_header(token)).status_code == 422


# ── Update checks ─────────────────────────────────────────────────────────────

def test_check_update_writes_the_cache_and_updates_lists_it(client, fake_docker_manager, monkeypatch):
    token, _ = setup_admin(client)
    img = add_image(name="Desk", docker_image="example/desk:latest")
    fake_docker_manager.image_info.return_value = {"size": 1, "updated_at": None,
                                                   "repo_digests": ["example/desk@sha256:old"]}
    monkeypatch.setattr("server.registry.remote_digest", lambda ref: "sha256:new")
    assert client.post(f"/api/images/{img}/check-update", headers=auth_header(token)).json()["up_to_date"] is False
    updates = client.get("/api/images/updates?zone_id=0", headers=auth_header(token)).json()
    assert updates[str(img)]["up_to_date"] is False and updates[str(img)]["remote_digest"] == "sha256:new"
    assert updates[str(img)]["checked_at"]
    assert client.get("/api/images/updates?zone_id=3", headers=auth_header(token)).json() == {}
    fake_docker_manager.image_info.return_value = None
    client.post(f"/api/images/{img}/check-update", headers=auth_header(token))
    assert client.get("/api/images/updates", headers=auth_header(token)).json() == {}


def test_check_updates_and_update_outdated_run_in_background(client, fake_docker_manager, monkeypatch):
    token, _ = setup_admin(client)
    a = add_image(name="A", docker_image="example/a:1")
    b = add_image(name="B", docker_image="example/b:1")
    digests = {"example/a:1": ["example/a@sha256:old"], "example/b:1": ["example/b@sha256:cur"]}
    fake_docker_manager.image_info.side_effect = lambda ref: {"size": 1, "updated_at": None,
                                                             "repo_digests": digests[ref]}
    fake_docker_manager.is_pulling.return_value = False
    monkeypatch.setattr("server.registry.remote_digest", lambda ref: "sha256:new" if "a:" in ref else "sha256:cur")
    resp = client.post("/api/images/check-updates?zone_id=0", headers=auth_header(token))
    assert resp.json() == {"queued": 2}
    updates = client.get("/api/images/updates", headers=auth_header(token)).json()
    assert updates[str(a)]["up_to_date"] is False and updates[str(b)]["up_to_date"] is True

    def pulled(ref):
        digests[ref] = ["example/a@sha256:new"]
        return True

    fake_docker_manager.pull_image_blocking.side_effect = pulled
    resp = client.post("/api/images/update-outdated?zone_id=0", headers=auth_header(token))
    assert resp.json() == {"queued": 1}
    fake_docker_manager.pull_image_blocking.assert_called_once_with("example/a:1")
    assert client.get("/api/images/updates", headers=auth_header(token)).json()[str(a)]["up_to_date"] is True


def test_deleting_an_image_drops_its_update_state(client, fake_docker_manager):
    token, _ = setup_admin(client)
    img = add_image(name="A", docker_image="example/a:1")
    db = SessionLocal()
    try:
        db.add(ImageUpdateState(image_id=img, zone_id=0, up_to_date=False, checked_at=catalog_sync._now()))
        db.commit()
    finally:
        db.close()
    assert client.delete(f"/api/images/{img}", headers=auth_header(token)).status_code == 204
    db = SessionLocal()
    try:
        assert db.scalars(select(ImageUpdateState)).all() == []
    finally:
        db.close()


def test_imageout_carries_category_and_capabilities(client, monkeypatch):
    token = _synced(client, monkeypatch)
    listed = {i["docker_image"]: i for i in client.get("/api/images", headers=auth_header(token)).json()}
    chrome = listed[K + "chromium:latest"]
    assert chrome["category"] == "Web Browser"
    assert chrome["capabilities"]["start_url"] is True and chrome["browser"]["kiosk"] is True
    assert json.loads(_row(chrome["id"]).overrides or "[]") == []
