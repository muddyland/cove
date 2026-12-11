"""The workspace image catalog: what LinuxServer.io publishes that Cove can run.

LinuxServer publishes metadata for all their images at
https://api.linuxserver.io/api/v1/images . Cove can launch the Selkies-based
ones (a desktop or one app streamed on port 3000, persisting to /config). The
API has no "is this Selkies" flag, so ``server.catalog_sync`` probes each
image's GitHub repo (Dockerfile ``FROM`` lines, autostart files) and caches the
answer; this module holds the pure parts: the curated lists (the *featured*
images and the first-run seed), the probe parsers, and turning the API list
plus probe facts into catalog entry specs.
"""

import logging
import re
from types import SimpleNamespace
from typing import Optional

import httpx

logger = logging.getLogger(__name__)

LINUXSERVER_API = "https://api.linuxserver.io/api/v1/images"
# The API answer is ~1-2 MB with every image's changelog; refuse anything wildly
# larger rather than buffering it.
API_MAX_BYTES = 16 * 1024 * 1024
API_TIMEOUT = 20.0

# Whole-desktop images: every tag is a variant (distro + desktop environment).
WEBTOP_COMPATIBLE: dict[str, str] = {
    "webtop": "Webtop",
    "kali-linux": "Kali Linux",
}

# Single-app browser images (Selkies, port 3000). Each accepts a startup URL via
# the given env var, enabling the "open a website in a browser" web-app flow.
BROWSERS: dict[str, tuple[str, str]] = {
    "chromium": ("Chromium", "CHROME_CLI"),
    "brave": ("Brave", "BRAVE_CLI"),
    "firefox": ("Firefox", "FIREFOX_CLI"),
    # Upstream's autostart reads EDGE_CLI; older Cove seeds used MSEDGE_CLI,
    # which Edge never saw (see LEGACY_URL_ENVS).
    "msedge": ("Edge", "EDGE_CLI"),
    "helium": ("Helium", "HELIUM_CLI"),
    "vivaldi": ("Vivaldi", "VIVALDI_CLI"),
    "opera": ("Opera", "OPERA_CLI"),
}

# Which startup options each browser can actually honour, keyed by its CLI env
# var. Cove hides the ones an image doesn't support rather than passing a flag
# that is silently ignored (or worse, taken as a URL).
#
#   kiosk       --kiosk: full-screen with the whole UI locked away
#   fullscreen  --start-fullscreen: full-screen keeping the tab bar + menu
#   dark        --force-dark-mode --enable-features=WebContentsForceDark
#
# Verified by launching each image and inspecting the window it produced:
#
#   helium   --kiosk → full-screen + undecorated, --start-fullscreen → full-screen,
#            and --force-dark-mode really did render the page dark.
#   opera    --kiosk and --start-fullscreen both → full-screen, no browser chrome.
#   vivaldi  neither works. LinuxServer's wrapper passes --start-maximized ahead of
#            our flags and Vivaldi's own UI wins: the window comes up merely
#            maximized, and --kiosk is accepted but ignored (a long-standing Vivaldi
#            limitation). A fresh profile also shows Vivaldi's setup wizard before
#            the startup URL opens, so none of these options are offered.
#   firefox  --kiosk → full-screen. It takes Firefox flags, not Chromium ones, so it
#            has no --start-fullscreen and no dark-mode switch.
_CHROMIUM_FEATURES = {"kiosk": True, "fullscreen": True, "dark": True}
_FIREFOX_FEATURES = {"kiosk": True, "fullscreen": False, "dark": False}
BROWSER_FEATURES: dict[str, dict[str, bool]] = {
    "CHROME_CLI": _CHROMIUM_FEATURES,
    "BRAVE_CLI": _CHROMIUM_FEATURES,
    "EDGE_CLI": _CHROMIUM_FEATURES,
    "MSEDGE_CLI": _CHROMIUM_FEATURES,
    "HELIUM_CLI": _CHROMIUM_FEATURES,
    "OPERA_CLI": _CHROMIUM_FEATURES,
    "VIVALDI_CLI": {"kiosk": False, "fullscreen": False, "dark": False},
    "FIREFOX_CLI": _FIREFOX_FEATURES,
}
# Startup options by browser engine, for browsers not in BROWSER_FEATURES (the
# catalog sync detects the engine from the image's repo).
ENGINE_FEATURES: dict[str, dict[str, bool]] = {
    "chromium": _CHROMIUM_FEATURES,
    "firefox": _FIREFOX_FEATURES,
}


