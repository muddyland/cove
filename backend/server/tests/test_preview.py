"""Tests for workspace screen previews (server.preview + the preview endpoints).

The capture itself talks to a real Selkies stream over ``docker exec``, so what
is exercised here is everything around it: stripe assembly, the refusal to serve
a partial frame, the passive-only guarantee, and the API's ownership/lifecycle
behaviour.
"""

import io

from PIL import Image

from server.db import SessionLocal
from server.models import Workspace
from server.preview import _MARKER, _decode_payload, assemble, capture
from server.tests.helpers import (
    add_image,
    auth_header,
    create_user_via_admin,
    login,
    set_workspace_status,
    setup_admin,
)


def _jpeg(width: int, height: int, colour=(30, 90, 140)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), colour).save(buf, "JPEG")
    return buf.getvalue()


def _stripes(width=320, height=180, rows=4):
    """A complete, gap-free set of stripes covering height."""
    step = height // rows
    return {y: _jpeg(width, step) for y in range(0, height, step)}


# --- assembly -------------------------------------------------------------


def test_assemble_composites_full_frame():
    out = assemble(_stripes())
    assert out
    img = Image.open(io.BytesIO(out))
    assert img.format == "JPEG"
    # Downscaled to the thumbnail bound, aspect preserved.
    assert img.width <= 480 and img.height <= 480
    assert abs(img.width / img.height - 320 / 180) < 0.05


def test_assemble_rejects_a_frame_with_a_gap():
    """A missing stripe would render as a black band through the screenshot,
    which reads as a broken workspace rather than a missing preview."""
    stripes = _stripes(rows=4)
    del stripes[sorted(stripes)[1]]
    assert assemble(stripes) is None


def test_assemble_rejects_overlapping_stripes():
    stripes = {0: _jpeg(320, 45), 20: _jpeg(320, 45)}  # 20 != 0 + 45
    assert assemble(stripes) is None


def test_assemble_handles_no_stripes_and_junk():
    assert assemble({}) is None
    assert assemble({0: b"not a jpeg"}) is None


# --- exec payload decoding ------------------------------------------------


def test_decode_payload_ignores_surrounding_chatter():
    import base64 as b64
    import json

    payload = b64.b64encode(json.dumps({"0": b64.b64encode(b"xy").decode()}).encode()).decode()
    stdout = f"some native library chatter\n{_MARKER}{payload}\ntrailing noise\n".encode()
    assert _decode_payload(stdout) == {0: b"xy"}


def test_decode_payload_returns_none_without_marker():
    assert _decode_payload(b"just noise\n") is None
    assert _decode_payload(b"") is None


# --- capture orchestration ------------------------------------------------


class _FakeContainer:
    """Records exec invocations and replays canned (exit_code, output) results
    through the low-level exec API the capped reader uses."""

    def __init__(self, results):
        from types import SimpleNamespace

        self._results = list(results)
        self.calls = []
        self.id = "c1"
        self.name = "cove-ws-1"
        self.client = SimpleNamespace(api=self)
        self._pending = None

    def exec_create(self, cid, cmd, **kwargs):
        self.calls.append(cmd)
        self._pending = self._results.pop(0)
        return {"Id": "exec-1"}

    def exec_start(self, exec_id, stream=True):
        _, out = self._pending
        # Chunked like a real stream.
        for i in range(0, len(out), 4096):
            yield out[i : i + 4096]

    def exec_inspect(self, exec_id):
        return {"ExitCode": self._pending[0]}


def test_capture_falls_through_interpreters_until_one_works():
    payload = _MARKER + __import__("base64").b64encode(
        __import__("json").dumps({}).encode()
    ).decode()
    container = _FakeContainer([(127, b"not found"), (0, payload.encode())])
    # Empty stripe set => no frame, but the second interpreter was reached.
    assert capture(container, 3000) is None
    assert len(container.calls) == 2
    assert container.calls[0][0] != container.calls[1][0]


def _targets(container):
    """The [[url, may_start], ...] the client was handed.

    argv: [python, -c, src, targets_json, passive_wait, active_wait]
    """
    import json

    return json.loads(container.calls[0][3])


