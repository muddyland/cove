"""On-screen thin client controls: someone signed in ON a kiosk can restart its
browser from the stream page, and an admin there can also update or reboot it.
Only the kiosk itself (binding cookie + a session minted on that device) gets
them."""

from fastapi.testclient import TestClient

from server import thin_clients as tc
from server.db import SessionLocal
from server.models import AuditLog, ThinClient, ThinClientCommand
from server.tests.helpers import auth_header, create_user_via_admin, login, setup_admin
from server.tests.test_thin_clients import _bind, _checkin, _enroll

ADMIN_PW = "admin-password-1"


def _setup(client, name="Workbench"):
    admin, _ = setup_admin(client, password=ADMIN_PW)
    create_user_via_admin(client, admin, "alice")
    dev, dtoken = _enroll(client, admin, name)
    return admin, dev, dtoken


def _kiosk(client, dtoken, username="alice", password="password123"):
    kiosk = TestClient(client.app)
    _bind(kiosk, dtoken)
    r = login(kiosk, username, password)
    assert r.status_code == 200, r.text
    return kiosk, r.json()["access_token"]


def _cmds(dev_id):
    with SessionLocal() as db:
        return [(c.kind, tc.command_args(c), c.created_by)
                for c in db.query(ThinClientCommand).filter_by(client_id=dev_id).order_by(ThinClientCommand.id)]


def test_a_user_can_restart_the_browser_of_the_screen_they_are_on(client):
    admin, dev, dtoken = _setup(client)
    kiosk, tok = _kiosk(client, dtoken)
    _checkin(client, dtoken)

    st = kiosk.get("/api/thin-client/self/status", headers=auth_header(tok)).json()
    assert st["name"] == "Workbench" and st["online"] is True and st["admin"] is False
    # No system details for a regular user.
    assert st["upgradable"] is None and st["reboot_required"] is None and st["os"] is None

    r = kiosk.post("/api/thin-client/self/commands", json={"kind": "restart_browser"}, headers=auth_header(tok))
    assert r.status_code == 201, r.text
    assert _cmds(dev["id"]) == [("restart_browser", {"reason": "on_screen"}, "alice")]
    # The device gets it on its next check-in, as from Admin → Thin clients.
    out = _checkin(client, dtoken).json()
    assert [(c["kind"], c["args"]) for c in out["commands"]] == [("restart_browser", {"reason": "on_screen"})]
    with SessionLocal() as db:
        row = db.query(AuditLog).filter(AuditLog.action == "thin_client.on_screen_command").one()
        assert row.detail == "Workbench: restart_browser"


def test_a_second_restart_returns_the_pending_one(client):
    admin, dev, dtoken = _setup(client)
    kiosk, tok = _kiosk(client, dtoken)
    first = kiosk.post("/api/thin-client/self/commands", json={"kind": "restart_browser"}, headers=auth_header(tok))
    again = kiosk.post("/api/thin-client/self/commands", json={"kind": "restart_browser"}, headers=auth_header(tok))
    assert again.json()["id"] == first.json()["id"]
    assert len(_cmds(dev["id"])) == 1
    st = kiosk.get("/api/thin-client/self/status", headers=auth_header(tok)).json()
    assert st["restart_pending"] is True


def test_a_regular_user_cannot_update_or_reboot(client):
    admin, dev, dtoken = _setup(client)
    kiosk, tok = _kiosk(client, dtoken)
    for kind in ("apt_upgrade", "reboot"):
        r = kiosk.post("/api/thin-client/self/commands", json={"kind": kind}, headers=auth_header(tok))
        assert r.status_code == 403, kind
    # Not even the result of one an admin started.
    with SessionLocal() as db:
        cmd = tc.queue_command(db, db.get(ThinClient, dev["id"]), "apt_upgrade", by="admin")
        cmd_id = cmd.id
    assert kiosk.get(f"/api/thin-client/self/commands/{cmd_id}", headers=auth_header(tok)).status_code == 403
    assert [k for k, _, by in _cmds(dev["id"]) if by == "alice"] == []


