"""Launch and edit options follow the image's capabilities (server.capabilities).

The type defaults reproduce the rules Cove used before capabilities existed, so
an image with no explicit values behaves exactly as before; an explicit value
(detected by the catalog sync, or set by an admin) switches an option off (or
on) for every gate: the create/clone/edit API, the launch and the Apps dialog.
"""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from server import capabilities
from server.catalog import browser_features
from server.db import SessionLocal
from server.docker_manager import DockerManager, _build_browser_cli, _pixelflux_wayland_env
from server.models import Workspace, WorkspaceImage
from server.tests.helpers import add_image, setup_admin


def _img(image_type="desktop", url_env=None, caps=None):
    return SimpleNamespace(image_type=image_type, url_env=url_env, capabilities=json.dumps(caps) if caps else None)


def _set(model, row_id, **fields):
    db = SessionLocal()
    try:
        row = db.get(model, row_id)
        for k, v in fields.items():
            setattr(row, k, v)
        db.commit()
    finally:
        db.close()


def _row(ws_id):
    db = SessionLocal()
    try:
        return db.get(Workspace, ws_id)
    finally:
        db.close()


def _set_caps(image_id, **caps):
    _set(WorkspaceImage, image_id, capabilities=capabilities.dump(caps))


# ── capabilities.effective / base ──────────────────────────────────────────

def _old_rules(image_type, url_env):
    """The gates as they were written before capabilities (routers/workspaces.py,
    docker_manager, the SPA's LaunchWizard/AccessFields/AppsFields)."""
    url_capable = bool(url_env) or image_type == "link"
    feats = browser_features(url_env)
    return {
        "start_url": url_capable,
        "kiosk": feats["kiosk"],
        "fullscreen": feats["fullscreen"],
        "dark": feats["dark"],
        "wayland": True,  # AccessFields: every type
        "launchers": image_type == "desktop",
        "packages": image_type in ("desktop", "app"),
        "permissions": image_type not in ("browser", "link"),
        "docker": image_type in ("desktop", "app"),
        "gpu": True,  # AccessFields: every type (when the zone has a GPU)
        "browser_lock": image_type in ("browser", "link"),
        "shared_profile": True,  # AccessFields: every type
    }


@pytest.mark.parametrize(
    "image_type,url_env",
    [
        ("desktop", None),
        ("app", None),
        ("browser", "CHROME_CLI"),
        ("browser", "BRAVE_CLI"),
        ("browser", "FIREFOX_CLI"),
        ("browser", "VIVALDI_CLI"),
        ("browser", "SOMETHING_CLI"),
        ("link", None),
        # An admin's own odd entries: the API took a URL whenever there was a url_env.
        ("desktop", "CHROME_CLI"),
        ("app", "FIREFOX_CLI"),
    ],
)
def test_type_defaults_reproduce_the_old_rules(image_type, url_env):
    image = _img(image_type, url_env)
    assert capabilities.effective(image) == _old_rules(image_type, url_env)
    assert capabilities.base(image) == capabilities.effective(image)


def test_every_type_lists_every_capability():
    for caps in capabilities.TYPE_DEFAULTS.values():
        assert set(caps) == set(capabilities.CAPABILITIES)


def test_browser_without_start_url_hook():
    """Zen / Mullvad Browser: a browser with no *_CLI variable."""
    zen = capabilities.effective(_img("browser", None))
    assert zen["start_url"] is False
    assert (zen["kiosk"], zen["fullscreen"], zen["dark"]) == (False, False, False)
    # Still a browser in every other way.
    assert zen["browser_lock"] and zen["shared_profile"] and not zen["permissions"]


def test_start_url_cannot_be_forced_on_without_url_env():
    caps = capabilities.effective(_img("browser", None, {"start_url": True, "kiosk": True, "dark": True}))
    assert caps["start_url"] is False
    assert caps["kiosk"] is caps["dark"] is False