def test_capture_tries_the_current_endpoint_before_the_legacy_one():
    """Selkies moved the stream socket to /api/websockets and 404s the old path;
    older images do the reverse, so both spellings have to be attempted."""
    container = _FakeContainer([(0, b"")])
    capture(container, 3000, passive_only=False)
    urls = [url for url, _ in _targets(container)]
    assert urls == [
        "ws://localhost:3000/api/websockets?role=viewer",
        "ws://localhost:3000/api/websockets",
        "ws://localhost:3000/websockets",
    ]


def test_capture_never_lets_a_viewer_try_to_start_a_stream():
    """The viewer role can only receive a broadcast someone else's session is
    producing, so asking it for a stream would just burn the active window."""
    container = _FakeContainer([(0, b"")])
    capture(container, 3000, passive_only=False)
    viewer = [t for t in _targets(container) if "role=viewer" in t[0]]
    assert viewer and all(may_start is False for _, may_start in viewer)


def test_capture_passive_only_offers_no_target_that_may_start_a_stream():
    """The passive-only contract is what keeps a refresh from evicting a live
    viewer: with it set, no candidate may become the primary client."""
    container = _FakeContainer([(0, b"")])
    capture(container, 3000, passive_only=True)
    targets = _targets(container)
    assert targets and not any(may_start for _, may_start in targets)
    # The viewer endpoint is still tried: it is the one that can take a frame
    # from a session someone is watching.
    assert any("role=viewer" in url for url, _ in targets)


def test_capture_survives_exec_errors():
    class Boom(_FakeContainer):
        def exec_create(self, cid, cmd, **kwargs):
            raise RuntimeError("daemon gone")

    assert capture(Boom([]), 3000) is None


def test_capture_drops_oversized_output():
    """Whatever the user's container prints is bounded before it reaches the
    control plane's memory."""
    from server.preview import _MAX_EXEC_BYTES

    container = _FakeContainer([(0, b"x" * (_MAX_EXEC_BYTES + 1))])
    assert capture(container, 3000) is None
    # One interpreter attempt, then give up — never "try the next one" with a
    # payload that already blew the budget.
    assert len(container.calls) == 1


def test_assemble_rejects_oversized_stripes():
    import io as _io

    from PIL import Image

    from server.preview import _MAX_STRIPE_PX

    big = Image.new("RGB", (_MAX_STRIPE_PX[0] + 1, 8))
    buf = _io.BytesIO()
    big.save(buf, "JPEG")
    assert assemble({0: buf.getvalue()}) is None


def test_capture_client_only_sends_settings_for_a_target_that_may_start():
    """Becoming primary evicts whoever is watching, so assert the client source
    actually gates the SETTINGS send on the per-target flag."""
    from server.preview import _CAPTURE_SRC

    assert "if not stripes and may_start:" in _CAPTURE_SRC
    settings_at = _CAPTURE_SRC.index("SETTINGS,")
    guard_at = _CAPTURE_SRC.index("if not stripes and may_start:")
    assert guard_at < settings_at, "SETTINGS must be sent only inside the guard"


def test_capture_reports_when_no_endpoint_answers(caplog):
    """A moved endpoint used to be indistinguishable from a missing interpreter
    and invisible above DEBUG, which is how every preview went quietly blank."""
    import logging

    from server.preview import _ERR_MARKER

    note = f"{_ERR_MARKER} ws://localhost:3000/api/websockets -> InvalidStatus: HTTP 404\n"
    container = _FakeContainer([(0, note.encode())])
    with caplog.at_level(logging.WARNING, logger="server.preview"):
        assert capture(container, 3000) is None
    assert "no stream reachable" in caplog.text
    assert "HTTP 404" in caplog.text


def test_capture_stays_quiet_when_the_stream_is_merely_not_up_yet():
    """The client reports nothing when an endpoint answered but had no frame —
    ordinary during a launch, and not worth a warning on every retry."""
    import logging

    container = _FakeContainer([(0, b"")])
    caplog_records = []
    handler = logging.Handler()
    handler.emit = caplog_records.append
    logger = logging.getLogger("server.preview")
    logger.addHandler(handler)
    try:
        assert capture(container, 3000) is None
    finally:
        logger.removeHandler(handler)
    assert [r for r in caplog_records if r.levelno >= logging.WARNING] == []


