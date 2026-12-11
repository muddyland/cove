import asyncio
import base64
import ipaddress
import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request, status
from fastapi.responses import Response
from sqlalchemy import select

from server import auto_launch, capabilities, stream_leases, workspace_limits, zone_access
from server.config import get_settings
from server.deps import CurrentUser, DbSession
from server.favicons import refresh_workspace_favicon
from server.icons import bake_watermarked_icon
from server.models import Workspace, WorkspaceImage, Zone
from server.net import client_ip
from server.preview import is_connectable
from server.proot import APP_NAME_RE as PROOT_APP_NAME_RE
from server.schemas import (
    ContainerLogsOut,
    DiskUsageOut,
    DockerPolicyOut,
    GpuPolicyOut,
    LanPolicyOut,
    PublicIpOut,
    RuntimePolicyOut,
    StreamAuthOut,
    StreamLeaseIn,
    StreamLeaseOut,
    StreamReadyOut,
    SysContainerOut,
    SysNetworkOut,
    SysResourcesOut,
    SysSidecarOut,
    SysStorageOut,
    SystemInfoOut,
    TailscaleStatusOut,
    WorkspaceClone,
    WorkspaceCreate,
    WorkspaceLimitsOut,
    WorkspaceMigrate,
    WorkspaceOut,
    WorkspaceStats,
    WorkspaceUpdate,
)
from server.security import create_stream_bootstrap_token
from server.vpn_profiles import (
    active_vpn_users,
    get_tailscale_profile,
    get_vpn_profile,
    tailscale_profile_ready,
    vpn_profile_ready,
)

router = APIRouter(prefix="/api/workspaces", tags=["workspaces"])


def _audit(db, action, *, detail=None, user=None, request=None):
    from server.main import record_audit

    ip = client_ip(request) if request is not None else None
    record_audit(db, action, detail=detail, user=user, ip=ip)


_EXIT_NODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.:\-]{0,252}$")


def _clean_exit_node(raw: str | None) -> str | None:
    """A Tailscale exit node is an IP or a MagicDNS name — nothing else.

    The value is formatted into ``--exit-node=<value>`` and joined into
    TS_EXTRA_ARGS, which the Tailscale image splits on whitespace onto
    ``tailscale up``: anything with a space would smuggle extra flags (``--ssh``,
    ``--advertise-routes``…) that hand the user the routing sidecar."""
    value = (raw or "").strip()
    if not value:
        return None
    if not _EXIT_NODE_RE.match(value):
        raise HTTPException(
            status_code=400,
            detail="Exit node must be an IP address or a Tailscale machine name",
        )
    return value


def _clean_dns(raw: str | None) -> str | None:
    """Validate + normalize a DNS server list to a space-separated IP string.

    Accepts space/comma separated IPv4/IPv6 addresses. Returns None when empty,
    raises 400 on any malformed entry. Capped at 6 servers (resolv.conf limit).
    """
    if not raw or not raw.strip():
        return None
    parts = [p for p in re.split(r"[,\s]+", raw.strip()) if p]
    cleaned: list[str] = []
    for p in parts:
        try:
            ip = ipaddress.ip_address(p)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Invalid DNS server: {p}")
        # Docker's embedded resolver forwards these from the HOST's netns, so a
        # private address here would let a workspace query LAN/Docker-internal
        # DNS servers the egress guard otherwise blocks.
        if not ip.is_global:
            raise HTTPException(
                status_code=400,
                detail=f"DNS server {p} is not a public resolver (private ranges are not allowed)",
            )
        s = str(ip)
        if s not in cleaned:
            cleaned.append(s)
    if len(cleaned) > 6:
        raise HTTPException(status_code=400, detail="At most 6 DNS servers allowed")
    return " ".join(cleaned) if cleaned else None


def _validate_target_url(url: str) -> None:
    """Reject anything that isn't a clean http(s) URL.

    Beyond scheme/host, reject whitespace and control characters: the URL is
    appended to the browser's command line (e.g. ``CHROME_CLI``), so a space
    would split it into extra argv tokens (``--proxy-server=…``,
    ``--disable-web-security``, …), silently undoing the kiosk lockdown.
    """
    if re.search(r"[\s\x00-\x1f\x7f]", url):
        raise HTTPException(status_code=400, detail="target_url must not contain whitespace")
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise HTTPException(status_code=400, detail="target_url must be a valid http/https URL")


# A browser workspace can open several URLs (one tab each). Capped to keep the
# command line + resource use sane.
_MAX_TARGET_URLS = 6


def _normalize_target_urls(raw: str, *, link: bool = False) -> str:
    """Split a (possibly multi-line) target_url into validated URLs and return the
    canonical newline-joined form. Each URL is validated individually, so the
    space-joined browser CLI can't be injected with extra args."""
    urls = [u for u in re.split(r"\s+", raw.strip()) if u]
    if not urls:
        return ""
    if link and len(urls) > 1:
        raise HTTPException(status_code=400, detail="Link workspaces support a single URL")
    if len(urls) > _MAX_TARGET_URLS:
        raise HTTPException(status_code=400, detail=f"At most {_MAX_TARGET_URLS} URLs are allowed")
    for u in urls:
        _validate_target_url(u)
    return "\n".join(urls)


# Package / proot-app names: alphanumerics plus a safe punctuation subset. This
# deliberately excludes every shell metacharacter and whitespace, so a token can
# never break out of the install command (the values flow into init-script env
# consumed by proot-apps / the universal-package-install mod).
_PKG_TOKEN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+:-]*$")


def _validate_package_list(raw: str, field: str) -> None:
    for tok in re.split(r"[,\s]+", raw.strip()):
        if tok and not _PKG_TOKEN_RE.match(tok):
            raise HTTPException(status_code=400, detail=f"Invalid {field} entry: {tok!r}")


def _validate_appimage_list(raw: str) -> None:
    for tok in re.split(r"[,\s]+", raw.strip()):
        if not tok:
            continue
        parsed = urlparse(tok)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise HTTPException(status_code=400, detail=f"Invalid AppImage URL: {tok!r}")


# Launch options that only mean something when the image has the capability
# (server.capabilities). An option the image lacks is dropped, not refused, the
# way target_url and sudo always were: create and clone store it off, an edit
# leaves the stored value alone. proot-apps and AppImages (``launchers``) are
# the exception and are refused (see _validate_app_fields).
_OPTION_CAPS: dict[str, tuple[str, ...]] = {
    "target_url": ("start_url",),
    # kiosk asks for "full-screen": the kiosk lock, or plain full-screen where
    # that's all the browser has (see docker_manager._build_browser_cli).
    "kiosk": ("kiosk", "fullscreen"),
    "kiosk_dark": ("dark",),
    # Keeping the menu means plain full-screen instead of the kiosk lock.
    "kiosk_menu": ("fullscreen",),
    # Meaningless on a browser/link workspace (no terminal to use them), and
    # sudo there only weakens the container's hardening.
    "allow_sudo": ("permissions",),
    "inject_ssh_key": ("permissions",),
    "pixelflux_wayland": ("wayland",),
    "gpu_accel": ("gpu",),
    "use_docker": ("docker",),
    "install_packages": ("packages",),
    "clear_browser_lock": ("browser_lock",),
    "shared_profile": ("shared_profile",),
}


def _option_supported(caps: dict[str, bool], field: str) -> bool:
    return any(caps[name] for name in _OPTION_CAPS[field])


def _supported_options(caps: dict[str, bool], values: dict) -> dict:
    """``values`` with every option the image can't honour switched off (False,
    or None for text), for create and clone."""
    out = dict(values)
    for field in _OPTION_CAPS:
        if field in out and not _option_supported(caps, field):
            out[field] = None if field in ("target_url", "install_packages") else False
    return out


