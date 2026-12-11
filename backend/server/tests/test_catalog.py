"""Unit tests for server.catalog (pure, no network): entry specs, display names,
probe parsers, detected capabilities, refs."""

import pytest

from server import catalog
from server.tests.catalog_fakes import lsio

_LEGACY_BROWSERS = {
    "chromium": ("Chromium", "CHROME_CLI"), "brave": ("Brave", "BRAVE_CLI"), "firefox": ("Firefox", "FIREFOX_CLI"),
    "msedge": ("Edge", "MSEDGE_CLI"), "helium": ("Helium", "HELIUM_CLI"), "vivaldi": ("Vivaldi", "VIVALDI_CLI"),
    "opera": ("Opera", "OPERA_CLI"),
}
_LEGACY_APPS = {
    "vscodium": "VSCodium", "blender": "Blender", "gimp": "GIMP", "krita": "Krita", "inkscape": "Inkscape",
    "audacity": "Audacity", "calibre": "Calibre", "digikam": "digiKam", "obsidian": "Obsidian",
    "kdenlive": "Kdenlive", "freecad": "FreeCAD", "darktable": "darktable",
}
_LEGACY_DESKTOPS = {"webtop": "Webtop", "kali-linux": "Kali Linux"}


def _legacy_build_specs(linuxserver_images: list[dict]) -> list[dict]:
    """Frozen copy of catalog._build_specs before the dynamic catalog (commit
    9e30249). The rows existing installs have were seeded by it, so the new
    builder must name the curated images exactly the same way."""
    specs: list[dict] = []
    by_name = {img["name"]: img for img in linuxserver_images}
    seen_names: set[str] = set()
    for base_name, display in _LEGACY_DESKTOPS.items():
        img = by_name.get(base_name)
        if not img or img.get("deprecated"):
            continue
        for tag in img.get("tags") or []:
            tag_name = tag.get("tag")
            if not tag_name:
                continue
            desc = (tag.get("desc") or "").strip()
            name = f"{display} — {desc}" if desc else f"{display} ({tag_name})"
            if name in seen_names:
                name = f"{display} ({tag_name})"
            if name in seen_names:
                continue
            seen_names.add(name)
            specs.append({"name": name, "docker_image": f"lscr.io/linuxserver/{base_name}:{tag_name}",
                          "image_type": "desktop", "internal_port": 3000, "url_env": None,
                          "logo_url": img.get("project_logo"), "description": img.get("description")})
    for base_name, (display, url_env) in _LEGACY_BROWSERS.items():
        img = by_name.get(base_name)
        if not img or img.get("deprecated"):
            continue
        specs.append({"name": display, "docker_image": f"lscr.io/linuxserver/{base_name}:latest",
                      "image_type": "browser", "internal_port": 3000, "url_env": url_env,
                      "logo_url": img.get("project_logo"), "description": img.get("description")})
    for base_name, display in _LEGACY_APPS.items():
        img = by_name.get(base_name)
        if not img or img.get("deprecated"):
            continue
        specs.append({"name": display, "docker_image": f"lscr.io/linuxserver/{base_name}:latest",
                      "image_type": "app", "internal_port": 3000, "url_env": None,
                      "logo_url": img.get("project_logo"), "description": img.get("description")})
    return specs