def test_failure_note_is_flattened_and_bounded():
    """The text comes from a process in the user's container, so it is truncated
    and single-lined before it reaches a log."""
    from server.preview import _ERR_MARKER, _failure_note

    assert _failure_note(b"nothing here") == ""
    note = _failure_note(f"{_ERR_MARKER}  a\tvery   spaced {'x' * 500}\n".encode())
    assert note.startswith(": a very spaced ")
    assert len(note) <= 302 and "\n" not in note and "\t" not in note


def test_capture_client_emits_the_marker_the_parser_expects():
    """The client and the parser must agree on the marker; they used to hardcode
    it separately, so a rename could break capture with tests still green."""
    from server.preview import _CAPTURE_SRC

    assert "__COVE_MARKER__" not in _CAPTURE_SRC, "placeholder was not substituted"
    assert _MARKER in _CAPTURE_SRC


# --- the capture client itself, against a fake Selkies ----------------------
#
# Selkies 2.3 is a single Rust executable: its images keep a Python
# interpreter but no `websockets` package. The client used to import it, died on
# the import in every workspace, and no launch ever got a first frame. These run
# the real client source in a subprocess where `websockets` can't be imported,
# against a small stdlib server speaking Selkies' wire format.


class _FakeSelkies:
    """One-connection-at-a-time WebSocket server on 127.0.0.1.

    ``/api/websockets``: answers SETTINGS + START_VIDEO with a frame (one stripe
    fragmented, a ping first). ``...?role=viewer``: broadcasts a frame on
    connect, as a stream someone else is watching does. Anything else: 404.
    Records every text message a client sent, per path.
    """

    def __init__(self, stripes, *, broadcast=False):
        import socket
        import threading

        self.stripes = stripes
        self.broadcast = broadcast
        self.received: dict[str, list[str]] = {}
        self.pongs = 0
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(4)
        self.port = self.srv.getsockname()[1]
        self._stop = False
        threading.Thread(target=self._serve, daemon=True).start()

    def close(self):
        self._stop = True
        self.srv.close()

    @staticmethod
    def _frame(op, data, fin=True):
        import struct

        n = len(data)
        b0 = (0x80 if fin else 0) | op
        if n < 126:
            head = struct.pack(">BB", b0, n)
        elif n < 65536:
            head = struct.pack(">BBH", b0, 126, n)
        else:
            head = struct.pack(">BBQ", b0, 127, n)
        return head + data

    @staticmethod
    def _read_frame(conn, buf):
        import struct

        def need(n):
            while len(buf) < n:
                chunk = conn.recv(65536)
                if not chunk:
                    raise ConnectionError
                buf.extend(chunk)
            out = bytes(buf[:n])
            del buf[:n]
            return out

        b0, b1 = need(2)
        n = b1 & 0x7F
        if n == 126:
            n = struct.unpack(">H", need(2))[0]
        elif n == 127:
            n = struct.unpack(">Q", need(8))[0]
        assert b1 & 0x80, "client frames must be masked"
        mask = need(4)
        data = bytes(c ^ mask[i % 4] for i, c in enumerate(need(n)))
        return b0 & 0x0F, data

    def _send_frame_stripes(self, conn, frame_id=7):
        conn.sendall(self._frame(0x9, b"hi"))
        for i, (y, jpeg) in enumerate(sorted(self.stripes.items())):
            msg = bytes([0x03]) + frame_id.to_bytes(3, "big") + y.to_bytes(2, "big") + jpeg
            if i == 1:  # fragmented, as RFC 6455 allows any message to be
                half = len(msg) // 2
                conn.sendall(self._frame(0x2, msg[:half], fin=False))
                conn.sendall(self._frame(0x0, msg[half:]))
            else:
                conn.sendall(self._frame(0x2, msg))

    def _serve(self):
        import base64
        import hashlib

        while not self._stop:
            try:
                conn, _ = self.srv.accept()
            except OSError:
                return
            with conn:
                try:
                    buf = bytearray()
                    while b"\r\n\r\n" not in buf:
                        buf.extend(conn.recv(4096))
                    end = buf.index(b"\r\n\r\n")
                    head = bytes(buf[:end]).decode()
                    del buf[: end + 4]
                    path = head.split(" ")[1]
                    if path not in ("/api/websockets", "/api/websockets?role=viewer"):
                        conn.sendall(b"HTTP/1.1 404 Not Found\r\ncontent-length: 0\r\n\r\n")
                        continue
                    key = next(
                        line.split(":", 1)[1].strip()
                        for line in head.split("\r\n")
                        if line.lower().startswith("sec-websocket-key:")
                    )
                    accept = base64.b64encode(
                        hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()
                    ).decode()
                    conn.sendall(
                        b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                        b"Connection: Upgrade\r\nSec-WebSocket-Accept: " + accept.encode() + b"\r\n\r\n"
                    )
                    conn.sendall(self._frame(0x1, b"MODE websockets"))
                    sent = self.received.setdefault(path, [])
                    if self.broadcast and "role=viewer" in path:
                        self._send_frame_stripes(conn)
                    while True:
                        op, data = self._read_frame(conn, buf)
                        if op == 0x1:
                            sent.append(data.decode())
                            if data == b"START_VIDEO" and "role=viewer" not in path:
                                self._send_frame_stripes(conn)
                        elif op == 0xA:
                            self.pongs += 1
                        elif op == 0x8:
                            break
                except (ConnectionError, OSError, StopIteration):
                    pass