def _validate_app_fields(caps: dict[str, bool], install_packages, proot_apps, appimages) -> None:
    """Validate the per-workspace package/app inputs (no-ops on None/empty).

    proot-apps and AppImages only add launchers to a desktop's menu, so they're
    refused for every image without the ``launchers`` capability: an app,
    browser or link image runs one program with no menu to launch them from,
    and they'd still download at every boot.
    """
    if not caps["launchers"] and ((proot_apps or "").strip() or (appimages or "").strip()):
        raise HTTPException(
            status_code=400,
            detail="proot-apps and AppImages are only available on desktop workspaces",
        )
    if install_packages:
        _validate_package_list(install_packages, "install_packages")
    if proot_apps:
        # proot-app names are lowercase catalog names; the boot script and the
        # Apps dialog accept nothing else.
        for tok in re.split(r"[,\s]+", proot_apps.strip()):
            if tok and not PROOT_APP_NAME_RE.match(tok):
                raise HTTPException(status_code=400, detail=f"Invalid proot_apps entry: {tok!r}")
    if appimages:
        _validate_appimage_list(appimages)


def _validate_routing(
    db,
    user_id: int,
    use_tailscale: bool,
    use_gluetun: bool,
    tailscale_profile_id: int | None = None,
    gluetun_profile_id: int | None = None,
) -> tuple[int | None, int | None]:
    """Validate the (mutually exclusive) VPN routing choice for a workspace and
    resolve which saved profile it uses. Returns (tailscale_profile_id,
    gluetun_profile_id); an omitted id picks the user's first profile."""
    if use_tailscale and use_gluetun:
        raise HTTPException(
            status_code=400, detail="Choose either Tailscale or Gluetun, not both"
        )
    ts_id = g_id = None
    if use_tailscale:
        ts = get_tailscale_profile(db, user_id, tailscale_profile_id)
        if ts is None:
            raise HTTPException(
                status_code=400,
                detail="Tailscale not configured (add a Tailscale profile in Preferences)"
                if tailscale_profile_id is None else "Tailscale profile not found",
            )
        problem = tailscale_profile_ready(ts)
        if problem:
            raise HTTPException(
                status_code=400, detail=f'Tailscale profile "{ts.name}" has {problem}'
            )
        ts_id = ts.id
    if use_gluetun:
        g = get_vpn_profile(db, user_id, gluetun_profile_id)
        if g is None:
            raise HTTPException(
                status_code=400,
                detail="Gluetun not configured (add a VPN profile in Preferences)"
                if gluetun_profile_id is None else "VPN profile not found",
            )
        problem = vpn_profile_ready(g)
        if problem:
            raise HTTPException(status_code=400, detail=f'VPN profile "{g.name}" has {problem}')
        g_id = g.id
    return ts_id, g_id


def _validate_auto_remove(auto_remove: bool, ephemeral: bool) -> None:
    """Reject ``--rm`` on a workspace that has data to lose.

    auto_remove deletes the record — and with it the storage — the moment the
    container stops. On an ephemeral workspace there is nothing to lose, which
    is the whole point. On a persistent one it would silently destroy a saved
    home on an ordinary Halt; deleting that is Purge's job, and Purge asks.
    """
    if auto_remove and not ephemeral:
        raise HTTPException(
            status_code=400,
            detail="“Discard when stopped” requires an ephemeral workspace — a persistent home would be lost on halt.",
        )


def _validate_docker(db, use_docker: bool, zone_id: int, user=None) -> None:
    """Reject Docker-in-Docker unless the admin master toggle is on, the user has
    been granted it, and the workspace's zone offers it.

    DinD runs a PRIVILEGED nested daemon that shares the workspace's netns —
    whoever holds it is root on the host. So it is gated twice: at the
    deployment level (the admin master toggle) AND per account (``docker_allowed``,
    admins implicitly). A remote zone must also be opted in, both by the admin
    (``Zone.docker_enabled``) and on the zone host itself (the agent refuses
    privileged creates unless COVE_AGENT_ALLOW_DIND is set there, which keeps
    its host-escape boundary intact by default).
    """
    from server import settings_store

    if not use_docker:
        return
    if not settings_store.get_workspace_docker(db):
        raise HTTPException(
            status_code=400,
            detail="Docker-in-Docker is disabled by the administrator",
        )
    if user is not None and not (user.is_admin or getattr(user, "docker_allowed", False)):
        raise HTTPException(
            status_code=403,
            detail="Docker-in-Docker has not been granted to your account (it runs a "
            "privileged daemon — ask an administrator).",
        )
    _validate_zone_docker(db, zone_id)


def _validate_zone_docker(db, zone_id: int) -> None:
    """The zone-level part of the DinD gate (master toggle already checked)."""
    from server import settings_store

    if not zone_id:
        return
    zone = db.get(Zone, zone_id)
    name = zone.name if zone else str(zone_id)
    if not settings_store.get_zone_docker(db, zone_id):
        raise HTTPException(
            status_code=400,
            detail=f"Docker-in-Docker is not enabled on zone '{name}'. An administrator "
            "can enable it in Administration → Zones → Settings.",
        )
    from server.routers.zones import refresh_agent_dind

    allowed = zone.agent_allows_docker
    if allowed is not True:
        allowed = refresh_agent_dind(db, zone)
    if allowed is False:
        raise HTTPException(
            status_code=400,
            detail=f"Zone '{name}' has Docker-in-Docker enabled, but its agent does not "
            "allow it yet. Re-run the zone's installer (Administration → Zones → "
            "Enroll) so the host opts in.",
        )


def _validate_gpu(gpu_accel: bool, pixelflux_wayland: bool) -> None:
    """GPU hardware (VAAPI) encode requires the Wayland stream. Reject the combo
    that would silently fall back to software encode — a stuttering stream that
    looks like a GPU failure — so the user gets a clear message up front."""
    if gpu_accel and not pixelflux_wayland:
        raise HTTPException(
            status_code=400,
            detail="GPU acceleration requires Wayland streaming (hardware encode "
            "needs it). Enable Wayland streaming, or turn off GPU acceleration.",
        )


def _validate_zone(db, zone_id: int) -> None:
    """Ensure the target zone exists and is enrolled (ready to run workspaces).

    zone_id 0 is the always-present local zone. Any other id must reference an
    enrolled remote zone, else the launch would fail with no reachable daemon.
    """
    zone = db.get(Zone, zone_id)
    if zone is None:
        raise HTTPException(status_code=404, detail="Zone not found")
    if zone.status != "enrolled":
        raise HTTPException(
            status_code=409, detail=f"Zone '{zone.name}' is not ready (status: {zone.status})"
        )


def _check_gluetun_single_connection(
    db, user_id: int, profile_id: int | None, exclude_ws_id: int | None = None
) -> None:
    """A VPN key / login typically allows only one simultaneous connection, so
    permit at most one active workspace per saved VPN profile. Separate
    profiles (e.g. two keys for the same provider) can be up at once."""
    g = get_vpn_profile(db, user_id, profile_id)
    if g is None:
        return
    busy = active_vpn_users(db, g, exclude_ws_id=exclude_ws_id)
    if busy:
        raise HTTPException(
            status_code=409,
            detail=f'VPN profile "{g.name}" is already connected in "{busy[0].name}". '
            "One connection per profile: stop that workspace first, or pick another "
            "VPN profile.",
        )


def _check_name_unique(db, user_id: int, name: str, *, exclude_ws_id: int | None = None) -> None:
    """Reject a name that collides with another of the user's workspaces once
    sanitized. The sanitized name is the on-disk storage key, so two workspaces
    reducing to the same key (e.g. "Brave" and "brave!") would silently share the
    same ``/config`` and corrupt each other."""
    from server.docker_manager import _sanitize

    key = _sanitize(name)
    others = db.scalars(select(Workspace).where(Workspace.user_id == user_id)).all()
    for other in others:
        if other.id == exclude_ws_id:
            continue
        if _sanitize(other.name) == key:
            raise HTTPException(
                status_code=409,
                detail=f"You already have a workspace named “{other.name}” — choose a distinct name.",
            )


def _transition(db, ws_id: int, from_states: tuple, to_state: str, *, clear_error: bool = False) -> bool:
    """Atomically move a workspace between lifecycle states. Returns False if the
    row was no longer in one of ``from_states`` (someone else transitioned it)."""
    from sqlalchemy import update

    values = {"status": to_state, "status_changed_at": datetime.now(timezone.utc)}
    if clear_error:
        values["error_message"] = None
    res = db.execute(
        update(Workspace)
        .where(Workspace.id == ws_id, Workspace.status.in_(from_states))
        .values(**values)
    )
    db.commit()
    return res.rowcount == 1