def test_start_url_off_takes_the_window_flags_with_it():
    image = _img("browser", "CHROME_CLI", {"start_url": False})
    caps = capabilities.effective(image)
    assert caps["start_url"] is False
    assert (caps["kiosk"], caps["fullscreen"], caps["dark"]) == (False, False, False)
    # The base (what Admin → Images shows as the default) still has them.
    base = capabilities.base(image)
    assert base["start_url"] and base["kiosk"] and base["fullscreen"] and base["dark"]


def test_link_always_opens_its_url():
    caps = capabilities.effective(_img("link", None, {"start_url": False}))
    assert caps["start_url"] is True


def test_gpu_needs_wayland():
    caps = capabilities.effective(_img("desktop", None, {"wayland": False, "gpu": True}))
    assert caps["wayland"] is False
    assert caps["gpu"] is False


def test_explicit_values_switch_options_both_ways():
    caps = capabilities.effective(_img("desktop", None, {"launchers": False, "docker": False}))
    assert caps["launchers"] is False and caps["docker"] is False
    assert caps["packages"] is True  # untouched names keep the type default
    caps = capabilities.effective(_img("app", None, {"launchers": True}))
    assert caps["launchers"] is True
    # Firefox has no dark switch, but an admin can vouch for one.
    assert capabilities.effective(_img("browser", "FIREFOX_CLI", {"dark": True}))["dark"] is True


def test_bad_explicit_values_are_ignored():
    assert capabilities.explicit(_img(caps=None)) == {}
    junk = SimpleNamespace(image_type="desktop", url_env=None, capabilities="{not json")
    assert capabilities.effective(junk) == capabilities.base(junk)
    odd = SimpleNamespace(
        image_type="desktop", url_env=None, capabilities=json.dumps({"launchers": "no", "warp": False}),
    )
    assert capabilities.explicit(odd) == {}


def test_unknown_type_falls_back_to_desktop():
    assert capabilities.effective(_img("mystery")) == capabilities.effective(_img("desktop"))


def test_no_image_means_nothing():
    assert not any(capabilities.effective(None).values())


def test_workspace_without_its_image_uses_its_own_type():
    """An image row deleted under a workspace: fall back to the type the
    workspace was created as, as Workspace.kind does."""
    ws = Workspace(workspace_type="browser")
    assert ws.capabilities == capabilities.effective(_img("browser", None))
    assert ws.takes_permissions is False
    ws.image = WorkspaceImage(
        image_type="desktop", url_env=None, capabilities=capabilities.dump({"permissions": False}),
    )
    assert ws.takes_permissions is False
    assert ws.capabilities["launchers"] is True


def test_dump_round_trips():
    raw = capabilities.dump({"wayland": False, "start_url": True, "bogus": True})
    assert json.loads(raw) == {"start_url": True, "wayland": False}
    assert capabilities.dump({}) is None
    assert capabilities.has(_img("desktop", None, {"wayland": False}), "wayland") is False
    with pytest.raises(KeyError):
        capabilities.has(_img(), "warp")


# ── the API follows explicit capabilities ──────────────────────────────────

def test_image_and_workspace_expose_effective_capabilities(client, fake_docker_manager):
    setup_admin(client)
    image_id = add_image(name="Zen", image_type="browser", url_env=None)
    img = next(i for i in client.get("/api/images").json() if i["id"] == image_id)
    assert img["capabilities"]["start_url"] is False
    assert img["browser"] == {"kiosk": False, "fullscreen": False, "dark": False}
    ws = client.post("/api/workspaces", json={"name": "zen", "image_id": image_id}).json()
    assert ws["capabilities"] == img["capabilities"]


def test_create_refuses_launchers_when_the_image_lacks_them(client, fake_docker_manager):
    setup_admin(client)
    image_id = add_image(name="Locked desktop", image_type="desktop")
    _set_caps(image_id, launchers=False)
    for field, value in (("proot_apps", "firefox"), ("appimages", "https://x.io/A.AppImage")):
        r = client.post("/api/workspaces", json={"name": f"w-{field}", "image_id": image_id, field: value})
        assert r.status_code == 400, r.text
        assert "only available on desktop" in r.text
    # An app image given launchers gets them.
    app_id = add_image(name="Menu app", image_type="app")
    _set_caps(app_id, launchers=True)
    r = client.post("/api/workspaces", json={"name": "menu", "image_id": app_id, "proot_apps": "firefox"})
    assert r.status_code == 201, r.text
    assert r.json()["proot_apps"] == "firefox"