def _run_client(tmp_path, targets, passive_wait=0.3, active_wait=3.0):
    """Run the real capture client the way a Selkies 2.3 image would: an
    interpreter on which ``import websockets`` fails."""
    import json
    import subprocess
    import sys

    from server.preview import _CAPTURE_SRC

    (tmp_path / "websockets.py").write_text("raise ImportError('not in this image')\n")
    return subprocess.run(
        [sys.executable, "-c", _CAPTURE_SRC, json.dumps(targets), str(passive_wait), str(active_wait)],
        cwd=tmp_path,  # `-c` puts the cwd first on sys.path, shadowing any install
        capture_output=True,
        timeout=60,
    )


def test_capture_client_needs_no_websockets_package(tmp_path):
    stripes = _stripes(width=640, height=360, rows=4)
    server = _FakeSelkies(stripes)
    try:
        url = f"ws://127.0.0.1:{server.port}"
        proc = _run_client(tmp_path, [[f"{url}/api/websockets", True], [f"{url}/websockets", True]])
    finally:
        server.close()
    assert proc.returncode == 0, proc.stderr.decode()
    got = _decode_payload(proc.stdout)
    assert got == stripes  # every stripe, the fragmented one included, byte for byte
    assert got is not None and assemble(got)
    assert server.received["/api/websockets"][-1] == "START_VIDEO"
    assert server.pongs >= 1  # answered the server's ping


def test_capture_client_takes_a_broadcast_frame_without_announcing_itself(tmp_path):
    """A viewer that receives someone else's broadcast must send nothing: a
    SETTINGS from Cove is what evicts the user watching."""
    stripes = _stripes(rows=3)
    server = _FakeSelkies(stripes, broadcast=True)
    try:
        url = f"ws://127.0.0.1:{server.port}"
        proc = _run_client(
            tmp_path, [[f"{url}/api/websockets?role=viewer", False], [f"{url}/api/websockets", True]],
            passive_wait=3.0,
        )
    finally:
        server.close()
    assert _decode_payload(proc.stdout) == stripes
    assert server.received == {"/api/websockets?role=viewer": []}


def test_capture_client_reports_when_no_endpoint_answers(tmp_path):
    server = _FakeSelkies({})
    try:
        proc = _run_client(tmp_path, [[f"ws://127.0.0.1:{server.port}/websockets", True]])
    finally:
        server.close()
    from server.preview import _ERR_MARKER

    assert proc.returncode == 0
    assert _decode_payload(proc.stdout) is None
    err = proc.stderr.decode()
    assert _ERR_MARKER in err and "HTTP 404" in err


# --- API ------------------------------------------------------------------


def _running_workspace_with_preview(client, frame=b"\xff\xd8\xffdata"):
    image_id = add_image(name="Desktop")
    resp = client.post("/api/workspaces", json={"name": "node", "image_id": image_id})
    ws_id = resp.json()["id"]
    set_workspace_status(ws_id, "running")
    db = SessionLocal()
    try:
        ws = db.get(Workspace, ws_id)
        ws.preview_jpg = frame
        from datetime import datetime, timezone

        ws.preview_at = datetime.now(timezone.utc)
        db.commit()
    finally:
        db.close()
    return ws_id