def _get_workspace_or_404(ws_id: int, user, db) -> Workspace:
    ws = db.get(Workspace, ws_id)
    if not ws:
        raise HTTPException(status_code=404, detail="Workspace not found")
    if not user.is_admin and ws.user_id != user.id:
        raise HTTPException(status_code=403, detail="Access denied")
    return ws


@router.get("/limits", response_model=WorkspaceLimitsOut)
def workspace_limits_status(user: CurrentUser, db: DbSession):
    """The caller's workspace caps and how much of them is used (0 = no limit),
    so the dashboard can say "2 of 3 running" before a start is refused."""
    max_total, max_running = workspace_limits.caps(db, user)
    total, running = workspace_limits.usage(db, user.id)
    return WorkspaceLimitsOut(max_workspaces=max_total, max_running=max_running, workspaces=total, running=running)


@router.get("", response_model=list[WorkspaceOut])
def list_workspaces(user: CurrentUser, db: DbSession):
    # The dashboard always shows only the caller's own workspaces — even for
    # admins. Admins manage everyone's sessions via /api/admin/sessions.
    q = select(Workspace).where(Workspace.user_id == user.id)
    workspaces = db.scalars(q.order_by(Workspace.created_at.desc())).all()
    return [WorkspaceOut.from_workspace(ws) for ws in workspaces]


@router.post("", response_model=WorkspaceOut, status_code=status.HTTP_201_CREATED)
def create_workspace(body: WorkspaceCreate, user: CurrentUser, db: DbSession, bg: BackgroundTasks, request: Request):
    ws = create_for(db, user, user, body, bg)
    _audit(db, "workspace.launch", detail=ws.public_id, user=user, request=request)
    return WorkspaceOut.from_workspace(ws)


def create_for(db, user, actor, body: WorkspaceCreate, bg: BackgroundTasks) -> Workspace:
    """Create and launch a workspace owned by ``user``. ``actor`` is who asked:
    the owner, or an admin creating it for them (Admin -> Users), which skips
    the account's caps like any admin action on someone else's workspaces.
    Everything else is checked as the owner: their zones, profiles and Docker
    grant. The caller writes the audit entry."""
    image = db.get(WorkspaceImage, body.image_id)
    if not image or not image.enabled:
        raise HTTPException(status_code=404, detail="Image not found or disabled")

    # What the image can do decides which options are kept (see _OPTION_CAPS).
    # A startup URL needs the start_url capability (a browser's url_env, or
    # the legacy "link" type); the URL format is validated when given.
    caps = capabilities.effective(image)
    opts = _supported_options(caps, body.model_dump(include=set(_OPTION_CAPS)))
    target_url = opts["target_url"]
    if target_url:
        target_url = _normalize_target_urls(target_url, link=image.image_type == "link") or None
    if image.image_type == "link" and not target_url:
        raise HTTPException(status_code=400, detail="target_url is required for link workspaces")

    _validate_app_fields(caps, opts["install_packages"], body.proot_apps, body.appimages)

    _validate_auto_remove(body.auto_remove, body.ephemeral)
    ts_profile_id, g_profile_id = _validate_routing(
        db, user.id, body.use_tailscale, body.use_gluetun,
        body.tailscale_profile_id, body.gluetun_profile_id,
    )
    if body.use_gluetun:
        _check_gluetun_single_connection(db, user.id, g_profile_id)
    # The zone limit first: the checks below name the zone or reveal its
    # settings, which a user limited away from it mustn't learn.
    zone_access.require_zone(db, user, body.zone_id, action="run workspaces")
    _validate_docker(db, opts["use_docker"], body.zone_id, user)
    _validate_gpu(opts["gpu_accel"], opts["pixelflux_wayland"])

    _validate_zone(db, body.zone_id)
    _check_name_unique(db, user.id, body.name)

    ws = Workspace(
        user_id=user.id,
        name=body.name,
        zone_id=body.zone_id,
        workspace_type=image.image_type,
        image_id=body.image_id,
        target_url=target_url,
        kiosk=opts["kiosk"],
        kiosk_dark=opts["kiosk_dark"],
        kiosk_menu=opts["kiosk_menu"],
        use_tailscale=body.use_tailscale,
        use_gluetun=body.use_gluetun,
        tailscale_profile_id=ts_profile_id,
        gluetun_profile_id=g_profile_id,
        ephemeral=body.ephemeral,
        auto_remove=body.auto_remove,
        lan_access=body.lan_access,
        ts_exit_node=_clean_exit_node(body.ts_exit_node),
        ts_accept_routes=body.ts_accept_routes,
        ts_accept_dns=body.ts_accept_dns,
        custom_dns=body.custom_dns,
        dns_servers=_clean_dns(body.dns_servers),
        install_packages=opts["install_packages"] or None,
        proot_apps=body.proot_apps or None,
        appimages=body.appimages or None,
        allow_sudo=opts["allow_sudo"],
        inject_ssh_key=opts["inject_ssh_key"],
        pixelflux_wayland=opts["pixelflux_wayland"],
        clear_browser_lock=opts["clear_browser_lock"],
        gpu_accel=opts["gpu_accel"],
        use_docker=opts["use_docker"],
        shared_profile=opts["shared_profile"],
        status="creating",
        status_changed_at=datetime.now(timezone.utc),
    )
    # Check and take the slot under the account's lock, so two launches racing
    # each other can't both get the last one.
    with workspace_limits.guard(user.id):
        workspace_limits.require_room_for_new(db, user, actor)
        db.add(ws)
        db.commit()
    db.refresh(ws)

    from server.docker_manager import get_docker_manager
    bg.add_task(get_docker_manager(ws.zone_id).launch_workspace, ws.id)
    if target_url:
        # Third-party fetch: kept off the launch path entirely, so a slow site
        # delays nothing. The card shows the browser logo until the icon lands.
        bg.add_task(refresh_workspace_favicon, ws.id)

    return ws


@router.get("/stats", response_model=dict[int, WorkspaceStats])
def workspace_stats(user: CurrentUser, db: DbSession):
    """Live CPU/memory for the caller's running workspaces, keyed by id.

    Only running workspaces are included; ids absent from the map have no
    current stats. Reads run concurrently so the call stays responsive even
    with several active containers (each Docker stats sample takes ~1s).
    """
    q = select(Workspace).where(
        Workspace.user_id == user.id, Workspace.status == "running"
    )
    running = [ws for ws in db.scalars(q).all() if ws.container_id]
    if not running:
        return {}

    from server.docker_manager import get_docker_manager

    ts_running = [ws for ws in running if ws.use_tailscale]

    raw: dict[int, dict] = {}
    ts_ips: dict[int, str] = {}
    workers = min(8, len(running) + len(ts_running))
    with ThreadPoolExecutor(max_workers=workers) as ex:
        # Each workspace's stats come from its own zone's daemon.
        stat_futs = {
            ex.submit(get_docker_manager(ws.zone_id).get_stats, ws.container_id): ws
            for ws in running
        }
        ip_futs = {
            ex.submit(get_docker_manager(ws.zone_id).get_tailscale_ip, ws.id): ws
            for ws in ts_running
        }
        for fut in as_completed(stat_futs):
            data = fut.result()
            if data:
                raw[stat_futs[fut].id] = data
        for fut in as_completed(ip_futs):
            ip = fut.result()
            if ip:
                ts_ips[ip_futs[fut].id] = ip

    results: dict[int, WorkspaceStats] = {
        ws_id: WorkspaceStats(**data, tailscale_ip=ts_ips.get(ws_id))
        for ws_id, data in raw.items()
    }
    return results