def _fake_images():
    """Mimic the LinuxServer API image shape."""
    return [
        {
            "name": "webtop",
            "deprecated": False,
            "description": "Ubuntu/Alpine XFCE desktop in the browser",
            "tags": [
                {"tag": "latest", "desc": "Alpine XFCE"},
                {"tag": "ubuntu-kde", "desc": "Ubuntu KDE"},
                {"tag": "fedora-xfce", "desc": "Fedora XFCE"},
            ],
        },
        {
            "name": "kali-linux",
            "deprecated": False,
            "description": "Kali Linux desktop",
            "tags": [
                {"tag": "latest", "desc": "Kali"},
            ],
        },
        {
            "name": "chromium",
            "deprecated": False,
            "description": "Chromium browser",
            "tags": [{"tag": "latest", "desc": "Chromium"}],
        },
        {
            "name": "brave",
            "deprecated": False,
            "description": "Brave browser",
            "tags": [{"tag": "latest", "desc": "Brave"}],
        },
        {
            "name": "firefox",
            "deprecated": False,
            "description": "Firefox browser",
            "tags": [{"tag": "latest", "desc": "Firefox"}],
        },
        {
            "name": "msedge",
            "deprecated": False,
            "description": "Microsoft Edge browser",
            "tags": [{"tag": "latest", "desc": "Edge"}],
        },
        {
            "name": "vscodium",
            "deprecated": False,
            "description": "VSCodium editor",
            "project_logo": "https://logo.example/vscodium.png",
            "tags": [{"tag": "latest", "desc": "VSCodium"}],
        },
        {
            "name": "helium",
            "deprecated": False,
            "description": "Helium browser",
            "tags": [{"tag": "latest", "desc": "Helium"}],
        },
        {
            "name": "vivaldi",
            "deprecated": False,
            "description": "Vivaldi browser",
            "tags": [{"tag": "latest", "desc": "Vivaldi"}],
        },
        {
            "name": "opera",
            "deprecated": False,
            "description": "Opera browser",
            "tags": [{"tag": "latest", "desc": "Opera"}],
        },
        {
            # Should be skipped entirely.
            "name": "deprecated-thing",
            "deprecated": True,
            "description": "old",
            "tags": [{"tag": "latest", "desc": "old"}],
        },
    ]


_WEBTOP_TAGS = [
    {"tag": "latest", "desc": "XFCE Alpine"},
    {"tag": "ubuntu-kde", "desc": "KDE Ubuntu"},
    {"tag": "debian-kde", "desc": "KDE Debian"},
    {"tag": "fedora-xfce", "desc": "XFCE Fedora"},
    {"tag": "arch-i3", "desc": ""},
    {"tag": "dup-a", "desc": "Same"},
    {"tag": "dup-b", "desc": "Same"},
]


def _upstream():
    """Every curated image (as the API lists them, markdown and all) plus a few
    the curated lists don't know."""
    images = [
        lsio("webtop", category="Remote Desktop", tags=_WEBTOP_TAGS,
             description="[Webtop](https://github.com/linuxserver/docker-webtop) - Alpine, Ubuntu, Fedora"),
        lsio("kali-linux", category="Remote Desktop", tags=[{"tag": "latest", "desc": "Kali XFCE"}]),
    ]
    for base in catalog.BROWSERS:
        images.append(lsio(base, category="Web Browser"))
    for base in catalog.APPS:
        images.append(lsio(base, category="Graphics"))
    images += [
        lsio("zen", category="Web Browser", description="[Zen Browser](https://zen-browser.app/) is calm"),
        lsio("librewolf", category="Web Browser", description="[LibreWolf](https://librewolf.net/) **private**"),
        lsio("handbrake", category="Video,Transcoding", description="no link here"),
        lsio("nginx", category="Web Server"),
        lsio("old-thing", category="Games", deprecated=True),
    ]
    return images


def _facts():
    facts = {base: catalog.curated_facts(base) for base in catalog.CURATED_BASES}
    facts["zen"] = {"is_selkies": True, "url_env": None, "engine": "firefox", "wayland": True}
    facts["librewolf"] = {"is_selkies": True, "url_env": "LIBREWOLF_CLI", "engine": "firefox", "wayland": True}
    facts["handbrake"] = {"is_selkies": True, "url_env": None, "engine": None, "wayland": False}
    facts["nginx"] = {"is_selkies": False, "url_env": None, "engine": None, "wayland": None}
    facts["old-thing"] = {"is_selkies": True, "url_env": None, "engine": None, "wayland": None}
    facts["deprecated-thing"] = {"is_selkies": True, "url_env": None, "engine": None, "wayland": None}
    return facts