def browser_features(url_env: str | None) -> dict[str, bool]:
    """What startup options a browser image supports. An image Cove doesn't know
    (an admin's own entry) is assumed Chromium-flavoured, which is what these
    images overwhelmingly are — and what Cove did for every image before."""
    if not url_env:
        return {"kiosk": False, "fullscreen": False, "dark": False}
    return BROWSER_FEATURES.get(url_env.strip().upper(), _CHROMIUM_FEATURES)


# Single-application GUI images (LinuxServer's Selkies apps: one desktop app
# streamed to the browser on port 3000, persisting to /config). They launch
# exactly like a webtop — no startup URL. Curated (base name -> display name):
# these are the featured apps and the first-run seed; the catalog sync finds
# the rest by probing each image's Dockerfile.
APPS: dict[str, str] = {
    "vscodium": "VSCodium",
    "blender": "Blender",
    "gimp": "GIMP",
    "krita": "Krita",
    "inkscape": "Inkscape",
    "audacity": "Audacity",
    "calibre": "Calibre",
    "digikam": "digiKam",
    "obsidian": "Obsidian",
    "kdenlive": "Kdenlive",
    "freecad": "FreeCAD",
    "darktable": "darktable",
}

# Start-URL variables older Cove seeds wrote that upstream never read. On the
# first catalog link such a value is a known-wrong seed, not an admin's choice,
# so the sync corrects it instead of keeping it as an override.
LEGACY_URL_ENVS: dict[str, str] = {"msedge": "MSEDGE_CLI"}

WEBTOP_PORT = 3000
LSIO_PREFIX = "lscr.io/linuxserver/"
CURATED_BASES = frozenset(WEBTOP_COMPATIBLE) | frozenset(BROWSERS) | frozenset(APPS)


def curated_facts(base_name: str) -> Optional[dict]:
    """Probe facts for a curated image, used when GitHub could never be probed
    for it: the curated images are known Selkies images (each was verified), so
    the first-run seed doesn't depend on GitHub being reachable."""
    if base_name not in CURATED_BASES:
        return None
    url_env = BROWSERS[base_name][1] if base_name in BROWSERS else None
    engine = None
    if base_name in BROWSERS:
        engine = "firefox" if base_name == "firefox" else "chromium"
    return {"is_selkies": True, "url_env": url_env, "engine": engine, "wayland": None}


# ── Probe parsers (the GitHub raw files of docker-<name>) ─────────────────────

_FROM_RE = re.compile(r"^\s*FROM\s+(.+)$", re.IGNORECASE | re.MULTILINE)
_CLI_RE = re.compile(r"\$\{?([A-Z][A-Z0-9_]*_CLI)\b")
_FIREFOX_RE = re.compile(r"\b(firefox|librewolf|gecko|mullvad|zen)\b", re.IGNORECASE)
_WAYLAND_RE = re.compile(r"wayland", re.IGNORECASE)


def is_selkies_dockerfile(text: str) -> bool:
    """Any FROM line (not just the first: GIMP's first is a builder stage)
    builds on LinuxServer's Selkies base image."""
    return any("baseimage-selkies" in line.lower() for line in _FROM_RE.findall(text or ""))


def find_url_env(*texts: Optional[str]) -> Optional[str]:
    """The ``*_CLI`` variable an autostart script passes to the browser."""
    for text in texts:
        if not text:
            continue
        match = _CLI_RE.search(text)
        if match:
            return match.group(1)
    return None


def detect_engine(*texts: Optional[str]) -> str:
    """Browser engine: Firefox family when the repo mentions it, else Chromium."""
    return "firefox" if any(t and _FIREFOX_RE.search(t) for t in texts) else "chromium"


def detect_wayland(has_autostart_wayland: bool, *texts: Optional[str]) -> bool:
    return has_autostart_wayland or any(t and _WAYLAND_RE.search(t) for t in texts)


# ── Entry specs ───────────────────────────────────────────────────────────────

# Upstream writes the product name as a bare ``[Name]`` (``[Blender] is a free
# and open-source 3D…``, ``The [Mullvad Browser] is…``), occasionally as a full
# ``[Name](url)`` link. Both become plain text; the first one near the start is
# the display name.
_LINK_RE = re.compile(r"\[([^\]\n]*[A-Za-z][^\]\n]*)\](?:\([^)\s]*\))?")
_LEADING_NAME_RE = re.compile(r"^.{0,40}?\[([^\]\n]{1,60})\]", re.S)


def strip_markdown(text: Optional[str]) -> Optional[str]:
    """Upstream descriptions are markdown: ``[Name]`` and links become their
    text, ``**`` goes."""
    if text is None:
        return None
    out = _LINK_RE.sub(r"\1", text).replace("**", "").strip()
    return out or None