@router.post("/{ws_id}/clone", response_model=WorkspaceOut, status_code=status.HTTP_201_CREATED)
def clone_workspace(
    ws_id: int, body: WorkspaceClone, user: CurrentUser, db: DbSession,
    bg: BackgroundTasks, request: Request,
):
    """Clone a workspace, copying its full persistent home (/config).

    Useful for switching distros while keeping browser sessions, app config, etc.
    Optionally re-targets a different image. The source must be stopped so its
    files are at rest (avoids copying a half-written browser DB).
    """
    src = _get_workspace_or_404(ws_id, user, db)
    if src.status not in ("stopped", "error"):
        raise HTTPException(
            status_code=409, detail="Stop the workspace before cloning so its files are at rest"
        )

    name = (body.name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="name is required")

    from server.docker_manager import _sanitize
    if _sanitize(name) == _sanitize(src.name):
        raise HTTPException(status_code=400, detail="Choose a name that differs from the source")
    _check_name_unique(db, user.id, name)

    image = db.get(WorkspaceImage, body.image_id) if body.image_id else db.get(WorkspaceImage, src.image_id)
    if not image or not image.enabled:
        raise HTTPException(status_code=404, detail="Image not found or disabled")

    # Carry over only what the target image supports (see _OPTION_CAPS).
    caps = capabilities.effective(image)
    opts = _supported_options(caps, {f: getattr(src, f) for f in _OPTION_CAPS})
    target_url = opts["target_url"]
    if image.image_type == "link" and not target_url:
        raise HTTPException(status_code=400, detail="target_url is required for link workspaces")

    ts_profile_id, g_profile_id = _validate_routing(
        db, user.id, src.use_tailscale, src.use_gluetun,
        src.tailscale_profile_id, src.gluetun_profile_id,
    )
    if src.use_gluetun:
        _check_gluetun_single_connection(db, user.id, g_profile_id)
    zone_access.require_zone(db, user, src.zone_id, action="run workspaces")
    _validate_docker(db, opts["use_docker"], src.zone_id)

    clone = Workspace(
        user_id=user.id,
        name=name,
        zone_id=src.zone_id,
        workspace_type=image.image_type,
        image_id=image.id,
        target_url=target_url,
        # Same site as the source, so its icon carries over and the clone has one
        # from the first render. A clone onto a non-browser image drops the URL,
        # and with it the icon.
        favicon_png=src.favicon_png if target_url else None,
        favicon_origin=src.favicon_origin if target_url else None,
        favicon_at=src.favicon_at if target_url else None,
        kiosk=opts["kiosk"],
        kiosk_dark=opts["kiosk_dark"],
        kiosk_menu=opts["kiosk_menu"],
        use_tailscale=src.use_tailscale,
        use_gluetun=src.use_gluetun,
        tailscale_profile_id=ts_profile_id,
        gluetun_profile_id=g_profile_id,
        ephemeral=src.ephemeral,
        lan_access=src.lan_access,
        ts_exit_node=src.ts_exit_node,
        ts_accept_routes=src.ts_accept_routes,
        ts_accept_dns=src.ts_accept_dns,
        custom_dns=src.custom_dns,
        dns_servers=src.dns_servers,
        install_packages=opts["install_packages"],
        # Menu launchers mean nothing without a desktop menu (see
        # _validate_app_fields), so a clone onto such an image leaves them behind.
        proot_apps=src.proot_apps if caps["launchers"] else None,
        appimages=src.appimages if caps["launchers"] else None,
        allow_sudo=opts["allow_sudo"],
        inject_ssh_key=opts["inject_ssh_key"],
        pixelflux_wayland=opts["pixelflux_wayland"],
        clear_browser_lock=opts["clear_browser_lock"],
        gpu_accel=opts["gpu_accel"],
        use_docker=opts["use_docker"],
        status="creating",
        status_changed_at=datetime.now(timezone.utc),
    )
    with workspace_limits.guard(user.id):
        workspace_limits.require_room_for_new(db, user, user)
        db.add(clone)
        db.commit()
    db.refresh(clone)

    _audit(db, "workspace.clone", detail=f"{src.public_id}->{clone.public_id}", user=user, request=request)

    from server.docker_manager import get_docker_manager
    bg.add_task(get_docker_manager(clone.zone_id).clone_and_launch, src.id, clone.id)
    if target_url:
        # No-ops when the copied icon is already the right site's; picks one up
        # when the source never got one (e.g. the site was down at launch).
        bg.add_task(refresh_workspace_favicon, clone.id)

    return WorkspaceOut.from_workspace(clone)


@router.post("/{ws_id}/migrate", response_model=WorkspaceOut)
def migrate_workspace(
    ws_id: int, body: WorkspaceMigrate, user: CurrentUser, db: DbSession,
    bg: BackgroundTasks, request: Request,
):
    """Move a stopped workspace to another zone, copying its persistent home.

    The source must be stopped so its files are at rest. The workspace's /config
    is copied to the destination zone, the zone pin flips, and the source copy is
    removed (copy-then-delete). It is left stopped on the destination.
    """
    ws = _get_workspace_or_404(ws_id, user, db)
    target = body.target_zone_id
    if target == ws.zone_id:
        raise HTTPException(status_code=400, detail="Workspace is already on that zone")
    if ws.ephemeral:
        raise HTTPException(status_code=400, detail="Ephemeral workspaces have no storage to migrate")
    if ws.status not in ("stopped", "error"):
        raise HTTPException(
            status_code=409, detail="Stop the workspace before migrating so its files are at rest"
        )
    zone_access.require_zone(db, ws.user, target, action="move workspaces")
    _validate_zone(db, target)
    if ws.use_docker and ws.capabilities["docker"]:
        # A DinD workspace would arrive somewhere its nested daemon can't start,
        # and with the Docker toggle hidden from its edit form.
        try:
            _validate_zone_docker(db, target)
        except HTTPException as exc:
            raise HTTPException(
                status_code=exc.status_code,
                detail=f"{exc.detail} Or turn off Docker-in-Docker for this workspace "
                "before migrating it.",
            ) from exc

    src = ws.zone_id
    ws.status = "migrating"
    ws.status_changed_at = datetime.now(timezone.utc)
    ws.error_message = None
    db.commit()
    db.refresh(ws)

    _audit(
        db, "workspace.migrate", detail=f"{ws.public_id}:{src}->{target}", user=user, request=request
    )

    from server.migration import run_migration
    bg.add_task(run_migration, ws.id, src, target)

    return WorkspaceOut.from_workspace(ws)


@router.get("/lan-policy", response_model=LanPolicyOut)
def lan_policy(user: CurrentUser, db: DbSession):
    """Direct-LAN egress policy for the workspace modals.

    Lets the SPA show/hide the per-workspace "Allow direct LAN access" checkbox
    and the ranges it grants. ``enabled`` is the admin master toggle; ``subnets``
    are the admin-configured CIDRs a workspace may reach over the raw bridge.
    """
    from server import settings_store

    return LanPolicyOut(
        enabled=settings_store.get_workspace_lan_access(db),
        subnets=settings_store.get_workspace_lan_subnets(db),
    )


@router.get("/gpu-policy", response_model=GpuPolicyOut)
def gpu_policy(user: CurrentUser, db: DbSession, zone_id: int = 0):
    """GPU acceleration policy for the workspace modals, for one zone.

    Lets the SPA show/hide the per-workspace "GPU acceleration" checkbox.
    ``enabled`` is the admin master toggle, or a remote zone's own override;
    when off, opting a workspace in has no effect (and a non-GPU host never gets
    a failing device mount).
    """
    from server import settings_store

    if not zone_access.may_use(db, user, zone_id):
        return GpuPolicyOut(enabled=False)  # nothing to learn about a forbidden zone
    return GpuPolicyOut(enabled=settings_store.get_zone_gpu_accel(db, zone_id))


@router.get("/runtime-policy", response_model=RuntimePolicyOut)
def runtime_policy(user: CurrentUser, db: DbSession):
    """The admin max-runtime limit, so cards can show when a running workspace
    will be auto-halted (counted from WorkspaceOut.started_at or, if later,
    runtime_extended_at). 0 = no limit."""
    from server import settings_store

    return RuntimePolicyOut(max_hours=settings_store.get_workspace_max_runtime_hours(db))


@router.post("/{ws_id}/extend", response_model=WorkspaceOut)
def extend_workspace(ws_id: int, user: CurrentUser, db: DbSession, request: Request):
    """Restart the max-runtime clock of a running workspace from now, pushing
    its auto-halt back by a full window."""
    ws = _get_workspace_or_404(ws_id, user, db)
    if ws.status != "running":
        raise HTTPException(status_code=400, detail="Only a running workspace can be extended")
    ws.runtime_extended_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(ws)
    _audit(db, "workspace.extend", detail=ws.public_id, user=user, request=request)
    return WorkspaceOut.from_workspace(ws)