def _specs():
    return catalog.build_entry_specs(_upstream(), _facts())


@pytest.mark.parametrize("upstream", [_upstream, _fake_images], ids=["full", "legacy-fixture"])
def test_curated_names_match_the_legacy_seed(upstream):
    """Same API data into the old and the new builder: every image the old seed
    made comes out with the same name, ref, type, port, start-URL var and logo
    (so existing rows link without spurious overrides)."""
    images = upstream()
    legacy = {s["docker_image"]: s for s in _legacy_build_specs(images)}
    new = {s["key"]: s for s in catalog.build_entry_specs(images, _facts())}
    assert legacy, "legacy seed produced nothing"
    assert set(legacy) <= set(new)
    for ref, old in legacy.items():
        for field in ("name", "image_type", "internal_port", "url_env", "logo_url"):
            if field == "url_env" and old[field] == catalog.LEGACY_URL_ENVS.get(new[ref]["base_name"]):
                continue  # deliberately corrected (see the next test)
            assert new[ref][field] == old[field], (ref, field, new[ref][field], old[field])
        assert new[ref]["featured"] is True


def test_edge_uses_the_variable_its_autostart_reads():
    """Upstream's msedge autostart runs ``microsoft-edge ${EDGE_CLI}``; the old
    curated MSEDGE_CLI never reached Edge."""
    edge = {s["key"]: s for s in _specs()}["lscr.io/linuxserver/msedge:latest"]
    assert edge["url_env"] == "EDGE_CLI"
    assert catalog.browser_features("EDGE_CLI") == catalog.browser_features("MSEDGE_CLI")
    assert catalog.browser_features("EDGE_CLI")["fullscreen"] is True


def test_curated_naming_spot_checks():
    new = {s["key"]: s for s in _specs()}
    assert new["lscr.io/linuxserver/webtop:debian-kde"]["name"] == "Webtop — KDE Debian"
    assert new["lscr.io/linuxserver/webtop:arch-i3"]["name"] == "Webtop (arch-i3)"
    assert new["lscr.io/linuxserver/webtop:dup-b"]["name"] == "Webtop (dup-b)"
    assert new["lscr.io/linuxserver/kali-linux:latest"]["name"] == "Kali Linux — Kali XFCE"
    assert new["lscr.io/linuxserver/msedge:latest"]["name"] == "Edge"
    assert new["lscr.io/linuxserver/vscodium:latest"]["name"] == "VSCodium"


def test_desktops_get_every_tag_others_latest_only():
    specs = _specs()
    webtop = [s for s in specs if s["base_name"] == "webtop"]
    assert {s["tag"] for s in webtop} == {t["tag"] for t in _WEBTOP_TAGS}
    assert all(s["image_type"] == "desktop" and s["url_env"] is None for s in webtop)
    for s in specs:
        if s["base_name"] not in catalog.WEBTOP_COMPATIBLE:
            assert s["tag"] == "latest" and s["key"].endswith(":latest")
        assert s["internal_port"] == catalog.WEBTOP_PORT


def test_types_from_category_and_browsers_without_a_start_url():
    by_key = {s["key"]: s for s in _specs()}
    zen = by_key["lscr.io/linuxserver/zen:latest"]
    assert zen["image_type"] == "browser" and zen["url_env"] is None
    assert zen["name"] == "Zen Browser"
    wolf = by_key["lscr.io/linuxserver/librewolf:latest"]
    assert wolf["image_type"] == "browser" and wolf["url_env"] == "LIBREWOLF_CLI"
    hb = by_key["lscr.io/linuxserver/handbrake:latest"]
    assert hb["image_type"] == "app" and hb["url_env"] is None
    assert hb["name"] == "Handbrake"  # no leading link: title-cased name
    assert hb["category"] == "Video,Transcoding"
    # Not Selkies / deprecated: no entry.
    assert "lscr.io/linuxserver/nginx:latest" not in by_key
    assert "lscr.io/linuxserver/old-thing:latest" not in by_key