def test_preview_served_with_etag_and_private_caching(client):
    token, _ = setup_admin(client)
    ws_id = _running_workspace_with_preview(client)

    resp = client.get(f"/api/workspaces/{ws_id}/preview.jpg", headers=auth_header(token))
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "image/jpeg"
    assert resp.content == b"\xff\xd8\xffdata"
    # A screenshot of someone's desktop must never sit in a shared cache.
    assert "private" in resp.headers["cache-control"]
    etag = resp.headers["etag"]

    again = client.get(
        f"/api/workspaces/{ws_id}/preview.jpg",
        headers={**auth_header(token), "If-None-Match": etag},
    )
    assert again.status_code == 304


def test_preview_404_when_absent(client):
    token, _ = setup_admin(client)
    image_id = add_image(name="Desktop")
    ws_id = client.post(
        "/api/workspaces", json={"name": "node", "image_id": image_id}
    ).json()["id"]

    resp = client.get(f"/api/workspaces/{ws_id}/preview.jpg", headers=auth_header(token))
    assert resp.status_code == 404


def test_preview_is_not_readable_by_another_user(client):
    admin_token, _ = setup_admin(client)
    ws_id = _running_workspace_with_preview(client)
    create_user_via_admin(client, admin_token, "someone")
    other = login(client, "someone", "password123").json()["access_token"]

    # Matches the router's convention for a workspace you don't own (403, not 404).
    resp = client.get(f"/api/workspaces/{ws_id}/preview.jpg", headers=auth_header(other))
    assert resp.status_code == 403


def test_preview_requires_auth(client):
    setup_admin(client)
    ws_id = _running_workspace_with_preview(client)
    # Setup leaves a session cookie on the test client, and the endpoint accepts
    # cookie auth — drop it so this actually exercises the unauthenticated path.
    client.cookies.clear()
    assert client.get(f"/api/workspaces/{ws_id}/preview.jpg").status_code == 401


def test_refresh_is_passive_only(client, fake_docker_manager):
    """A refresh must never be allowed to start a stream: doing so makes Cove the
    primary client and evicts whoever is watching."""
    token, _ = setup_admin(client)
    ws_id = _running_workspace_with_preview(client)
    fake_docker_manager.capture_preview.return_value = b"\xff\xd8\xffnew"

    resp = client.post(
        f"/api/workspaces/{ws_id}/preview/refresh", headers=auth_header(token)
    )
    assert resp.status_code == 200
    assert resp.json()["captured"] is True
    fake_docker_manager.capture_preview.assert_called_once_with(ws_id, passive_only=True)


def test_refresh_rejects_a_stopped_workspace(client):
    token, _ = setup_admin(client)
    ws_id = _running_workspace_with_preview(client)
    set_workspace_status(ws_id, "stopped")

    resp = client.post(
        f"/api/workspaces/{ws_id}/preview/refresh", headers=auth_header(token)
    )
    assert resp.status_code == 409


def test_halt_clears_the_stored_frame(client):
    """A stopped workspace must not keep showing what was last on its screen."""
    from unittest.mock import MagicMock

    from server.docker_manager import DockerManager

    setup_admin(client)
    ws_id = _running_workspace_with_preview(client, frame=b"\xff\xd8\xffsecret")

    mgr = DockerManager.__new__(DockerManager)
    mgr._client = MagicMock()
    mgr._get_db = SessionLocal
    mgr.zone_id = 0
    mgr._cleanup_docker_sidecar = lambda *a, **k: None
    mgr._cleanup_tailscale_sidecar = lambda *a, **k: None
    mgr._cleanup_gluetun_sidecar = lambda *a, **k: None
    mgr._cleanup_ws_network = lambda *a, **k: None
    mgr._ws_network_name = lambda *a, **k: "net"

    mgr.stop_workspace(ws_id)

    db = SessionLocal()
    try:
        ws = db.get(Workspace, ws_id)
        assert ws.status == "stopped"
        assert ws.preview_jpg is None
        assert ws.preview_at is None
    finally:
        db.close()


def test_workspace_out_exposes_preview_at_but_not_the_frame(client):
    """The grid payload must stay small and must not leak frames to list calls."""
    token, _ = setup_admin(client)
    ws_id = _running_workspace_with_preview(client)

    body = client.get("/api/workspaces", headers=auth_header(token)).json()
    row = next(w for w in body if w["id"] == ws_id)
    assert row["preview_at"] is not None
    assert "preview_jpg" not in row