@router.get("/docker-policy", response_model=DockerPolicyOut)
def docker_policy(user: CurrentUser, db: DbSession, zone_id: int = 0):
    """Docker-in-Docker policy for the workspace modals, for one zone.

    Lets the SPA show/hide the per-workspace "Docker (dev)" checkbox. ``enabled``
    is the admin master toggle, and on a remote zone also that zone's opt-in;
    when off, opting a workspace in is rejected (the feature runs a privileged
    nested daemon, so it is deployment-gated).
    """
    from server import settings_store

    if not zone_access.may_use(db, user, zone_id):
        return DockerPolicyOut(enabled=False)
    return DockerPolicyOut(enabled=settings_store.get_zone_docker(db, zone_id))


# In-memory cache of fetched project logos (url -> (bytes, content_type)). Logos
# are small, immutable, and shared across users, so a process-lifetime cache is
# plenty — it just spares the upstream CDN a fetch per manifest request.
_LOGO_CACHE: dict[str, "tuple[bytes, str] | None"] = {}
_LOGO_MAX_BYTES = 512 * 1024


async def _fetch_logo(url: str) -> "tuple[bytes, str] | None":
    """Fetch a project logo, returning (bytes, content_type) or None. Cached."""
    if url in _LOGO_CACHE:
        return _LOGO_CACHE[url]
    result: "tuple[bytes, str] | None" = None
    try:
        async with httpx.AsyncClient(timeout=8.0, follow_redirects=True) as client:
            r = await client.get(url)
        ctype = (r.headers.get("content-type") or "").split(";")[0].strip()
        if r.status_code == 200 and r.content and ctype.startswith("image/"):
            if len(r.content) <= _LOGO_MAX_BYTES:
                result = (r.content, ctype or "image/png")
    except (httpx.HTTPError, ValueError):
        result = None
    if len(_LOGO_CACHE) < 256:
        _LOGO_CACHE[url] = result
    return result


def _png_size(data: bytes) -> "str | None":
    """Pixel size of a PNG ("WxH") read straight from the IHDR header, or None.

    Lets the manifest declare the logo's real dimensions (Chrome's installability
    check verifies icon size) without pulling in an image library.
    """
    if len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
        w = int.from_bytes(data[16:20], "big")
        h = int.from_bytes(data[20:24], "big")
        if w and h:
            return f"{w}x{h}"
    return None


@router.get("/{ws_id}/manifest.webmanifest")
async def workspace_manifest(ws_id: int, user: CurrentUser, db: DbSession):
    """A per-workspace PWA manifest so each workspace installs as its own app.

    Name = the workspace name, icon = the site's favicon for a browser workspace
    pinned to one site, else the image's project logo, start_url = this
    workspace's stream. Installing from the workspace page (the SPA swaps in this
    manifest) yields a home-screen app that launches straight into the node and
    looks like the app it runs (e.g. a "Brave" icon that opens the Brave node, or
    the site's own icon for a node that only ever opens that site).
    """
    ws = _get_workspace_or_404(ws_id, user, db)
    name = ws.name or "Workspace"

    icons: list[dict] = []
    img = ws.image
    site_icon = None
    if ws.favicon_png:
        # Watermarked and fitted to 512 by the same baker the catalog images use:
        # a favicon is stored at its native size (often 32-180px), which is under
        # the 144px Chrome wants before it will offer to install at all.
        site_icon = await asyncio.to_thread(bake_watermarked_icon, ws.favicon_png)
    if site_icon:
        b64 = base64.b64encode(site_icon).decode("ascii")
        icons.append(
            {"src": f"data:image/png;base64,{b64}", "sizes": "512x512", "type": "image/png", "purpose": "any"}
        )
    elif img and img.icon_png:
        # Primary: the baked icon — the project logo with a Cove watermark,
        # composited at catalog-sync time (server.icons). A real raster PNG, so
        # it installs everywhere.
        b64 = base64.b64encode(img.icon_png).decode("ascii")
        icons.append(
            {"src": f"data:image/png;base64,{b64}", "sizes": "512x512", "type": "image/png", "purpose": "any"}
        )
    else:
        # Not baked yet (e.g. sync hasn't run, or a logo Pillow couldn't decode).
        # Fall back to the plain logo, then to the bundled Cove icon.
        logo = await _fetch_logo(img.logo_url) if img and img.logo_url else None
        if logo:
            data, ctype = logo
            b64 = base64.b64encode(data).decode("ascii")
            sizes = (_png_size(data) if ctype == "image/png" else None) or "any"
            icons.append(
                {"src": f"data:{ctype};base64,{b64}", "sizes": sizes, "type": ctype, "purpose": "any"}
            )
        else:
            icons.append({"src": "/pwa-192x192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"})
            icons.append({"src": "/pwa-512x512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"})
            icons.append(
                {"src": "/pwa-maskable-512x512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"}
            )

    manifest = {
        "id": f"/workspace/{ws.id}",
        "name": name,
        "short_name": name[:12],
        "description": f"{ws.image.name if ws.image else 'Workspace'} on Cove",
        "start_url": f"/workspace/{ws.id}",
        # Scope this workspace's own subtree (not "/") so it doesn't overlap the
        # dashboard app (/app) or other workspace apps — overlapping scopes stop
        # the browser from installing more than one PWA per origin.
        "scope": f"/workspace/{ws.id}",
        "display": "standalone",
        "orientation": "any",
        "theme_color": "#06060f",
        "background_color": "#06060f",
        "icons": icons,
    }
    # no-store: the manifest is per-workspace and cheap to regenerate; this avoids
    # a stale name/icon sticking after a rename.
    return Response(
        content=json.dumps(manifest),
        media_type="application/manifest+json",
        headers={"Cache-Control": "no-store"},
    )


@router.get("/{ws_id}", response_model=WorkspaceOut)
def get_workspace(ws_id: int, user: CurrentUser, db: DbSession):
    ws = _get_workspace_or_404(ws_id, user, db)
    return WorkspaceOut.from_workspace(ws)


@router.get("/{ws_id}/tailscale-status", response_model=TailscaleStatusOut)
def tailscale_status(ws_id: int, user: CurrentUser, db: DbSession):
    """On-demand ``tailscale status`` from the workspace's Tailscale sidecar."""
    ws = _get_workspace_or_404(ws_id, user, db)
    if not ws.use_tailscale:
        raise HTTPException(status_code=400, detail="Workspace is not using Tailscale")
    from server.docker_manager import get_docker_manager

    out = get_docker_manager(ws.zone_id).tailscale_status(ws.id)
    return TailscaleStatusOut(available=out is not None, output=out or "")


# ── System info (stream page) ───────────────────────────────────────────────────

def _vpn_servers(g) -> "str | None":
    if g.mode != "provider":
        return g.config_filename
    where = [x for x in (g.server_countries, g.server_cities, g.server_hostnames) if x]
    return " / ".join(where) if where else "any server"