def test_images_without_facts_are_left_out():
    specs = catalog.build_entry_specs([lsio("mystery", category="Web Browser")], {})
    assert specs == []


def test_description_markdown_is_stripped_and_metadata_kept():
    by_key = {s["key"]: s for s in _specs()}
    wolf = by_key["lscr.io/linuxserver/librewolf:latest"]
    assert wolf["description"] == "LibreWolf private"
    assert wolf["architectures"] == "x86_64,arm64"
    assert wolf["project_url"] == "https://example.org/librewolf"
    assert wolf["github_url"] == "https://github.com/linuxserver/docker-librewolf"
    assert wolf["upstream_version"] == "1.0-ls1"
    assert wolf["stars"] == 10 and wolf["monthly_pulls"] == 1000
    assert wolf["featured"] is False
    assert by_key["lscr.io/linuxserver/webtop:latest"]["description"] == "Webtop - Alpine, Ubuntu, Fedora"


def test_entry_names_are_unique():
    images = [lsio("aaa", description="[Same](x)"), lsio("bbb", description="[Same](y)")]
    facts = {n: {"is_selkies": True} for n in ("aaa", "bbb")}
    names = [s["name"] for s in catalog.build_entry_specs(images, facts)]
    assert names == ["Same", "Same (bbb)"]


def test_detected_capabilities_store_only_what_differs():
    by_key = {s["key"]: s for s in _specs()}
    # Firefox-engine browser Cove has no verified quirks for: kiosk only.
    assert by_key["lscr.io/linuxserver/librewolf:latest"]["capabilities"] == {"fullscreen": False, "dark": False}
    # No start URL at all: nothing to say about kiosk & co.
    assert by_key["lscr.io/linuxserver/zen:latest"]["capabilities"] == {}
    # Verified quirks in BROWSER_FEATURES already give the base value.
    assert by_key["lscr.io/linuxserver/firefox:latest"]["capabilities"] == {}
    # No Wayland detected: stored, since the type default is on.
    assert by_key["lscr.io/linuxserver/handbrake:latest"]["capabilities"] == {"wayland": False}
    # Unknown (curated fallback, never probed): nothing stored.
    assert by_key["lscr.io/linuxserver/blender:latest"]["capabilities"] == {}


def test_chromium_engine_unknown_browser_needs_nothing_stored():
    caps = catalog.detected_capabilities("browser", "NEWBROWSER_CLI", {"engine": "chromium", "wayland": True})
    assert caps == {}


def test_probe_parsers():
    gimp = "FROM ghcr.io/linuxserver/baseimage-alpine:3.20 AS builder\nRUN make\n" \
           "FROM ghcr.io/linuxserver/baseimage-selkies:debiantrixie\n"
    assert catalog.is_selkies_dockerfile(gimp)
    assert not catalog.is_selkies_dockerfile("FROM ghcr.io/linuxserver/baseimage-kasmvnc:debian\n")
    assert not catalog.is_selkies_dockerfile("# baseimage-selkies is nice\nFROM alpine\n")
    assert catalog.find_url_env(None, 'exec librewolf ${LIBREWOLF_CLI}') == "LIBREWOLF_CLI"
    assert catalog.find_url_env("chromium $CHROME_CLI") == "CHROME_CLI"
    assert catalog.find_url_env("exec zen-browser") is None
    assert catalog.detect_engine("RUN apt install zen-browser") == "firefox"
    assert catalog.detect_engine("RUN install mullvad-browser") == "firefox"
    assert catalog.detect_engine("RUN install brave-browser", None) == "chromium"
    assert catalog.detect_engine("RUN install citizen-app") == "chromium"
    assert catalog.detect_wayland(True)
    assert catalog.detect_wayland(False, "ENV PIXELFLUX_WAYLAND=true")
    assert not catalog.detect_wayland(False, "FROM x", "")


