"""Fakes for the catalog sync tests: LinuxServer API entries and GitHub raw files."""

from server import catalog_sync

SELKIES_FROM = "FROM ghcr.io/linuxserver/baseimage-selkies:debiantrixie\n"


def lsio(name, *, category="", description=None, version="1.0-ls1", tags=None, deprecated=False,
         logo=None, changelog=None, github_url=None, arches=("x86_64", "arm64")):
    """One image as the LinuxServer API lists it."""
    return {
        "name": name,
        "github_url": github_url or f"https://github.com/linuxserver/docker-{name}",
        "project_url": f"https://example.org/{name}",
        "project_logo": logo if logo is not None else f"https://logo.example/{name}.png",
        "description": description if description is not None else f"[{name.title()}](https://x.org) does things",
        "version": version,
        "category": category,
        "stable": True,
        "deprecated": deprecated,
        "stars": 10,
        "monthly_pulls": 1000,
        "tags": tags if tags is not None else [{"tag": "latest", "desc": "Stable releases"}],
        "architectures": [{"arch": a, "tag": f"{a}-latest"} for a in arches],
        "changelog": changelog or [],
    }


class FakeGitHub:
    """Stands in for catalog_sync._fetch_text: url -> text, None (404), or an
    error for names in ``failing``. Records every url asked for."""

    def __init__(self):
        self.files: dict[str, str] = {}
        self.failing: set[str] = set()
        self.calls: list[str] = []

    def url(self, name, branch, path):
        return f"{catalog_sync.RAW_GITHUB}/linuxserver/docker-{name}/{branch}/{path}"

    def selkies(self, name, cli=None, wayland=False, branch="master", dockerfile_extra="", readme=""):
        self.files[self.url(name, branch, "Dockerfile")] = SELKIES_FROM + dockerfile_extra
        if cli:
            self.files[self.url(name, branch, "root/defaults/autostart")] = f'${{{cli}}} "$URL"\n'
        if wayland:
            self.files[self.url(name, branch, "root/defaults/autostart_wayland")] = "exec app\n"
        if readme:
            self.files[self.url(name, branch, "readme-vars.yml")] = readme
        return self

    def plain(self, name, branch="master"):
        self.files[self.url(name, branch, "Dockerfile")] = "FROM ghcr.io/linuxserver/baseimage-alpine:3.20\n"
        return self

    async def fetch(self, _client, url):
        self.calls.append(url)
        for name in self.failing:
            if f"/docker-{name}/" in url:
                raise catalog_sync.ProbeError(f"HTTP 503 for {url}")
        return self.files.get(url)

    def install(self, monkeypatch):
        monkeypatch.setattr(catalog_sync, "_fetch_text", self.fetch)
        return self


def api(images):
    """A fetch coroutine function for run_sync(fetch=...)."""

    async def _fetch():
        return [dict(i) for i in images]

    return _fetch