def test_apps_dialog_refused_without_launchers(client, fake_docker_manager):
    setup_admin(client)
    image_id = add_image(name="Desktop", image_type="desktop")
    ws = client.post("/api/workspaces", json={"name": "d", "image_id": image_id}).json()
    _set(Workspace, ws["id"], status="running", container_id="c1")
    _set_caps(image_id, launchers=False)
    assert client.get(f"/api/workspaces/{ws['id']}/proot-apps").status_code == 400
    fake_docker_manager.proot_command.assert_not_called()


def test_desktop_without_wayland_never_streams_wayland(client, fake_docker_manager):
    setup_admin(client)
    image_id = add_image(name="X11 only", image_type="desktop")
    _set_caps(image_id, wayland=False)
    ws = client.post("/api/workspaces", json={"name": "x11", "image_id": image_id, "pixelflux_wayland": True}).json()
    assert ws["pixelflux_wayland"] is False
    assert ws["capabilities"]["wayland"] is False and ws["capabilities"]["gpu"] is False
    # GPU asked for too: dropped with it (no Wayland stream to encode), not refused.
    r = client.post(
        "/api/workspaces", json={"name": "x11gpu", "image_id": image_id, "gpu_accel": True},
    )
    assert r.status_code == 201, r.text
    assert r.json()["gpu_accel"] is False


def test_launch_env_ignores_wayland_the_image_lacks():
    ws = Workspace(workspace_type="desktop", pixelflux_wayland=True)
    ws.image = WorkspaceImage(image_type="desktop")
    assert _pixelflux_wayland_env(ws) == "true"
    ws.image = WorkspaceImage(image_type="desktop", capabilities=capabilities.dump({"wayland": False}))
    assert _pixelflux_wayland_env(ws) == "false"


def test_browser_without_url_env_drops_the_url(client, fake_docker_manager):
    setup_admin(client)
    image_id = add_image(name="Zen", image_type="browser", url_env=None)
    ws = client.post(
        "/api/workspaces",
        json={"name": "zen", "image_id": image_id, "target_url": "https://x.io", "kiosk": True, "kiosk_dark": True},
    ).json()
    assert ws["target_url"] is None
    assert ws["kiosk"] is False and ws["kiosk_dark"] is False
    # Still a browser: its browser-only option is kept, permissions aren't.
    ws2 = client.post(
        "/api/workspaces",
        json={"name": "zen2", "image_id": image_id, "clear_browser_lock": True, "allow_sudo": True},
    ).json()
    assert ws2["clear_browser_lock"] is True
    assert ws2["allow_sudo"] is False


def test_start_url_switched_off_drops_the_url_on_create_and_edit(client, fake_docker_manager):
    setup_admin(client)
    image_id = add_image(name="Chromium", image_type="browser", url_env="CHROME_CLI")
    ws = client.post("/api/workspaces", json={"name": "c", "image_id": image_id, "target_url": "https://a.io"}).json()
    assert ws["target_url"] == "https://a.io"
    _set_caps(image_id, start_url=False)
    _set(Workspace, ws["id"], status="stopped")
    r = client.patch(f"/api/workspaces/{ws['id']}", json={"target_url": "https://b.io", "kiosk": True})
    assert r.status_code == 200, r.text
    # Left as it was (the launch won't use it), like sudo on a browser.
    assert r.json()["target_url"] == "https://a.io"
    assert r.json()["kiosk"] is False
    r = client.post("/api/workspaces", json={"name": "c2", "image_id": image_id, "target_url": "https://a.io"})
    assert r.json()["target_url"] is None


def test_window_flags_follow_the_engine_capabilities(client, fake_docker_manager):
    setup_admin(client)
    image_id = add_image(name="Chromium", image_type="browser", url_env="CHROME_CLI")
    _set_caps(image_id, dark=False, fullscreen=False)
    ws = client.post(
        "/api/workspaces",
        json={
            "name": "k", "image_id": image_id, "target_url": "https://x.io",
            "kiosk": True, "kiosk_dark": True, "kiosk_menu": True,
        },
    ).json()
    assert ws["kiosk"] is True
    assert ws["kiosk_dark"] is False
    assert ws["kiosk_menu"] is False