@router.get("/{ws_id}/info", response_model=SystemInfoOut)
def workspace_info(ws_id: int, user: CurrentUser, db: DbSession):
    """Everything the stream page's System info dialog shows in one call:
    uptime and auto-stop, the container and the limits it really runs with,
    live resource totals, the network route with its profile and sidecar
    state, and storage. Docker reads are best-effort; a stopped workspace
    returns the configuration part with the live parts empty."""
    from server import settings_store
    from server.docker_manager import get_docker_manager, runtime_anchor, uses_shared_profile, workspace_home_path
    from server.vpn_profiles import PROVIDERS

    ws = _get_workspace_or_404(ws_id, user, db)
    caps = ws.capabilities
    dm = get_docker_manager(ws.zone_id)
    rt = dm.runtime_info(ws) if ws.status == "running" else {}

    mode = "gluetun" if ws.use_gluetun else "tailscale" if ws.use_tailscale else "direct"
    net = SysNetworkOut(mode=mode, profile_name=None)
    if ws.use_gluetun:
        g = get_vpn_profile(db, ws.user_id, ws.gluetun_profile_id)
        if g is not None:
            net.profile_name = g.name
            net.vpn_provider = (
                PROVIDERS.get(g.provider or "", {}).get("label") if g.mode == "provider" else "Config file"
            )
            net.vpn_type = "WireGuard" if g.vpn_type == "wireguard" else "OpenVPN"
            net.vpn_servers = _vpn_servers(g)
    elif ws.use_tailscale:
        t = get_tailscale_profile(db, ws.user_id, ws.tailscale_profile_id)
        if t is not None:
            net.profile_name = t.name
            net.login_server = t.login_server
        net.tailscale_hostname = f"cove-{ws.id}"
        net.exit_node = ws.ts_exit_node
        net.accept_routes = ws.ts_accept_routes
        net.accept_dns = ws.ts_accept_dns
        if ws.status == "running":
            net.tailscale_ip = dm.get_tailscale_ip(ws.id)
    else:
        net.bridge_ip = rt.get("bridge_ip")
        if ws.custom_dns:
            net.custom_dns = ws.dns_servers or "1.1.1.1 9.9.9.9"
    if ws.lan_access and settings_store.get_workspace_lan_access(db):
        net.lan_access = True
        net.lan_subnets = settings_store.get_workspace_lan_subnets(db)
    if rt.get("sidecar"):
        net.sidecar = SysSidecarOut(**rt["sidecar"])

    resources = None
    if rt.get("stats") or rt.get("detail"):
        resources = SysResourcesOut(**(rt.get("stats") or {}), **(rt.get("detail") or {}))

    auto_stop_at = None
    max_h = settings_store.get_workspace_max_runtime_hours(db)
    anchor = runtime_anchor(ws) if ws.status == "running" else None
    if max_h and anchor:
        from datetime import timedelta

        auto_stop_at = anchor + timedelta(hours=max_h)

    started = ws.started_at
    if started is not None and started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)
    return SystemInfoOut(
        status=ws.status,
        zone_name=ws.zone.name if ws.zone else None,
        image_name=ws.image.name if ws.image else "",
        image_ref=ws.image.docker_image if ws.image else None,
        started_at=started if ws.status == "running" else None,
        auto_stop_at=auto_stop_at,
        container=SysContainerOut(**rt["container"]) if rt.get("container") else None,
        resources=resources,
        network=net,
        storage=SysStorageOut(
            kind="ephemeral" if ws.ephemeral else "shared" if uses_shared_profile(ws) else "persistent",
            measurable=workspace_home_path(ws) is not None,
        ),
        # As the launch applies them: an option the image lacks is off.
        features={
            "gpu_accel": bool(ws.gpu_accel and caps["gpu"] and settings_store.get_workspace_gpu_accel(db)),
            "docker": bool(ws.use_docker and caps["docker"] and settings_store.get_workspace_docker(db)),
            "sudo": bool(ws.allow_sudo and caps["permissions"]),
            "ssh_key": bool(ws.inject_ssh_key and caps["permissions"]),
            "wayland": bool(ws.pixelflux_wayland and caps["wayland"]),
            "kiosk": bool(ws.kiosk),
        },
    )


@router.get("/{ws_id}/disk-usage", response_model=DiskUsageOut)
def workspace_disk_usage(ws_id: int, user: CurrentUser, db: DbSession):
    """Size of the workspace's persistent home. Counting stops after a few
    seconds (``partial``), since a browser profile can be huge in file count.
    404 when there's nothing to measure here (ephemeral, or a remote zone)."""
    from server.docker_manager import measure_dir, workspace_home_path

    ws = _get_workspace_or_404(ws_id, user, db)
    path = workspace_home_path(ws)
    if path is None:
        raise HTTPException(status_code=404, detail="No persistent home to measure on this server")
    if not path.exists():
        return DiskUsageOut(bytes=0, files=0, partial=False)
    return DiskUsageOut(**measure_dir(path))


# Per-workspace cache: the check calls a third party from inside the workspace,
# so repeated clicks shouldn't each fire one.
_PUBLIC_IP_CACHE: dict[int, tuple[float, dict]] = {}
_PUBLIC_IP_TTL = 30.0


@router.post("/{ws_id}/public-ip", response_model=PublicIpOut)
def workspace_public_ip(ws_id: int, user: CurrentUser, db: DbSession):
    """Where this workspace's traffic comes out, asked from inside the
    workspace (via ipinfo.io), so it shows what the VPN / exit node / direct
    route really does. Only on request; cached for 30 s."""
    import time as _time

    ws = _get_workspace_or_404(ws_id, user, db)
    if ws.status != "running":
        raise HTTPException(status_code=409, detail="Workspace is not running")
    hit = _PUBLIC_IP_CACHE.get(ws.id)
    if hit and _time.monotonic() - hit[0] < _PUBLIC_IP_TTL:
        return PublicIpOut(**hit[1])
    from server.docker_manager import get_docker_manager

    data = get_docker_manager(ws.zone_id).public_ip(ws)
    if not data:
        raise HTTPException(
            status_code=502,
            detail="Couldn't reach ipinfo.io from inside the workspace (no route out, or no curl/wget in the image)",
        )
    _PUBLIC_IP_CACHE[ws.id] = (_time.monotonic(), data)
    return PublicIpOut(**data)


@router.get("/{ws_id}/preview.jpg")
def workspace_preview(ws_id: int, user: CurrentUser, db: DbSession, request: Request):
    """The stored still frame of this workspace's screen.

    404 when there is none — a workspace that is stopped (previews are dropped on
    halt), still coming up, or running an image whose stream we can't capture.
    The card falls back to the project logo in every one of those cases.

    ``private`` caching only: this is a picture of someone's desktop and must
    never be held by a shared proxy. The ETag lets the browser skip re-downloading
    a frame it already has, which matters because the whole grid requests these
    at once.
    """
    ws = _get_workspace_or_404(ws_id, user, db)
    if not ws.preview_jpg:
        raise HTTPException(status_code=404, detail="No preview available")

    stamp = ws.preview_at.isoformat() if ws.preview_at else "0"
    etag = f'W/"ws{ws.id}-{stamp}"'
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers={"ETag": etag, "Cache-Control": "private, no-cache"})
    return Response(
        content=ws.preview_jpg,
        media_type="image/jpeg",
        headers={"ETag": etag, "Cache-Control": "private, no-cache"},
    )


@router.get("/{ws_id}/favicon.png")
def workspace_favicon(ws_id: int, user: CurrentUser, db: DbSession, request: Request):
    """The favicon of the site this workspace opens (see server.favicons).

    404 whenever there isn't one — not a browser workspace, several sites open,
    or nothing decodable at the site — and the UI falls back to the browser
    image's logo, so a 404 here is an ordinary outcome rather than a fault.

    ``private`` caching: which site someone runs a workspace on is theirs to
    know, so a shared proxy must not hold this. The ETag still spares the grid a
    re-download per card on every poll.
    """
    ws = _get_workspace_or_404(ws_id, user, db)
    if not ws.favicon_png:
        raise HTTPException(status_code=404, detail="No favicon available")

    stamp = ws.favicon_at.isoformat() if ws.favicon_at else "0"
    etag = f'W/"fav{ws.id}-{stamp}"'
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers={"ETag": etag, "Cache-Control": "private, no-cache"})
    return Response(
        content=ws.favicon_png,
        media_type="image/png",
        headers={"ETag": etag, "Cache-Control": "private, no-cache"},
    )


@router.post("/{ws_id}/preview/refresh")
def refresh_workspace_preview(ws_id: int, user: CurrentUser, db: DbSession):
    """Re-take the preview from whatever the stream is already broadcasting.

    Passive only, deliberately. Asking Selkies to *start* a stream means becoming
    its primary client, which evicts whoever is currently watching — and someone
    watching is precisely when a refresh is most likely to be requested. So if
    nothing is streaming this returns the existing frame unchanged rather than
    risking a live session.
    """
    ws = _get_workspace_or_404(ws_id, user, db)
    if ws.status != "running":
        raise HTTPException(status_code=409, detail="Workspace is not running")
    from server.docker_manager import get_docker_manager

    frame = get_docker_manager(ws.zone_id).capture_preview(ws.id, passive_only=True)
    db.refresh(ws)
    return {"captured": frame is not None, "preview_at": ws.preview_at}


_LOG_SOURCES = {"desktop", "tailscale", "gluetun"}