def test_only_on_screen_commands_are_accepted(client):
    admin, dev, dtoken = _setup(client)
    kiosk, tok = _kiosk(client, dtoken, "admin", ADMIN_PW)
    for kind in ("poweroff", "screenshot", "logs", "set_volume"):
        r = kiosk.post("/api/thin-client/self/commands", json={"kind": kind}, headers=auth_header(tok))
        assert r.status_code == 422, kind
    assert _cmds(dev["id"]) == []


def test_an_admin_on_the_screen_can_update_and_reboot(client):
    admin, dev, dtoken = _setup(client)
    kiosk, tok = _kiosk(client, dtoken, "admin", ADMIN_PW)
    _checkin(client, dtoken, state={"agent_version": "t", "os": "Debian GNU/Linux 13", "upgradable": 4,
                                    "reboot_required": True})
    st = kiosk.get("/api/thin-client/self/status", headers=auth_header(tok)).json()
    assert st["admin"] is True and st["upgradable"] == 4 and st["reboot_required"] is True
    assert st["os"] == "Debian GNU/Linux 13" and st["updating"] is False

    up = kiosk.post("/api/thin-client/self/commands", json={"kind": "apt_upgrade"}, headers=auth_header(tok))
    assert up.status_code == 201
    assert kiosk.get("/api/thin-client/self/status", headers=auth_header(tok)).json()["updating"] is True
    # Rebooting halfway through an upgrade could leave dpkg broken.
    r = kiosk.post("/api/thin-client/self/commands", json={"kind": "reboot"}, headers=auth_header(tok))
    assert r.status_code == 409

    # The device runs it and reports back; the screen can follow it.
    cmd_id = up.json()["id"]
    _checkin(client, dtoken)
    client.post(f"/api/thin-client/commands/{cmd_id}/result", json={"ok": True, "output": "3 upgraded"},
                headers={"Authorization": f"Bearer {dtoken}"})
    res = kiosk.get(f"/api/thin-client/self/commands/{cmd_id}", headers=auth_header(tok)).json()
    assert res["status"] == "done" and res["result"] == "3 upgraded"

    r = kiosk.post("/api/thin-client/self/commands", json={"kind": "reboot"}, headers=auth_header(tok))
    assert r.status_code == 201
    assert [k for k, _, _ in _cmds(dev["id"])] == ["apt_upgrade", "reboot"]


def test_other_browsers_get_no_on_screen_controls(client):
    admin, dev, dtoken = _setup(client)
    # A normal browser, admin or not.
    plain = TestClient(client.app)
    a_tok = login(plain, "admin", ADMIN_PW).json()["access_token"]
    for path in ("/api/thin-client/self/status",):
        assert plain.get(path, headers=auth_header(a_tok)).status_code == 403
    r = plain.post("/api/thin-client/self/commands", json={"kind": "reboot"}, headers=auth_header(a_tok))
    assert r.status_code == 403
    # A kiosk browser nobody signed in on.
    idle = TestClient(client.app)
    _bind(idle, dtoken)
    assert idle.post("/api/thin-client/self/commands", json={"kind": "restart_browser"}).status_code == 401
    # A session from elsewhere replayed in a kiosk browser: the binding cookie
    # names the device, the token doesn't.
    assert idle.post("/api/thin-client/self/commands", json={"kind": "reboot"},
                     headers=auth_header(a_tok)).status_code == 403
    assert _cmds(dev["id"]) == []


def test_a_session_from_another_kiosk_is_refused(client):
    admin, dev, dtoken = _setup(client)
    dev2, dtoken2 = _enroll(client, admin, "Rack")
    kiosk1, tok1 = _kiosk(client, dtoken)
    kiosk2 = TestClient(client.app)
    _bind(kiosk2, dtoken2)
    r = kiosk2.post("/api/thin-client/self/commands", json={"kind": "restart_browser"}, headers=auth_header(tok1))
    assert r.status_code == 403
    assert _cmds(dev["id"]) == [] and _cmds(dev2["id"]) == []
