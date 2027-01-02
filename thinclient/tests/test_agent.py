"""Unit tests for the on-device agent's pure logic (no root, no devices)."""

import importlib.util
import json
import os
import re
import socket
import struct
import types

import pytest

_PATH = os.path.join(os.path.dirname(__file__), "..", "agent", "cove_thin_client.py")
_spec = importlib.util.spec_from_file_location("cove_thin_client", _PATH)
agent = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(agent)


def _redirect_open(monkeypatch, path, replacement):
    real_open = open
    monkeypatch.setattr("builtins.open", lambda p, *a, **k: real_open(replacement if p == path else p, *a, **k))


def test_chromium_policy_blocks_everything_but_cove():
    p = agent.chromium_policy([".cove.example.com", "ws.example.com", ".auth.example.com"], "https://cove.example.com")
    assert p["URLBlocklist"][0] == "*"
    assert "chrome://*" in p["URLBlocklist"] and "file://*" in p["URLBlocklist"]
    assert p["URLAllowlist"][:3] == [".cove.example.com", "ws.example.com", ".auth.example.com"]
    # Only the agent's own offline page is reachable on disk.
    assert p["URLAllowlist"][-1] == f"file://{agent.SHARE}/"
    assert not any(h.endswith("*") for h in p["URLAllowlist"])
    assert p["ClipboardAllowedForUrls"] == [
        "https://cove.example.com", "https://[*.]ws.example.com", "https://auth.example.com",
    ]
    for key, value in {"DeveloperToolsAvailability": 2, "PasswordManagerEnabled": False,
                       "DownloadRestrictions": 3, "IncognitoModeAvailability": 1}.items():
        assert p[key] == value
    json.dumps(p)


def test_sway_config_binds_only_media_keys_and_no_vt_switching(monkeypatch):
    monkeypatch.setattr(agent, "keyboard_layout", lambda: ("de", "nodeadkeys"))
    conf = agent.sway_config()
    assert "bindcode" not in conf and "bindswitch" not in conf
    bindings = [line for line in conf.splitlines() if line.startswith("bindsym")]
    assert {b.split()[2] for b in bindings} == {"XF86AudioRaiseVolume", "XF86AudioLowerVolume", "XF86AudioMute"}
    for b in bindings:
        # Nothing but wpctl: no way to start anything else from the keyboard.
        command = b.split(" exec ", 1)[1]
        assert command.startswith(("wpctl ", "sh -c 'wpctl ")), b
        assert command.replace("sh -c '", "").count("wpctl") == command.count("wpctl")
    assert "xkb_options srvrkeys:none" in conf
    assert "xkb_layout de" in conf and "xkb_variant nodeadkeys" in conf
    assert f"include {agent.SWAY_OUTPUTS}" in conf
    assert "xwayland disable" in conf


def test_keyboard_layout_parsing(tmp_path, monkeypatch):
    f = tmp_path / "keyboard"
    f.write_text('XKBMODEL="pc105"\nXKBLAYOUT="gb"\nXKBVARIANT=""\nXKBOPTIONS=""\n')
    _redirect_open(monkeypatch, "/etc/default/keyboard", f)
    assert agent.keyboard_layout() == ("gb", "")


def test_input_devices_only_keyboards_and_pointers(monkeypatch, tmp_path):
    text = (
        "I: Bus=0019\nN: Name=\"Power Button\"\nH: Handlers=kbd event0\n\n"
        "I: Bus=0003\nN: Name=\"Logitech Mouse\"\nH: Handlers=mouse0 event3\n\n"
        "I: Bus=0000\nN: Name=\"HDA Intel HDMI\"\nH: Handlers=event7\n\n"
        "I: Bus=0003\nN: Name=\"Keyboard\"\nH: Handlers=sysrq kbd leds event4\n"
    )
    f = tmp_path / "devices"
    f.write_text(text)
    _redirect_open(monkeypatch, "/proc/bus/input/devices", f)
    assert agent.Activity.input_devices() == ["/dev/input/event0", "/dev/input/event3", "/dev/input/event4"]