@router.get("/{ws_id}/logs", response_model=ContainerLogsOut)
def container_logs(
    ws_id: int,
    user: CurrentUser,
    db: DbSession,
    source: str = "desktop",
    tail: int = 200,
):
    """On-demand container logs for the desktop, VPN (gluetun), or Tailscale sidecar."""
    ws = _get_workspace_or_404(ws_id, user, db)
    if source not in _LOG_SOURCES:
        raise HTTPException(status_code=400, detail="Unknown log source")
    if source == "tailscale" and not ws.use_tailscale:
        raise HTTPException(status_code=400, detail="Workspace is not using Tailscale")
    if source == "gluetun" and not ws.use_gluetun:
        raise HTTPException(status_code=400, detail="Workspace is not using a VPN")
    tail = max(1, min(tail, 2000))
    from server.docker_manager import get_docker_manager

    out = get_docker_manager(ws.zone_id).container_logs(ws, source, tail)
    return ContainerLogsOut(source=source, available=out is not None, output=out or "")


@router.post("/{ws_id}/stream-auth", response_model=StreamAuthOut)
def stream_auth(
    ws_id: int, request: Request, user: CurrentUser, db: DbSession, accept_foreign: bool = False
):
    """Mint the iframe URL the SPA uses to open a workspace stream.

    Subdomain mode: returns ``//{host}/?__cove_t=<token>`` where the one-time
    token bootstraps a per-workspace, host-only stream cookie (so the SPA's
    session cookie is never sent to the workspace origin). Subpath mode: returns
    the plain same-origin path (the session cookie authorizes it directly).

    Subpath mode, someone else's workspace (an admin): the stream would run on
    the app origin with the admin's session, so ForwardAuth refuses it until the
    admin confirms. Without ``accept_foreign`` the answer only says consent is
    required; with it, the consent is recorded (and audited) for the
    workspace's current container.
    """
    ws = _get_workspace_or_404(ws_id, user, db)
    if ws.status != "running":
        raise HTTPException(status_code=409, detail="Workspace is not running")

    settings = get_settings()
    if not settings.workspace_domain:
        url = f"/workspace/{ws.public_id}/"
        if ws.user_id != user.id:
            if not accept_foreign:
                return StreamAuthOut(url=url, consent_required=True)
            from server import stream_consent

            stream_consent.grant(user.id, ws.public_id, ws.container_id)
            _audit(db, "stream.foreign_open", detail=ws.public_id, user=user, request=request)
        return StreamAuthOut(url=url)

    # One-time, short-lived bootstrap token for the URL — swapped for a fresh
    # stream cookie by ForwardAuth on first hit, then dead.
    from server import thin_clients
    from server.routers.auth import _token_payload

    # From a thin client, the stream is part of that device session: it ends
    # when the device is signed out or its session cap passes.
    claims = thin_clients.device_claims(db, _token_payload(request))
    token = create_stream_bootstrap_token(user.id, ws.public_id, **claims)
    host = settings.workspace_host(ws.public_id)
    return StreamAuthOut(url=f"//{host}/?__cove_t={token}")


_VIEWER_ID = Query(..., min_length=8, max_length=64, pattern=r"^[A-Za-z0-9-]+$")


def _viewer(request: Request, db) -> tuple[str, str | None]:
    """Where a stream page is: ``(label, thin client public id)``. A thin client
    is labelled by its name, anything else by its browser."""
    from server import thin_clients

    client = thin_clients.client_from_bind_cookie(db, request.cookies.get(thin_clients.BIND_COOKIE))
    if client is not None:
        return f"{client.name} (thin client)", client.public_id
    return stream_leases.describe_browser(request.headers.get("user-agent", "")), None


@router.post("/{ws_id}/stream-lease", response_model=StreamLeaseOut)
def claim_stream_lease(ws_id: int, body: StreamLeaseIn, request: Request, user: CurrentUser, db: DbSession):
    """This page's stream just loaded, so it holds the workspace now. Any other
    page that held it learns so on its next check and explains the disconnect."""
    ws = _get_workspace_or_404(ws_id, user, db)
    lease = stream_leases.claim(ws.id, body.viewer_id, *_viewer(request, db))
    return StreamLeaseOut(holder=True, label=lease.label, since=lease.since)


@router.get("/{ws_id}/stream-lease", response_model=StreamLeaseOut)
def check_stream_lease(
    ws_id: int, request: Request, user: CurrentUser, db: DbSession, viewer_id: str = _VIEWER_ID,
    peek: bool = False,
):
    """Polled by an open stream page: does it still hold the workspace?

    With ``peek``, asked before the page opens its stream: ``holder`` is false
    only when another live page holds it (and says where), and nothing is
    claimed, so the page can warn that opening it takes it over."""
    ws = _get_workspace_or_404(ws_id, user, db)
    if peek:
        other = stream_leases.held_elsewhere(ws.id, viewer_id)
        if other is None:
            return StreamLeaseOut(holder=True)
        return StreamLeaseOut(holder=False, label=other.label, since=other.since)
    holder, lease = stream_leases.check(ws.id, viewer_id, *_viewer(request, db))
    return StreamLeaseOut(holder=holder, label=lease.label if lease else None, since=lease.since if lease else None)


@router.delete("/{ws_id}/stream-lease", status_code=status.HTTP_204_NO_CONTENT)
def release_stream_lease(ws_id: int, user: CurrentUser, db: DbSession, viewer_id: str = _VIEWER_ID):
    """The holding page closed."""
    ws = _get_workspace_or_404(ws_id, user, db)
    stream_leases.release(ws.id, viewer_id)


@router.get("/{ws_id}/stream-ready", response_model=StreamReadyOut)
async def stream_ready(ws_id: int, user: CurrentUser, db: DbSession):
    """Report whether Traefik can already route to this workspace's stream.

    After a workspace flips to ``running`` there is a window before Traefik has a
    router for it — effectively instant for local workspaces (Docker provider),
    up to one HTTP-provider poll for remote-zone ones. During that window the
    stream URL returns Traefik's bare 404 (nothing matched, so the ``cove-errors``
    502-504 page can't apply). The SPA polls this so it only loads the iframe once
    the route is live, instead of showing the user a raw 404.

    We probe Traefik itself with the workspace's routing key. A **404** means no
    router matches yet; anything else (401 from ForwardAuth, 200, 502, …) means the
    workspace route exists. In subpath mode an un-published route doesn't 404 — it
    falls through to the control-plane catch-all (``PathPrefix('/')``), whose
    responses carry ``X-Cove``, so that header also counts as not-ready. The
    container is confirmed answering before ``running``; until its stream has also
    produced a first frame (see ``is_connectable``) this reports not-ready, since
    a client that connects before Selkies renders never recovers without a reload.
    """
    ws = _get_workspace_or_404(ws_id, user, db)
    if not is_connectable(ws):
        return StreamReadyOut(ready=False)

    settings = get_settings()
    traefik = settings.traefik_container
    if settings.workspace_domain:
        # Subdomain mode ships with an HTTP->HTTPS redirect on :80, which would
        # answer every request (masking the 404), so probe the TLS entrypoint and
        # route by Host header. The cert is Traefik's default here (SNI is the
        # container name, not the workspace host) — verification is irrelevant to
        # the routing check, so skip it.
        url = f"https://{traefik}/"
        headers = {"host": settings.workspace_host(ws.public_id)}
        verify = False
    else:
        url = f"http://{traefik}/workspace/{ws.public_id}/"
        headers = {}
        verify = True

    try:
        async with httpx.AsyncClient(
            timeout=4.0, verify=verify, follow_redirects=False
        ) as client:
            r = await client.get(url, headers=headers)
        ready = r.status_code != 404 and "x-cove" not in r.headers
        return StreamReadyOut(ready=ready)
    except httpx.HTTPError:
        # Traefik unreachable / probe timed out — treat as not-ready; the SPA
        # keeps polling.
        return StreamReadyOut(ready=False)