def display_name(base_name: str, description: Optional[str]) -> str:
    """A curated display name wins; else the bracketed name near the start of
    the description; else the title-cased image name."""
    if base_name in WEBTOP_COMPATIBLE:
        return WEBTOP_COMPATIBLE[base_name]
    if base_name in BROWSERS:
        return BROWSERS[base_name][0]
    if base_name in APPS:
        return APPS[base_name]
    match = _LEADING_NAME_RE.match(description or "")
    if match and match.group(1).strip():
        return match.group(1).strip()
    return base_name.replace("-", " ").replace("_", " ").title()


def image_type_for(base_name: str, category: Optional[str]) -> str:
    if base_name in WEBTOP_COMPATIBLE:
        return "desktop"
    if base_name in BROWSERS:
        return "browser"
    if base_name in APPS:
        return "app"
    cats = [c.strip().lower() for c in (category or "").split(",")]
    return "browser" if "web browser" in cats else "app"


def normalize_category(category: Optional[str]) -> Optional[str]:
    parts = [c.strip() for c in (category or "").split(",") if c.strip()]
    return ",".join(parts) or None


def detected_capabilities(image_type: str, url_env: Optional[str], facts: dict) -> dict[str, bool]:
    """Capability values the probe detected that differ from what the image
    would have anyway (``capabilities.base``): wayland, and for a browser Cove
    has no verified quirks for, the start options its engine supports."""
    from server import capabilities

    base = capabilities.base(SimpleNamespace(image_type=image_type, url_env=url_env, capabilities=None))
    values: dict[str, bool] = {}
    if facts.get("wayland") is not None:
        values["wayland"] = bool(facts["wayland"])
    engine = facts.get("engine")
    if (
        image_type == "browser"
        and url_env
        and url_env.strip().upper() not in BROWSER_FEATURES
        and engine in ENGINE_FEATURES
    ):
        values.update(ENGINE_FEATURES[engine])
    # kiosk/fullscreen/dark ride on the start URL: without one they stay off.
    if not base["start_url"]:
        for name in ("kiosk", "fullscreen", "dark"):
            values.pop(name, None)
    return {k: v for k, v in values.items() if base.get(k) != v}


def _architectures(img: dict) -> Optional[str]:
    arches = []
    for entry in img.get("architectures") or []:
        arch = (entry or {}).get("arch") if isinstance(entry, dict) else None
        if arch and arch not in arches:
            arches.append(str(arch))
    return ",".join(arches) or None


def _int_or_none(value) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def build_entry_specs(images: list[dict], facts: dict[str, dict]) -> list[dict]:
    """Turn the LinuxServer image list plus probe facts into catalog entries.

    Only non-deprecated images whose facts say Selkies become entries. Desktops
    get one entry per tag; everything else one ``latest`` entry. Names are made
    unique across the catalog (workspace_image.name is UNIQUE). Curated display
    names (and "<Desktop> — <tag desc>") match the rows Cove seeded before.
    """
    by_name: dict[str, dict] = {
        str(img["name"]): img for img in images if isinstance(img, dict) and img.get("name")
    }
    order = [b for b in WEBTOP_COMPATIBLE if b in by_name]
    order += sorted(b for b in by_name if b not in WEBTOP_COMPATIBLE)
    specs: list[dict] = []
    seen_names: set[str] = set()
    for base_name in order:
        img = by_name[base_name]
        fact = facts.get(base_name)
        if img.get("deprecated") or not fact or not fact.get("is_selkies"):
            continue
        raw_desc = img.get("description")
        category = normalize_category(img.get("category"))
        image_type = image_type_for(base_name, category)
        url_env = fact.get("url_env") if image_type == "browser" else None
        if image_type == "browser" and not url_env and base_name in BROWSERS:
            url_env = BROWSERS[base_name][1]
        common = {
            "base_name": base_name,
            "image_type": image_type,
            "internal_port": WEBTOP_PORT,
            "url_env": url_env,
            "description": strip_markdown(raw_desc),
            "category": category,
            "logo_url": img.get("project_logo") or None,
            "project_url": img.get("project_url") or None,
            "github_url": img.get("github_url") or None,
            "architectures": _architectures(img),
            "capabilities": detected_capabilities(image_type, url_env, fact),
            "upstream_version": (str(img["version"]) if img.get("version") is not None else None),
            "stars": _int_or_none(img.get("stars")),
            "monthly_pulls": _int_or_none(img.get("monthly_pulls")),
        }
        display = display_name(base_name, raw_desc)
        tag_descs = {
            (t or {}).get("tag"): ((t or {}).get("desc") or "").strip()
            for t in img.get("tags") or []
            if isinstance(t, dict) and t.get("tag")
        }
        if image_type == "desktop":
            # Keep every tag — for webtop the "latest" alias is the only
            # Alpine-XFCE variant, so dropping it would lose a desktop.
            for tag, desc in tag_descs.items():
                name = f"{display} — {desc}" if desc else f"{display} ({tag})"
                if name in seen_names:
                    name = f"{display} ({tag})"
                if name in seen_names:
                    continue
                seen_names.add(name)
                specs.append({**common, "key": f"{LSIO_PREFIX}{base_name}:{tag}", "tag": tag,
                              "tag_desc": desc or None, "name": name, "featured": base_name in CURATED_BASES})
            continue
        name = display
        if name in seen_names:
            name = f"{display} ({base_name})"
        if name in seen_names:
            continue
        seen_names.add(name)
        specs.append({**common, "key": f"{LSIO_PREFIX}{base_name}:latest", "tag": "latest",
                      "tag_desc": tag_descs.get("latest") or None, "name": name,
                      "featured": base_name in CURATED_BASES})
    return specs