@pytest.mark.parametrize("start,end,now,expected", [
    ("07:00", "23:00", "12:00", True),
    ("07:00", "23:00", "23:30", False),
    ("22:00", "06:00", "23:30", True),   # wraps midnight
    ("22:00", "06:00", "05:59", True),
    ("22:00", "06:00", "12:00", False),
    (None, None, "03:00", True),
])
def test_on_hours(monkeypatch, start, end, now, expected):
    fake = types.SimpleNamespace(policy={"on_hours_start": start, "on_hours_end": end})
    h, m = map(int, now.split(":"))

    class FakeDT(agent.dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return agent.dt.datetime(2026, 1, 1, h, m)

    monkeypatch.setattr(agent.dt, "datetime", FakeDT)
    assert agent.Agent.in_on_hours(fake) is expected


def test_identify_text_cannot_reach_the_shell(monkeypatch):
    sent = []
    fake = types.SimpleNamespace(
        _request_wake=lambda: None,
        cfg={"name": 'bench"; rm -rf / #$(reboot)`id`'},
        sway=types.SimpleNamespace(command=sent.append),
    )
    monkeypatch.setattr(agent, "local_ips", lambda: ["10.0.0.5"])
    monkeypatch.setattr(agent.threading, "Timer", lambda *a, **k: types.SimpleNamespace(start=lambda: None))
    agent.Agent.identify(fake, 5)
    msg = sent[0].split('-m "', 1)[1].split('"', 1)[0]
    for bad in ('"', ";", "$", "`", "#"):
        assert bad not in msg
    assert "BENCH" in msg and "10.0.0.5" in msg


def test_parse_ts_handles_naive_server_times():
    t = agent.parse_ts("2026-10-24T12:00:00")
    assert t.tzinfo is not None and t.hour == 12
    assert agent.parse_ts(None) is None and agent.parse_ts("garbage") is None


def test_write_if_changed(tmp_path):
    p = tmp_path / "sub" / "f.conf"
    assert agent.write_if_changed(str(p), "a\n") is True
    assert agent.write_if_changed(str(p), "a\n") is False
    assert agent.write_if_changed(str(p), "b\n", mode=0o600) is True
    assert p.read_text() == "b\n" and oct(p.stat().st_mode & 0o777) == "0o600"


def test_write_if_changed_never_follows_symlinks(tmp_path):
    """The kiosk user owns its home; a symlink planted at the target or its temp
    file must be replaced, never written through (root runs this)."""
    victim = tmp_path / "victim"
    victim.write_text("root's file\n")
    home = tmp_path / "home"
    home.mkdir()
    # A symlink at the temp path: the old code opened it and wrote the target.
    (home / ".bash_profile.cove-tmp").symlink_to(victim)
    assert agent.write_if_changed(str(home / ".bash_profile"), "exec sway\n") is True
    assert victim.read_text() == "root's file\n"
    assert (home / ".bash_profile").read_text() == "exec sway\n"
    assert not (home / ".bash_profile").is_symlink()
    # A symlink at the target itself is replaced by a regular file.
    (home / ".profile").symlink_to(victim)
    assert agent.write_if_changed(str(home / ".profile"), "x\n") is True
    assert victim.read_text() == "root's file\n"
    assert not (home / ".profile").is_symlink() and (home / ".profile").read_text() == "x\n"


def test_import_local_cas_runs_as_the_kiosk_user(tmp_path, monkeypatch):
    """certutil and the NSS directory are handled as the kiosk user, and root
    never chowns anything under the kiosk's home."""
    cadir = tmp_path / "cas"
    cadir.mkdir()
    (cadir / "cove.crt").write_text("-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n")
    monkeypatch.setattr(agent.glob, "glob", lambda *a, **k: [str(cadir / "cove.crt")])
    monkeypatch.setattr(agent.shutil, "which", lambda name: "/usr/bin/" + name)
    monkeypatch.setattr(agent, "STATE_DIR", str(tmp_path / "state"))
    (tmp_path / "state").mkdir()
    calls = []
    monkeypatch.setattr(agent, "run", lambda cmd, **kw: calls.append((cmd, kw)) or (0, ""))
    chowned = []
    monkeypatch.setattr(agent.os, "chown", lambda *a: chowned.append(a))
    agent.import_local_cas(1000, 1000, str(tmp_path / "kiosk"))
    assert calls and all(c[0][:5] == ["setpriv", "--reuid=1000", "--regid=1000", "--clear-groups", "--"]
                         for c in calls)
    add = [c for c in calls if "-A" in c[0]]
    assert add and "-i" not in add[0][0] and "BEGIN CERTIFICATE" in add[0][1]["input_"]
    assert chowned == []


def test_output_mode():
    assert agent.output_mode({"width": 1920, "height": 1080, "refresh": 59951}) == "1920x1080@60"
    assert agent.output_mode({"width": 1280, "height": 720, "refresh": 0}) == "1280x720"
    assert agent.output_mode({}) is None


def test_self_update_runs_right_after_boot(monkeypatch):
    """Monotonic time starts near zero at boot; that must not look like a
    recent failed update."""
    calls = []
    fake = types.SimpleNamespace(
        agent_sha="old", cfg={"allow_agent_update": True}, update_failed_at=None, last_error=None,
        api=types.SimpleNamespace(request=lambda *a, **k: calls.append(a) or (_ for _ in ()).throw(RuntimeError("x"))),
    )
    monkeypatch.setattr(agent.time, "monotonic", lambda: 42.0)  # 42 s after boot
    agent.Agent.maybe_self_update(fake, {"agent_sha256": "new"})
    assert calls, "the update was not attempted"
    assert fake.update_failed_at == 42.0  # and a failure now backs off
    calls.clear()
    agent.Agent.maybe_self_update(fake, {"agent_sha256": "new"})
    assert not calls


@pytest.mark.parametrize("scheme,present,absent", [
    ("dark", ["--force-dark-mode", "--blink-settings=preferredColorScheme=0"], []),
    ("light", ["--blink-settings=preferredColorScheme=1"], ["--force-dark-mode"]),
    ("system", [], ["--force-dark-mode", "--blink-settings=preferredColorScheme=0",
                    "--blink-settings=preferredColorScheme=1"]),
])
def test_browser_colour_scheme_flags(scheme, present, absent):
    flags = agent.Browser.flags(scheme)
    for f in present:
        assert f in flags
    for f in absent:
        assert f not in flags


def test_volume_parsing(monkeypatch):
    fake = types.SimpleNamespace()
    for out, want in [("Volume: 0.40\n", (40, False)), ("Volume: 1.25 [MUTED]\n", (125, True)), ("", (None, None))]:
        fake._wpctl = lambda *a, out=out: (0 if out else 1, out)
        assert agent.Agent.get_volume(fake) == want


def test_sway_reloads_only_when_its_loaded_config_is_stale(tmp_path, monkeypatch):
    conf = tmp_path / "sway.conf"
    conf.write_text("new config\n")
    monkeypatch.setattr(agent, "SWAY_CONF", str(conf))
    sway = agent.Sway()
    sent = []
    monkeypatch.setattr(sway, "available", lambda: True)
    monkeypatch.setattr(sway, "command", sent.append)
    for loaded, reloads in [("old config\n", True), ("new config\n", False), (None, False)]:
        sent.clear()
        monkeypatch.setattr(sway, "loaded_config", lambda loaded=loaded: loaded)
        assert sway.reload_if_stale() is reloads
        assert sent == (["reload"] if reloads else [])


def test_audio_output_detects_the_dummy_sink():
    fake = types.SimpleNamespace()
    real = '  * node.description = "Built-in Audio Analog Stereo"\n  * node.name = "alsa_output.pci-0000_00_1b.0"\n'
    dummy = '  * node.description = "Dummy Output"\n  * node.name = "auto_null"\n'
    for out, want in [(real, "Built-in Audio Analog Stereo"), (dummy, None)]:
        fake._wpctl = lambda *a, out=out: (0, out)
        assert agent.Agent.audio_output(fake) == want
    fake._wpctl = lambda *a: (1, "")
    assert agent.Agent.audio_output(fake) is None


def test_volume_and_mute_commands_drive_wpctl():
    calls = []
    fake = types.SimpleNamespace(_wpctl=lambda *a: calls.append(a) or (0, ""))
    fake.set_volume = lambda level: agent.Agent.set_volume(fake, level)

    assert agent.Agent._execute(fake, "set_volume", {"level": 400}) == (True, "volume 150%")
    # Setting a level unmutes first, as the volume keys do.
    assert calls == [("set-mute", "@DEFAULT_AUDIO_SINK@", "0"),
                     ("set-volume", "@DEFAULT_AUDIO_SINK@", f"{agent.VOLUME_MAX:.2f}")]

    calls.clear()
    assert agent.Agent._execute(fake, "set_mute", {"muted": True}) == (True, "muted")
    assert calls == [("set-mute", "@DEFAULT_AUDIO_SINK@", "1")]


class FakeSway:
    """The kiosk's sway: which workspace shows, and every call in order."""

    def __init__(self):
        self.calls, self.showing_saver, self.broken = [], False, False
        self.power, self.apply_power, self.running = True, True, True

    def available(self):
        return self.running

    def is_on(self):
        return self.power

    def set_power(self, on):
        self.calls.append("on" if on else "off")
        if self.apply_power:
            self.power = on

    def _switch(self, name, saver):
        if self.broken:
            raise RuntimeError("sway closed the IPC socket")
        self.calls.append(name)
        self.showing_saver = saver

    def cover(self):
        self._switch("cover", True)

    def uncover(self):
        self._switch("uncover", False)


class FakeScreensaver:
    def __init__(self):
        self.calls, self.alive, self.launch_error = [], False, None
        self.during_launch = self.during_stop = lambda: None

    def running(self):
        return self.alive

    def stop(self, wait=True):
        self.alive = False
        self.calls.append("stop")
        self.during_stop()

    def launch(self):
        self.calls.append("launch")
        if self.launch_error:
            raise self.launch_error
        self.alive = True
        self.during_launch()


def _display_agent(session_user=None, browser_used=False, idle=4000, on_hours=True, **policy):
    """A real Agent (minus __init__, which needs a device) over fakes. ``idle``
    is in seconds; move it on with ``a.idle = n``."""
    a = agent.Agent.__new__(agent.Agent)
    a.sway, a.screensaver = FakeSway(), FakeScreensaver()
    a.policy = {"screensaver_minutes": 0, "screen_off_minutes": 0, "signout_minutes": 30, **policy}
    a.display_synced = a.display_on = True
    a.display_lock = agent.threading.Lock()
    a.display_target = a.display_error = None
    a.display_attempts = 0
    a.display_retry_at = 0.0
    a.forced_off = a.idle_signed_out = False
    a.covered = a.screensaver_up = a.screensaver_failed = False
    a.screensaver_checked = 0.0
    a.screensaver_lock = agent.threading.Lock()
    a.kick = agent.threading.Event()
    a.activity = types.SimpleNamespace(last=float("-inf"))  # no wait on wake, unless a test sets it
    a.last_error = None
    a.session_user, a.browser_used = session_user, browser_used
    a.idle, a.resets = idle, []
    a.effective_idle = lambda: a.idle
    a.in_on_hours = lambda: on_hours
    a.reset_browser = a.resets.append
    return a


@pytest.mark.parametrize("target", [False, True], ids=["sleep", "wake"])
def test_display_reports_readback_not_the_requested_power(monkeypatch, target):
    now = [100.0]
    monkeypatch.setattr(agent.time, "monotonic", lambda: now[0])
    a = _display_agent(idle=0)
    a.display_on = a.sway.power = not target
    a.sway.apply_power = False
    a.forced_off = not target

    a._display_tick()
    now[0] += 1
    a._display_tick()
    command = "on" if target else "off"
    assert a.sway.calls == [command]
    assert a.display_on is not target
    assert a.display_error is None

    now[0] += 1
    a._display_tick()
    assert a.sway.calls == [command] * 2
    assert "not confirmed" in a.display_error

    for _ in range(59):
        now[0] += 1
        a._display_tick()
    assert a.sway.calls == [command] * 3
    assert a.display_on is not target
    assert "not confirmed" in a.display_error

    a.kick.clear()
    a.sway.power = target
    a._display_tick()
    assert a.display_on is target and a.kick.is_set()
    assert a.display_error is None
    assert a.sway.calls == [command] * 3


def test_display_converges_during_settle_window_without_retrying(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(agent.time, "monotonic", lambda: now[0])
    a = _display_agent(idle=0)
    a.forced_off = True
    a.sway.apply_power = False
    a._display_tick()
    now[0] += 1
    a.sway.power = False
    a._display_tick()
    assert a.display_on is False
    assert a.sway.calls == ["off"]


def test_display_becomes_unconfirmed_when_sway_or_its_readback_disappears():
    a = _display_agent(idle=0)
    a.sway.apply_power = False
    a.sway.power = None
    a._display_tick()
    assert a.display_on is None
    a.sway.power = True
    a._display_tick()
    assert a.display_on is True
    a.sway.running = False
    a._display_tick()
    assert a.display_on is None


def test_input_reverses_unconfirmed_sleep_before_the_outputs_go_dark():
    a = _display_agent(idle=0)
    a.forced_off = True
    a.sway.apply_power = False
    a._display_tick()
    assert a.display_on is True
    a._on_input()
    assert a.sway.calls == ["off", "on"]
    assert not a.forced_off


def test_display_reports_a_pending_transition_when_sway_disappears(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(agent.time, "monotonic", lambda: now[0])
    a = _display_agent(idle=0)
    a.forced_off = True
    a.sway.apply_power = False
    a._display_tick()
    a.sway.running = False
    now[0] += 1
    a._display_tick()
    assert a.display_on is None and a.display_error is None
    now[0] += 1
    a._display_tick()
    assert "not confirmed" in a.display_error
    assert a.sway.calls == ["off"]


def test_sleep_before_first_display_tick_keeps_settle_deadline(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(agent.time, "monotonic", lambda: now[0])
    a = _display_agent(idle=0)
    a.display_synced = False
    a.display_on = None
    a.sway.apply_power = False

    ok, _ = a._execute("screen_off", {})
    assert ok and a.sway.calls == ["off"]

    counts = []
    for elapsed in range(1, 7):
        now[0] = 100.0 + elapsed
        a._display_tick()
        counts.append(len(a.sway.calls))
        if elapsed == 1:
            assert a.display_error is None
    assert counts == [1, 2, 2, 3, 3, 3]  # requests at 0, 2 and 4 seconds
    assert a.sway.calls == ["off"] * 3
    assert "not confirmed" in a.display_error


def test_sway_reconnects_do_not_reset_sleep_retry_budget(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(agent.time, "monotonic", lambda: now[0])
    a = _display_agent(idle=0)
    a.sway.apply_power = False
    ok, _ = a._execute("screen_off", {})
    assert ok

    for elapsed in range(1, 21):
        now[0] = 100.0 + elapsed
        a.sway.running = elapsed % 2 == 0
        a._display_tick()
    assert a.sway.calls == ["off"] * 3
    assert a.display_on is True
    assert "not confirmed" in a.display_error

    now[0] += 1
    a.sway.running = False
    a._display_tick()
    now[0] += 1
    a.sway.running = True
    a.sway.power = False
    a._display_tick()
    assert a.display_on is False
    assert a.display_error is None
    assert a.sway.calls == ["off"] * 3


@pytest.mark.parametrize("outputs,expected", [
    ([{"active": True, "power": True}, {"active": True, "dpms": True}], True),
    ([{"active": True, "power": False, "dpms": True}, {"active": True, "dpms": False}], False),
    ([{"active": True, "power": False}, {"active": False, "power": True}], False),
    ([{"active": True, "power": True}, {"active": True, "power": False}], None),
    ([{"active": True}], None),
    ([{"active": True, "power": None, "dpms": True}], None),
    ([{"active": True, "power": 1}], None),
    ([{"active": False, "power": True}], None),
    ([], None),
    ([None], None),
    (None, None),
])
def test_output_power_needs_unanimous_boolean_readback(monkeypatch, outputs, expected):
    sway = agent.Sway()
    monkeypatch.setattr(sway, "outputs", lambda: outputs)
    assert sway.is_on() is expected


def test_output_power_is_unknown_on_ipc_failure(monkeypatch):
    def unavailable():
        raise OSError("no socket")

    sway = agent.Sway()
    monkeypatch.setattr(sway, "outputs", unavailable)
    assert sway.is_on() is None


@pytest.mark.parametrize("session_user,browser_used,idle,expected", [
    ("alice", False, 4000, ["idle"]),   # a Cove session: as before
    (None, True, 4000, ["idle"]),       # used, but the sign-in never reached Cove
    (None, False, 4000, []),            # untouched since the last wipe: nothing to clear
    (None, True, 60, []),               # not idle long enough
])
def test_idle_signout_wipes_a_used_browser_without_a_cove_session(session_user, browser_used, idle, expected):
    a = _display_agent(session_user, browser_used, idle)
    a._display_tick()
    assert a.resets == expected
    a._display_tick()
    assert a.resets == expected  # once per idle stretch


@pytest.mark.parametrize("interface", [b"ext_idle_notifier_v1", b"org_kde_kwin_idle"])
def test_wayland_activity_counts_only_resumes(interface):
    def frame(obj, op, data=b""):
        return struct.pack("=II", obj, (8 + len(data)) << 16 | op) + data

    def advertised(name, iface):
        string = iface + b"\0"
        data = struct.pack("=II", name, len(string)) + string + b"\0" * (-len(string) % 4)
        return frame(2, 0, data + struct.pack("=I", 1))

    client, server = socket.socketpair()
    with client, server:
        server.settimeout(1)
        monitor = agent.WaylandActivity(client)
        assert server.recv(128) == frame(1, 1, struct.pack("=I", 2))
        globals_ = advertised(9, interface) + advertised(7, b"wl_seat")
        server.sendall(globals_[:5])
        assert not monitor.read()
        server.sendall(globals_[5:] + frame(5, 0))  # initial idled is not input
        assert not monitor.read()
        seat = frame(2, 0, advertised(7, b"wl_seat")[8:] + struct.pack("=I", 3))
        notifier = frame(2, 0, advertised(9, interface)[8:] + struct.pack("=I", 4))
        if interface == b"ext_idle_notifier_v1":
            subscribe = frame(4, 1, struct.pack("=III", 5, 0, 3))
        else:
            subscribe = frame(4, 0, struct.pack("=III", 5, 3, 0))
        expected = seat + notifier + subscribe
        assert server.recv(len(expected), socket.MSG_WAITALL) == expected
        server.sendall(frame(5, 1) + frame(5, 0))
        assert monitor.read()
        server.sendall(frame(5, 1))
        assert monitor.read()
        server.shutdown(socket.SHUT_WR)
        with pytest.raises(OSError):
            monitor.read()


def test_input_marks_the_browser_used_and_a_reset_clears_it(monkeypatch):
    a = _display_agent()
    a.forced_off = a.idle_signed_out = True
    a._on_input()
    assert a.browser_used and not a.idle_signed_out


def test_api_never_follows_a_redirect_with_the_device_token():
    import http.server
    import threading

    hits = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append((self.path, self.headers.get("Authorization")))
            if self.path == "/api/thin-client/agent":
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{srv.server_address[1]}/elsewhere")
                self.end_headers()
            else:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"evil")

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        api = agent.Api(f"http://127.0.0.1:{srv.server_address[1]}", "ctc_secret")
        with pytest.raises(agent.urllib.error.HTTPError) as e:
            api.request("GET", "/api/thin-client/agent")
        assert e.value.code == 302
        assert [h[0] for h in hits] == ["/api/thin-client/agent"]
    finally:
        srv.shutdown()


# ── Screensaver ──────────────────────────────────────────────────────────────

SAVER, DARK, BROWSER = "screensaver", "dark", "browser"


def _on_screen(a):
    if not a.display_on:
        return DARK
    return SAVER if a.sway.showing_saver else BROWSER


@pytest.mark.parametrize("saver,off,on_hours,timeline", [
    # Screensaver first, then the monitor powers off.
    (5, 15, True, [(299, BROWSER), (300, SAVER), (899, SAVER), (900, DARK), (5000, DARK)]),
    # Screen off due first, or at the same moment: the screensaver never shows.
    (15, 5, True, [(299, BROWSER), (300, DARK), (900, DARK)]),
    (5, 5, True, [(299, BROWSER), (300, DARK), (301, DARK)]),
    # Either one set to never.
    (0, 15, True, [(899, BROWSER), (900, DARK)]),
    (5, 0, True, [(299, BROWSER), (300, SAVER), (90000, SAVER)]),
    (0, 0, True, [(90000, BROWSER)]),
    # Outside on hours the screen goes dark after one idle minute, whatever is set.
    (5, 15, False, [(59, BROWSER), (60, DARK), (300, DARK)]),
    (1, 0, False, [(59, BROWSER), (60, DARK)]),
])
def test_screensaver_and_screen_off_timing(saver, off, on_hours, timeline):
    a = _display_agent(on_hours=on_hours, screensaver_minutes=saver, screen_off_minutes=off, signout_minutes=0)
    for idle, expected in timeline:
        a.idle = idle
        a._display_tick()
        assert (idle, _on_screen(a)) == (idle, expected)
    if SAVER not in [e for _, e in timeline]:
        assert a.screensaver.calls == []


def test_a_policy_without_the_field_shows_it_after_five_minutes():
    a = _display_agent()
    a.policy = {}
    assert a.idle_timeouts() == (300, 900)


def test_screen_off_at_the_same_time_cancels_the_screensaver():
    assert _display_agent(screensaver_minutes=5, screen_off_minutes=5).idle_timeouts() == (0, 300)


@pytest.mark.parametrize("keeps_awake,expected", [(True, BROWSER), (False, SAVER)])
def test_playing_audio_holds_the_screensaver_off(monkeypatch, keeps_awake, expected):
    a = _display_agent(screensaver_minutes=5, media_keeps_awake=keeps_awake)
    del a.effective_idle  # the real one
    a.keep_awake_until = None
    a.activity = types.SimpleNamespace(last=0.0, idle_seconds=lambda: 400)
    monkeypatch.setattr(agent, "audio_playing", lambda: True)
    a._display_tick()
    assert _on_screen(a) == expected


def test_audio_starting_takes_the_screensaver_down():
    a = _display_agent(idle=300, screensaver_minutes=5)
    a._display_tick()
    assert _on_screen(a) == SAVER
    a.idle = 0  # what effective_idle() says while audio plays, with no input
    a._display_tick()
    assert _on_screen(a) == BROWSER and not a.screensaver.alive


def test_input_dismisses_the_screensaver_at_once():
    a = _display_agent(idle=300, screensaver_minutes=5)
    a._display_tick()
    a.idle = 0
    a._on_input()  # the activity thread, not the next display tick
    assert _on_screen(a) == BROWSER and not a.screensaver.alive


def test_the_browser_stays_covered_while_dark_and_is_uncovered_before_the_screen_lights():
    """The input that wakes a dark screen must not reach the page either."""
    a = _display_agent(idle=300, screensaver_minutes=5, screen_off_minutes=10)
    a._display_tick()
    a.idle = 600
    a._display_tick()
    assert not a.display_on and not a.screensaver.alive  # nothing drawn for nobody
    assert a.sway.showing_saver
    a.idle = 0
    a._on_input()
    assert a.sway.calls == ["cover", "off", "uncover", "on"]


def test_idle_signout_runs_under_the_screensaver():
    a = _display_agent("alice", idle=300, screensaver_minutes=5, signout_minutes=30)
    a._display_tick()
    a.idle = 1800
    a._display_tick()
    assert a.resets == ["idle"] and _on_screen(a) == SAVER


def test_a_screensaver_that_cannot_start_leaves_the_rest_working():
    a = _display_agent("alice", idle=300, screensaver_minutes=5, screen_off_minutes=10, signout_minutes=15)
    a.screensaver.launch_error = RuntimeError("no chromium")
    a._display_tick()
    assert _on_screen(a) == BROWSER and "no chromium" in a.last_error
    a.idle = 301
    a._display_tick()
    assert a.screensaver.calls.count("launch") == 1  # not once a second
    a.idle = 600
    a._display_tick()
    assert _on_screen(a) == DARK
    a.idle = 900
    a._display_tick()
    assert a.resets == ["idle"]
    # The next idle stretch tries again.
    a.screensaver.launch_error = None
    a.idle = 0
    a._on_input()
    a.idle = 300
    a._display_tick()
    assert _on_screen(a) == SAVER


def test_a_crashed_screensaver_gives_the_browser_back():
    a = _display_agent(idle=300, screensaver_minutes=5, screen_off_minutes=10)
    a._display_tick()
    a.screensaver.alive = False
    a.screensaver_checked -= 5  # it looks every five seconds
    a.idle = 305
    a._display_tick()
    assert _on_screen(a) == BROWSER and "exited" in a.last_error
    a.idle = 600
    a._display_tick()
    assert _on_screen(a) == DARK


def test_input_while_the_screensaver_starts_wins():
    a = _display_agent(idle=300, screensaver_minutes=5)
    a.screensaver.during_launch = a._on_input
    a._display_tick()
    assert _on_screen(a) == BROWSER and not a.screensaver.alive and not a.screensaver_up


def test_input_between_the_idle_check_and_the_cover_wins():
    """The input thread looks while the display loop is still covering: it must
    wait for that and undo it, not see "nothing covered" and leave."""
    a = _display_agent(idle=300, screensaver_minutes=5)
    real_cover, typed = a.sway.cover, []

    def cover():
        typed.append(agent.threading.Thread(target=a._on_input))
        typed[0].start()
        typed[0].join(0.2)
        real_cover()

    a.sway.cover = cover
    a._display_tick()
    typed[0].join(5)
    assert _on_screen(a) == BROWSER and not a.screensaver.alive and not a.screensaver_up


def test_input_while_an_old_screensaver_stops_is_never_covered():
    """Stopping one that is still shutting down can take seconds."""
    a = _display_agent(idle=300, screensaver_minutes=5)

    def someone_types():
        a.idle = 0
        a._on_input()

    a.screensaver.during_stop = someone_types
    a._display_tick()
    assert a.sway.calls == [] and "launch" not in a.screensaver.calls


@pytest.mark.parametrize("dark", [False, True])
def test_the_page_stays_covered_until_the_click_of_a_tap_has_been_sent(monkeypatch, dark):
    """libinput sends it when the finger lifts, up to 180 ms after we see it land."""
    a = _display_agent(idle=300, screensaver_minutes=5, screen_off_minutes=10)
    a._display_tick()
    if dark:
        a.idle = 600
        a._display_tick()
    clock, waits = [1000.0], []

    def sleep(seconds):
        waits.append(seconds)
        assert a.sway.showing_saver and not a.screensaver_lock.locked()
        if len(waits) == 1:
            # The display loop notices the input 100 ms in. It must not
            # uncover early either.
            clock[0] += 0.1
            a._display_tick()
        clock[0] = max(clock[0], a.activity.last + agent.WAKE_GRACE)

    monkeypatch.setattr(agent, "time", types.SimpleNamespace(monotonic=lambda: clock[0], sleep=sleep))
    a.idle, a.activity.last = 0, clock[0]
    a._on_input()
    assert waits == pytest.approx([agent.WAKE_GRACE, agent.WAKE_GRACE - 0.1]) and agent.WAKE_GRACE > 0.18
    assert _on_screen(a) == BROWSER and not a.screensaver.alive


def test_input_with_nothing_covered_does_not_wait(monkeypatch):
    a = _display_agent(idle=0)
    a.activity.last = agent.time.monotonic()
    monkeypatch.setattr(agent.time, "sleep", lambda s: pytest.fail("waited"))
    a._on_input()


def test_the_agent_log_includes_the_browser_and_the_screensaver(monkeypatch):
    ran = []
    monkeypatch.setattr(agent, "run", lambda cmd, **kw: ran.append(cmd) or (0, ""))
    agent.Agent._execute(types.SimpleNamespace(), "logs", {})
    units = [ran[0][i + 1] for i, arg in enumerate(ran[0]) if arg == "-u"]
    assert units == ["cove-thin-client", agent.BROWSER_UNIT, agent.SCREENSAVER_UNIT]


def test_a_crash_is_uncovered_even_if_sway_misses_the_first_request():
    a = _display_agent(idle=300, screensaver_minutes=5)
    a._display_tick()
    a.sway.broken, a.screensaver.alive = True, False
    a.screensaver_checked -= 5
    a._display_tick()
    assert _on_screen(a) == SAVER
    a.sway.broken = False
    a._display_tick()  # still idle: no input needed
    assert _on_screen(a) == BROWSER


def test_dismissing_is_retried_when_sway_does_not_answer():
    a = _display_agent(idle=300, screensaver_minutes=5)
    a._display_tick()
    a.idle = 0
    a.sway.broken = True
    a._on_input()  # must not raise: it would end the activity thread
    assert a.covered
    a.sway.broken = False
    a._display_tick()
    assert _on_screen(a) == BROWSER


def test_a_restarted_agent_takes_down_the_screensaver_it_finds():
    a = _display_agent(idle=0, screensaver_minutes=5)
    a.display_synced = False
    a.sway.showing_saver = True
    a._display_tick()
    assert _on_screen(a) == BROWSER and a.screensaver.calls == ["stop"]


def test_the_browser_is_pinned_away_from_the_screensaver_workspace(monkeypatch):
    """A browser relaunched by an idle sign-out must open underneath."""
    monkeypatch.setattr(agent, "keyboard_layout", lambda: ("us", ""))
    rules = dict(re.findall(r'^assign \[app_id="([^"]+)"\] workspace (.+)$', agent.sway_config(), re.M))

    def workspace(app_id):
        return [ws for pattern, ws in rules.items() if re.search(pattern, app_id)]

    def app_id(flags):
        return next(f.split("=", 1)[1] for f in flags if f.startswith("--class="))

    assert workspace(app_id(agent.Screensaver.flags())) == [agent.SCREENSAVER_WS]
    assert workspace(app_id(agent.Browser.flags())) == ["number 1"]
    assert workspace("anything-else") == ["number 1"]


def test_cover_and_uncover_follow_the_workspace_the_browser_is_on(monkeypatch):
    """A browser an older agent started may not be on workspace 1."""
    sway, sent = agent.Sway(), []
    tree = {"type": "root", "nodes": [{"type": "output", "nodes": [
        {"type": "workspace", "num": 1, "nodes": []},
        {"type": "workspace", "num": 2, "nodes": [{"type": "con", "app_id": agent.BROWSER_APP_ID}]},
    ]}]}
    monkeypatch.setattr(sway, "_call", lambda *a: tree)
    monkeypatch.setattr(sway, "command", sent.append)
    sway.cover()
    sway.uncover()
    assert sent == [f"workspace number 2; workspace {agent.SCREENSAVER_WS}", "workspace number 2"]
    tree["nodes"] = []  # the browser is restarting
    sway.uncover()
    assert sent[-1] == "workspace number 1"


def test_screensaver_page_is_local_and_leaves_nothing_in_place():
    page = agent.SCREENSAVER_HTML
    assert agent.SCREENSAVER_PAGE.startswith(agent.SHARE + "/")  # what the Chromium policy allows
    for remote in ("http", "//cdn", "url(", "<script", "<link", "<img", "@import", "__"):
        assert remote not in page
    # Everything drawn sits in the two travelling wrappers or is the drifting scanline.
    body = page.split("<body>", 1)[1].split("</body>", 1)[0].strip()
    assert re.fullmatch(r'<div class="x"><div class="y">.*</div></div>\n<div class="scan"></div>', body, re.S)
    for name in ("x", "y", "scan"):
        assert f"@keyframes {name}{{to{{transform:translate" in page
        assert re.search(rf"animation:{name} \d+s linear infinite", page)


def test_screensaver_has_no_network_and_its_own_profile(monkeypatch):
    ran = []
    monkeypatch.setattr(agent, "run", lambda cmd, **kw: ran.append(cmd) or (0, ""))
    monkeypatch.setattr(agent, "kiosk_ids", lambda: (1000, 1000, "/home/kiosk"))
    monkeypatch.setattr(agent, "write_if_changed", lambda *a, **k: True)
    wiped = []
    monkeypatch.setattr(agent, "fresh_profile", wiped.append)
    agent.Screensaver(types.SimpleNamespace(wayland_display=lambda: "wayland-1")).launch()
    cmd = ran[-1]
    assert cmd[0] == "systemd-run" and "--uid=1000" in cmd and "PrivateNetwork=yes" in cmd
    assert cmd[cmd.index("--") + 1] == "/usr/bin/chromium" and cmd[-1] == f"file://{agent.SCREENSAVER_PAGE}"
    assert wiped == [agent.SCREENSAVER_PROFILE] and agent.SCREENSAVER_PROFILE != agent.PROFILE_DIR