@router.patch("/{ws_id}", response_model=WorkspaceOut)
def update_workspace(
    ws_id: int, body: WorkspaceUpdate, user: CurrentUser, db: DbSession,
    bg: BackgroundTasks, request: Request,
):
    ws = _get_workspace_or_404(ws_id, user, db)
    # Config changes only take effect on the next launch, and applying them to a
    # live container leaves it inconsistent with its record — e.g. enabling
    # Tailscale on a running node has no sidecar/network, so the status monitor
    # then flags a missing sidecar and flips it to "error". Require the workspace
    # to be at rest so the edit and the container can't diverge.
    if ws.status not in ("stopped", "error"):
        raise HTTPException(
            status_code=409,
            detail="Stop the workspace before editing — changes apply on the next start.",
        )
    data = body.model_dump(exclude_unset=True)

    if data.get("name") and data["name"].strip():
        _check_name_unique(db, ws.user_id, data["name"], exclude_ws_id=ws.id)

    # An option the image can't honour is left as it is (see _OPTION_CAPS);
    # launchers are refused, as on create.
    caps = ws.capabilities
    for field in _OPTION_CAPS:
        if field in data and not _option_supported(caps, field):
            data.pop(field)
    if data.get("target_url"):
        data["target_url"] = _normalize_target_urls(
            data["target_url"], link=ws.workspace_type == "link"
        )
    _validate_app_fields(
        caps, data.get("install_packages"), data.get("proot_apps"), data.get("appimages")
    )
    # Validate the effective routing choice (incoming value, else current) and
    # pin the profile it resolves to. Turning routing off keeps the last
    # profile id so switching back on picks the same one; the API never
    # reports a profile as "in use" by a workspace with routing off.
    ts_profile_id, g_profile_id = _validate_routing(
        db,
        ws.user_id,
        data.get("use_tailscale", ws.use_tailscale),
        data.get("use_gluetun", ws.use_gluetun),
        data.get("tailscale_profile_id", ws.tailscale_profile_id),
        data.get("gluetun_profile_id", ws.gluetun_profile_id),
    )
    if ts_profile_id is not None:
        data["tailscale_profile_id"] = ts_profile_id
    else:
        data.pop("tailscale_profile_id", None)
    if g_profile_id is not None:
        data["gluetun_profile_id"] = g_profile_id
    else:
        data.pop("gluetun_profile_id", None)
    _validate_auto_remove(
        data.get("auto_remove", ws.auto_remove), data.get("ephemeral", ws.ephemeral)
    )
    # Gate DinD only when this edit switches it on. A workspace that already has
    # it (e.g. one migrated to a zone without DinD before migration checked)
    # must stay editable — including to turn it off.
    if data.get("use_docker") and not ws.use_docker:
        _validate_docker(db, True, ws.zone_id, user)
    # The combination as a launch applies it: an option the image lacks is off.
    _validate_gpu(
        data.get("gpu_accel", ws.gpu_accel) and caps["gpu"],
        data.get("pixelflux_wayland", ws.pixelflux_wayland) and caps["wayland"],
    )

    nullable_text = {"target_url", "ts_exit_node", "install_packages", "proot_apps", "appimages", "dns_servers"}
    prev_url = ws.target_url
    for key, value in data.items():
        if key == "name" and not (value or "").strip():
            continue  # never blank the name
        if key == "dns_servers":
            value = _clean_dns(value)
        elif key == "ts_exit_node":
            value = _clean_exit_node(value)
        elif key in nullable_text and isinstance(value, str) and value.strip() == "":
            value = None
        setattr(ws, key, value)
    if ws.target_url != prev_url:
        # The stored icon belongs to the site that was there before, so drop it
        # in the same transaction as the edit — showing the old site's mark on a
        # workspace that now opens a different one is worse than showing none.
        # The refetch runs after the response.
        ws.favicon_png = ws.favicon_origin = ws.favicon_at = None
    db.commit()
    db.refresh(ws)
    if ws.target_url != prev_url and ws.target_url:
        bg.add_task(refresh_workspace_favicon, ws.id)
    _audit(db, "workspace.update", detail=ws.public_id, user=user, request=request)
    return WorkspaceOut.from_workspace(ws)


@router.post("/{ws_id}/stop", response_model=WorkspaceOut)
def stop_workspace(ws_id: int, user: CurrentUser, db: DbSession, bg: BackgroundTasks, request: Request):
    ws = _get_workspace_or_404(ws_id, user, db)
    if ws.status not in ("running", "creating"):
        raise HTTPException(status_code=400, detail=f"Cannot stop workspace in state: {ws.status}")
    # Conditional UPDATE, not check-then-set: two concurrent requests must not
    # both win (the second would enqueue a duplicate task).
    if not _transition(db, ws.id, ("running", "creating"), "stopping"):
        raise HTTPException(status_code=409, detail="Workspace is already changing state")
    db.refresh(ws)
    stream_leases.forget(ws.id)
    _audit(db, "workspace.stop", detail=ws.public_id, user=user, request=request)
    from server.docker_manager import get_docker_manager
    bg.add_task(get_docker_manager(ws.zone_id).stop_workspace, ws.id)
    return WorkspaceOut.from_workspace(ws)


@router.post("/{ws_id}/start", response_model=WorkspaceOut)
def start_workspace(ws_id: int, user: CurrentUser, db: DbSession, bg: BackgroundTasks, request: Request):
    ws = _get_workspace_or_404(ws_id, user, db)
    # Allow recovery from "error" too — re-launching recreates the container and
    # reuses the persistent home. Only block states that are already in flight.
    if ws.status not in ("stopped", "error"):
        raise HTTPException(status_code=400, detail=f"Cannot start workspace in state: {ws.status}")
    if not zone_access.may_use(db, ws.user, ws.zone_id):
        zone = db.get(Zone, ws.zone_id)
        raise HTTPException(
            status_code=403,
            detail=f"{ws.user.username} may no longer run workspaces on zone "
            f"'{zone.name if zone else ws.zone_id}'. Migrate it to an allowed zone, "
            "or ask an admin to allow this one.",
        )
    if ws.use_gluetun:
        _check_gluetun_single_connection(
            db, ws.user_id, ws.gluetun_profile_id, exclude_ws_id=ws.id
        )
    # Conditional UPDATE: a second concurrent start sees rowcount 0 and stops
    # here instead of launching a duplicate container. The running cap is
    # checked under the owner's lock, together with the transition that takes
    # the slot.
    with workspace_limits.guard(ws.user_id):
        workspace_limits.require_room_to_start(db, ws.user, user)
        if not _transition(db, ws.id, ("stopped", "error"), "creating", clear_error=True):
            raise HTTPException(status_code=409, detail="Workspace is already starting")
    db.refresh(ws)
    if ws.runtime_extended_at is not None:
        # A fresh start gets a fresh runtime window; an old extension is moot.
        ws.runtime_extended_at = None
        db.commit()
    _audit(db, "workspace.start", detail=ws.public_id, user=user, request=request)
    from server.docker_manager import get_docker_manager
    bg.add_task(get_docker_manager(ws.zone_id).launch_workspace, ws.id)
    return WorkspaceOut.from_workspace(ws)


@router.delete("/{ws_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_workspace(
    ws_id: int,
    user: CurrentUser,
    db: DbSession,
    bg: BackgroundTasks,
    request: Request,
    purge_storage: bool = False,
):
    ws = _get_workspace_or_404(ws_id, user, db)
    # A migration is actively streaming this workspace's home between zones and
    # will commit back to this row when it finishes. Deleting now (and, with
    # purge, rmtree-ing the source dir mid-copy) corrupts the destination and
    # leaves the migration task writing to a deleted row. Make the user wait it
    # out — a migrating workspace's storage is intact on both ends until it's done.
    if ws.status == "migrating":
        raise HTTPException(
            status_code=409, detail="Workspace is migrating — wait for it to finish before purging."
        )
    if not user.is_admin and auto_launch.locks(user, ws):
        raise HTTPException(
            status_code=409,
            detail="Your administrator set this workspace to open when you sign in, so it can't be deleted",
        )
    public_id = ws.public_id
    _audit(
        db,
        "workspace.delete",
        detail=f"{public_id} purge_storage={purge_storage}",
        user=user,
        request=request,
    )
    from server.docker_manager import delete_workspace_storage, get_docker_manager

    # Anything that may still own a container (including an "error" row whose
    # launch left one behind) goes through the manager, which removes by id AND
    # by name; only a row with no container at all is dropped inline.
    if ws.status in ("running", "creating", "stopping") or ws.container_id:
        bg.add_task(get_docker_manager(ws.zone_id).remove_workspace, ws.id, purge_storage)
    else:
        if purge_storage:
            delete_workspace_storage(ws)
        db.delete(ws)
        db.commit()