def test_strip_markdown_and_display_name():
    assert catalog.strip_markdown("[A](u) and **b** [c](d)") == "A and b c"
    assert catalog.strip_markdown("  ") is None
    assert catalog.strip_markdown(None) is None
    assert catalog.display_name("msedge", "[Microsoft Edge](u)") == "Edge"
    assert catalog.display_name("some-app", "[Some App](u) text") == "Some App"
    assert catalog.display_name("some-app", "plain") == "Some App"


def test_strip_markdown_and_display_name_on_upstreams_real_formats():
    # Upstream writes bare [Name] (100 of 202 images on 2026-12-11), sometimes
    # after a word, and later brackets can be links to other projects.
    assert catalog.strip_markdown("[Blender] is a free 3D suite") == "Blender is a free 3D suite"
    assert catalog.strip_markdown("The [Mullvad Browser] is private") == "The Mullvad Browser is private"
    assert catalog.strip_markdown("indexes a[0] and [1] stay") == "indexes a[0] and [1] stay"
    assert catalog.display_name("librewolf", "[LibreWolf] is a custom Firefox") == "LibreWolf"
    assert catalog.display_name("mullvad-browser", "The [Mullvad Browser] is a privacy-focused") == "Mullvad Browser"
    assert catalog.display_name("vscode", "[VS Code] is an IDE. Not [Code Server].") == "VS Code"
    # A bracket far into the text is not the product name.
    assert catalog.display_name(
        "yaak", "yaak is a desktop API client for organizing requests. It's built using [Tauri](u)"
    ) == "Yaak"


def test_canonical_ref_and_split_ref():
    f = catalog.canonical_ref
    assert f("lscr.io/linuxserver/chromium") == "lscr.io/linuxserver/chromium:latest"
    assert f("lscr.io/linuxserver/webtop:ubuntu-kde") == "lscr.io/linuxserver/webtop:ubuntu-kde"
    assert f("ghcr.io/linuxserver/webtop:latest") == "lscr.io/linuxserver/webtop:latest"
    assert f("linuxserver/firefox") == "lscr.io/linuxserver/firefox:latest"
    assert f("docker.io/linuxserver/firefox:1.2") == "lscr.io/linuxserver/firefox:1.2"
    assert f("registry.example/linuxserver/firefox") is None
    assert f("lscr.io/linuxserver/firefox@sha256:abc") is None
    assert f("nginx") is None and f("") is None
    assert catalog.split_ref("registry.example:5000/team/app:v2") == ("app", "v2")
    assert catalog.split_ref("team/app") == ("app", "latest")


def test_linuxserver_base_name_variants():
    f = catalog.linuxserver_base_name
    assert f("lscr.io/linuxserver/handbrake:latest") == "handbrake"
    assert f("linuxserver/webtop") == "webtop"
    assert f("ghcr.io/linuxserver/kali-linux:rolling") == "kali-linux"
    assert f("docker.io/library/nginx:1.25") is None
    assert f("nginx") is None
    assert f("") is None


def test_browser_features_table():
    # Verified by launching the images — see the table in catalog.BROWSER_FEATURES.
    assert catalog.browser_features("HELIUM_CLI") == {"kiosk": True, "fullscreen": True, "dark": True}
    assert catalog.browser_features("OPERA_CLI") == {"kiosk": True, "fullscreen": True, "dark": True}
    assert catalog.browser_features("VIVALDI_CLI") == {"kiosk": False, "fullscreen": False, "dark": False}
    assert catalog.browser_features("FIREFOX_CLI") == {"kiosk": True, "fullscreen": False, "dark": False}
    # An image with no startup-URL variable isn't a browser at all.
    assert catalog.browser_features(None) == {"kiosk": False, "fullscreen": False, "dark": False}


def test_curated_facts_fallback():
    assert catalog.curated_facts("msedge") == {
        "is_selkies": True, "url_env": "EDGE_CLI", "engine": "chromium", "wayland": None,
    }
    assert catalog.curated_facts("firefox")["engine"] == "firefox"
    assert catalog.curated_facts("webtop")["url_env"] is None
    assert catalog.curated_facts("handbrake") is None
