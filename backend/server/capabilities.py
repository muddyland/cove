"""What a workspace image can do, and therefore which launch/edit options Cove offers.

Every option the launcher, the Edit dialog and the API gate on is a named
capability here. An image's *effective* capabilities are:

1. the defaults for its type (``TYPE_DEFAULTS``), which reproduce the rules
   Cove used before capabilities existed (an image with no explicit values
   behaves exactly as it always did);
2. derived values: ``start_url`` follows ``url_env`` (a browser with no
   start-URL hook can't open one), and a browser's ``kiosk``/``fullscreen``/
   ``dark`` come from ``catalog.browser_features`` (its engine);
3. the image's explicit values in ``WorkspaceImage.capabilities`` (JSON): what
   the upstream catalog sync detected (e.g. ``wayland`` from the image's
   autostart files) or what an admin set in Admin → Images → Edit. Which of
   those an admin set is tracked in ``WorkspaceImage.overrides`` as
   ``"cap:<name>"``, so a sync never overwrites an admin's choice.

Explicit values can switch a capability off, or on where the image can really
do it; ``start_url`` can never be on without a ``url_env`` (there would be no
way to pass the URL; the legacy ``link`` type excepted), ``kiosk``/
``fullscreen``/``dark`` never without ``start_url``, and ``gpu`` never without
``wayland`` (hardware encode needs the Wayland stream).

Consumers must ask ``effective(image)`` (or ``has(image, name)``) instead of
checking ``image_type`` / ``url_env`` themselves; for a workspace, use
``for_workspace(ws)`` / ``workspace_has(ws, name)``, which also cover a
workspace whose image row was deleted.
"""

import json
from typing import Any

# name -> one-line meaning (shown in Admin → Images → Edit).
CAPABILITIES: dict[str, str] = {
    "start_url": "Opens a start URL (the browser's *_CLI variable)",
    "kiosk": "Kiosk mode: full-screen with the browser UI locked away",
    "fullscreen": "Start full-screen, keeping the tab bar and menu",
    "dark": "Force dark page rendering",
    "wayland": "Wayland streaming (PIXELFLUX_WAYLAND)",
    "launchers": "proot-apps and AppImages (needs a desktop menu)",
    "packages": "Install distro packages at launch",
    "permissions": "sudo and an injected SSH key (has a terminal)",
    "docker": "Docker-in-Docker sidecar",
    "gpu": "GPU acceleration",
    "browser_lock": "Clear a stale browser profile lock",
    "shared_profile": "Use the user's shared browser profile",
}

_ALL_OFF = {name: False for name in CAPABILITIES}

# Defaults per image type. These reproduce the pre-capability rules exactly
# (the gates they replaced in routers/workspaces.py, routers/proot.py,
# docker_manager and the SPA's LaunchWizard / EditWorkspaceModal /
# AccessFields / AppsFields / WorkspaceCard):
#
# - start_url: any image with a ``url_env`` took a start URL, whatever its
#   type (``url_capable = bool(url_env) or link``), so it defaults on for every
#   type and the derived rule below switches it off without a ``url_env``.
# - kiosk/fullscreen/dark: the browser engine's flags
#   (``catalog.browser_features(url_env)``), again for any image with a
#   ``url_env``; filled in by ``_resolve``, so they're off in this table.
# - wayland, gpu, shared_profile: offered on every type.
# - launchers: desktops only. packages and docker: desktops and apps (the
#   launcher's Apps step). permissions: everything but browsers and links.
# - browser_lock: browsers and links.
_URL_ON = {"start_url": True}
TYPE_DEFAULTS: dict[str, dict[str, bool]] = {
    "desktop": {
        **_ALL_OFF, **_URL_ON,
        "wayland": True, "launchers": True, "packages": True, "permissions": True,
        "docker": True, "gpu": True, "shared_profile": True,
    },
    "app": {
        **_ALL_OFF, **_URL_ON,
        "wayland": True, "packages": True, "permissions": True, "docker": True, "gpu": True,
        "shared_profile": True,
    },
    "browser": {
        **_ALL_OFF, **_URL_ON,
        "wayland": True, "gpu": True, "browser_lock": True, "shared_profile": True,
    },
    # The legacy webtop-based URL type: opens target_url through Cove's own
    # init script (LAUNCH_URL), so it needs no url_env and has no engine flags.
    "link": {
        **_ALL_OFF, **_URL_ON,
        "wayland": True, "gpu": True, "browser_lock": True, "shared_profile": True,
    },
}


def explicit(image: Any) -> dict[str, bool]:
    """The image's stored explicit values (unknown names and non-bools dropped)."""
    raw = getattr(image, "capabilities", None)
    if not raw:
        return {}
    try:
        data = json.loads(raw) if isinstance(raw, str) else dict(raw)
    except (ValueError, TypeError):
        return {}
    return {k: v for k, v in data.items() if k in CAPABILITIES and isinstance(v, bool)}


def effective(image: Any) -> dict[str, bool]:
    """Every capability name -> whether this image has it. ``image`` may be None
    (a workspace whose image row is gone): everything off."""
    return _resolve(image, explicit(image))


def base(image: Any) -> dict[str, bool]:
    """What the image would have with no explicit values: type defaults plus
    derived facts. Admin → Images shows this as the "default" of each toggle."""
    return _resolve(image, {})


def _resolve(image: Any, values: dict[str, bool]) -> dict[str, bool]:
    if image is None:
        return dict(_ALL_OFF)
    from server.catalog import browser_features

    image_type = getattr(image, "image_type", None) or "desktop"
    url_env = getattr(image, "url_env", None)
    caps = dict(TYPE_DEFAULTS.get(image_type, TYPE_DEFAULTS["desktop"]))
    # The engine's start-up flags (all off without a url_env).
    caps.update(browser_features(url_env))
    caps.update(values)
    # Hard facts no explicit value can override.
    if image_type == "link":
        # A link workspace *is* its URL (required at creation, opened by
        # Cove's own init script), so it can't be switched off.
        caps["start_url"] = True
    elif not url_env:
        caps["start_url"] = False
    if not caps["start_url"]:
        # The browser start options are passed in the start-URL variable.
        caps["kiosk"] = caps["fullscreen"] = caps["dark"] = False
    if not caps["wayland"]:
        # Hardware encode needs the Wayland stream (docker_manager refuses
        # GPU acceleration on X11).
        caps["gpu"] = False
    return caps


def has(image: Any, name: str) -> bool:
    if name not in CAPABILITIES:
        raise KeyError(name)
    return effective(image)[name]


def for_workspace(ws: Any) -> dict[str, bool]:
    """Effective capabilities for a workspace: its image's, or, when the image
    row is gone, the defaults of the type the workspace was created as (what
    ``Workspace.kind`` falls back to), with no url_env."""
    image = getattr(ws, "image", None)
    if image is not None:
        return effective(image)
    from types import SimpleNamespace

    stand_in = SimpleNamespace(
        image_type=getattr(ws, "kind", None) or getattr(ws, "workspace_type", None) or "desktop", url_env=None,
    )
    return effective(stand_in)


def workspace_has(ws: Any, name: str) -> bool:
    if name not in CAPABILITIES:
        raise KeyError(name)
    return for_workspace(ws)[name]


def dump(values: dict[str, bool]) -> str | None:
    """Serialise explicit values for ``WorkspaceImage.capabilities``."""
    clean = {k: bool(v) for k, v in values.items() if k in CAPABILITIES}
    return json.dumps(clean, sort_keys=True) if clean else None