def test_packages_and_docker_follow_capabilities(client, fake_docker_manager):
    setup_admin(client)
    image_id = add_image(name="Lean app", image_type="app")
    _set_caps(image_id, packages=False, docker=False, permissions=False)
    ws = client.post(
        "/api/workspaces",
        json={
            "name": "lean", "image_id": image_id, "install_packages": "git",
            "use_docker": True, "allow_sudo": True, "inject_ssh_key": True,
        },
    ).json()
    assert ws["install_packages"] is None
    assert ws["use_docker"] is False
    assert ws["allow_sudo"] is False and ws["inject_ssh_key"] is False
    # An edit leaves an unsupported option alone instead of refusing the save.
    _set(Workspace, ws["id"], status="stopped")
    r = client.patch(
        f"/api/workspaces/{ws['id']}", json={"install_packages": "vim", "use_docker": True, "name": "lean2"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["install_packages"] is None and r.json()["use_docker"] is False
    assert r.json()["name"] == "lean2"


def test_browser_defaults_keep_old_behaviour(client, fake_docker_manager):
    """No explicit values: a browser still gets its URL and flags, a desktop
    still keeps packages, sudo and Docker as before."""
    setup_admin(client)
    browser = add_image(name="Brave", image_type="browser", url_env="BRAVE_CLI")
    ws = client.post(
        "/api/workspaces",
        json={"name": "b", "image_id": browser, "target_url": "https://x.io", "kiosk": True, "kiosk_dark": True},
    ).json()
    assert ws["target_url"] == "https://x.io" and ws["kiosk"] and ws["kiosk_dark"]
    desktop = add_image(name="Desktop", image_type="desktop")
    ws = client.post(
        "/api/workspaces",
        json={"name": "d", "image_id": desktop, "install_packages": "git", "allow_sudo": True, "shared_profile": True},
    ).json()
    assert ws["install_packages"] == "git" and ws["allow_sudo"] and ws["shared_profile"]


def test_clone_keeps_only_what_the_target_supports(client, fake_docker_manager):
    setup_admin(client)
    src_img = add_image(name="Desktop", image_type="desktop")
    dst_img = add_image(name="Plain desktop", image_type="desktop")
    _set_caps(dst_img, launchers=False, packages=False, wayland=False)
    src = client.post(
        "/api/workspaces",
        json={"name": "src", "image_id": src_img, "proot_apps": "firefox", "install_packages": "git"},
    ).json()
    _set(Workspace, src["id"], status="stopped")
    r = client.post(f"/api/workspaces/{src['id']}/clone", json={"name": "dst", "image_id": dst_img})
    assert r.status_code == 201, r.text
    dst = r.json()
    assert dst["proot_apps"] is None
    assert dst["install_packages"] is None
    assert dst["pixelflux_wayland"] is False


# ── the launch applies only what the image supports ────────────────────────

def test_browser_cli_uses_the_effective_capabilities():
    ws = SimpleNamespace(target_url="https://x.io", kiosk=True, kiosk_menu=False, kiosk_dark=True)
    chrome = capabilities.effective(_img("browser", "CHROME_CLI"))
    assert _build_browser_cli(ws, "CHROME_CLI", features=chrome) == (
        "--kiosk --force-dark-mode --enable-features=WebContentsForceDark https://x.io"
    )
    no_kiosk = capabilities.effective(_img("browser", "CHROME_CLI", {"kiosk": False, "dark": False}))
    assert _build_browser_cli(ws, "CHROME_CLI", features=no_kiosk) == "--start-fullscreen https://x.io"


@pytest.fixture
def ready_fake(monkeypatch):
    import server.docker_manager as dm

    monkeypatch.setattr("docker.from_env", lambda *a, **k: MagicMock())
    monkeypatch.setattr("time.sleep", lambda *a, **k: None)
    monkeypatch.setattr(dm, "capture_preview_frame", lambda *a, **k: b"\xff\xd8frame")
    fake = MagicMock()
    fake.containers.run.return_value.id = "deadbeefcafe"
    fake.containers.run.return_value.attrs = {"State": {"Status": "running"}}
    fake.containers.get.return_value.exec_run.return_value = (0, b"")
    return fake


def _launch(ready_fake, ws_id):
    dm = DockerManager.__new__(DockerManager)
    dm.zone_id = 0
    dm._client = ready_fake
    dm._render_gid_cache = {}
    dm._pull_image = lambda *a, **k: None
    dm.queue_boot_apps = MagicMock()
    dm.launch_workspace(ws_id)
    for call in ready_fake.containers.run.call_args_list:
        if call.kwargs.get("name") == f"cove-ws-{ws_id}":
            return call
    raise AssertionError(_row(ws_id).error_message)


def test_launch_skips_options_the_image_lacks(client, ready_fake):
    """A row may carry options from before the image lost them (or from a
    hidden-but-set form field): the launch applies none of them."""
    setup_admin(client)
    image_id = add_image(name="Chromium", image_type="browser", url_env="CHROME_CLI")
    ws = client.post(
        "/api/workspaces",
        json={"name": "c", "image_id": image_id, "target_url": "https://x.io", "kiosk": True, "ephemeral": True},
    ).json()
    _set(
        Workspace, ws["id"], status="creating", install_packages="git",
        clear_browser_lock=True, pixelflux_wayland=True,
    )
    _set_caps(image_id, kiosk=False, fullscreen=False, packages=False, browser_lock=False, wayland=False)

    call = _launch(ready_fake, ws["id"])
    env = call.kwargs["environment"]
    # kiosk=True on the row, but neither the kiosk lock nor full-screen is supported.
    assert env["CHROME_CLI"] == "https://x.io"
    assert env["PIXELFLUX_WAYLAND"] == "false"
    assert "INSTALL_PACKAGES" not in env
    binds = [v["bind"] for v in (call.kwargs.get("volumes") or {}).values()]
    assert not any("clear-browser-lock" in b for b in binds)


def test_launch_without_start_url_sets_no_url(client, ready_fake):
    setup_admin(client)
    image_id = add_image(name="Chromium", image_type="browser", url_env="CHROME_CLI")
    ws = client.post(
        "/api/workspaces",
        json={"name": "c", "image_id": image_id, "target_url": "https://x.io", "ephemeral": True},
    ).json()
    _set(Workspace, ws["id"], status="creating")
    _set_caps(image_id, start_url=False)
    env = _launch(ready_fake, ws["id"]).kwargs["environment"]
    assert "CHROME_CLI" not in env


def test_launch_keeps_defaults(client, ready_fake):
    setup_admin(client)
    image_id = add_image(name="Chromium", image_type="browser", url_env="CHROME_CLI")
    ws = client.post(
        "/api/workspaces",
        json={
            "name": "c", "image_id": image_id, "target_url": "https://x.io", "kiosk": True,
            "ephemeral": True, "clear_browser_lock": True,
        },
    ).json()
    _set(Workspace, ws["id"], status="creating")
    call = _launch(ready_fake, ws["id"])
    env = call.kwargs["environment"]
    assert env["CHROME_CLI"].startswith("--kiosk")
    assert env["PIXELFLUX_WAYLAND"] == "true"
    binds = [v["bind"] for v in (call.kwargs.get("volumes") or {}).values()]
    assert any("clear-browser-lock" in b for b in binds)


def test_boot_apps_follow_launchers():
    mgr = DockerManager.__new__(DockerManager)
    mgr.zone_id = 0
    mgr.apps_command = MagicMock(return_value=(0, b""))
    ws = Workspace(workspace_type="desktop", container_id="c1", proot_apps="firefox")
    ws.image = WorkspaceImage(image_type="desktop", capabilities=capabilities.dump({"launchers": False}))
    mgr.queue_boot_apps(ws)
    mgr.apps_command.assert_not_called()
    ws.image = WorkspaceImage(image_type="desktop")
    mgr.queue_boot_apps(ws)
    assert mgr.apps_command.called