def linuxserver_base_name(docker_image: str) -> str | None:
    """Extract the LinuxServer image name from a ref, or None if not an lsio image.

    Handles registry prefixes and tags, e.g.
    ``lscr.io/linuxserver/handbrake:latest`` -> ``handbrake``.
    """
    ref = (docker_image or "").strip()
    if not ref:
        return None
    # Drop the tag (a ':' only separates a tag when it's after the final '/').
    last = ref.rsplit("/", 1)[-1]
    if ":" in last:
        ref = ref.rsplit(":", 1)[0]
    parts = ref.split("/")
    if "linuxserver" in parts:
        idx = parts.index("linuxserver")
        if idx + 1 < len(parts):
            return parts[idx + 1] or None
    return None


_LSIO_HOSTS = ("lscr.io", "ghcr.io", "docker.io", "index.docker.io", "registry-1.docker.io")


def canonical_ref(docker_image: str) -> Optional[str]:
    """The catalog key a LinuxServer ref corresponds to (``lscr.io/linuxserver/
    <name>:<tag>``, tag ``latest`` when omitted; the GHCR and Docker Hub mirrors
    of the same image map to it too), or None for anything else."""
    ref = (docker_image or "").strip().lower()
    if not ref or "@" in ref:
        return None
    parts = ref.split("/")
    if parts[0] in _LSIO_HOSTS:
        parts = parts[1:]
    if len(parts) != 2 or parts[0] != "linuxserver" or not parts[1]:
        return None
    name, _, tag = parts[1].partition(":")
    if not name:
        return None
    return f"{LSIO_PREFIX}{name}:{tag or 'latest'}"


def split_ref(docker_image: str) -> tuple[Optional[str], Optional[str]]:
    """(base name, tag) of any image ref, for grouping custom rows."""
    ref = (docker_image or "").strip()
    if not ref:
        return None, None
    ref = ref.split("@", 1)[0]
    last = ref.rsplit("/", 1)[-1]
    name, _, tag = last.partition(":")
    return name or None, tag or "latest"


async def fetch_linuxserver_images() -> list[dict]:
    """Raw LinuxServer image list. Raises on network/parse error or an oversized
    answer."""
    import json

    async with httpx.AsyncClient(timeout=API_TIMEOUT, follow_redirects=True) as client:
        async with client.stream("GET", LINUXSERVER_API) as resp:
            resp.raise_for_status()
            buf = bytearray()
            async for chunk in resp.aiter_bytes():
                buf += chunk
                if len(buf) > API_MAX_BYTES:
                    raise ValueError(f"LinuxServer API answer is larger than {API_MAX_BYTES} bytes")
    payload = json.loads(bytes(buf))
    images = (((payload or {}).get("data") or {}).get("repositories") or {}).get("linuxserver")
    if not isinstance(images, list):
        raise ValueError("LinuxServer API answer has no data.repositories.linuxserver list")
    return images


async def fetch_logo(docker_image: str) -> str | None:
    """Look up the project logo for a LinuxServer image ref (best-effort)."""
    base = linuxserver_base_name(docker_image)
    if not base:
        return None
    try:
        images = await fetch_linuxserver_images()
    except Exception as exc:
        logger.warning("Logo lookup failed for %s: %s", docker_image, exc)
        return None
    for img in images:
        if img.get("name") == base:
            return img.get("project_logo")
    return None
