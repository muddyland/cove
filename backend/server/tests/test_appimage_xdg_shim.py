"""The xdg-open shim cove-apps.sh drops into every installed AppImage.

An AppImage's AppRun points LD_LIBRARY_PATH, the GTK/GIO module paths,
XDG_DATA_DIRS and PATH into the extracted app, and everything it starts inherits
that. A link it opened ("Sign in with browser" in Plexamp) started the user's
browser with the app's libraries, so a browser from another build (proot Brave:
"libgpg-error.so.0: cannot open shared object file") died before drawing a
window. The shim sits first on the app's PATH, drops every entry pointing into
the app, and hands the link to the system's xdg-open.

The shim text is embedded in cove-apps.sh (the control plane runs that script's
text over exec), so these tests extract it from there and run it with sh, the
way the app's child process would.
"""

import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "cove-apps.sh"


def _shim_text() -> str:
    lines = SCRIPT.read_text().splitlines()
    start = next(i for i, line in enumerate(lines) if "<<'COVE_XDG_SHIM'" in line)
    end = next(i for i in range(start + 1, len(lines)) if lines[i] == "COVE_XDG_SHIM")
    return "\n".join(lines[start + 1 : end]) + "\n"


def _app(tmp_path: Path) -> Path:
    """An extracted AppImage with the shim installed, and a fake system xdg-open
    that reports the environment and arguments it was started with."""
    app = tmp_path / "cove-appimages" / "Plexamp-4.50.20-x86_64"
    (app / "usr" / "bin").mkdir(parents=True)
    (app / "usr" / "lib").mkdir()
    (app / "AppRun").write_text("#!/bin/sh\n")
    (app / "AppRun").chmod(0o755)
    shim = app / "usr" / "bin" / "xdg-open"
    shim.write_text(_shim_text())
    shim.chmod(0o755)

    system = tmp_path / "system-bin"
    system.mkdir()
    fake = system / "xdg-open"
    fake.write_text(
        "#!/bin/sh\n"
        'echo "ARGS=$*"\n'
        "for v in PATH LD_LIBRARY_PATH LD_PRELOAD GIO_EXTRA_MODULES XDG_DATA_DIRS APPDIR \\\n"
        "  GDK_PIXBUF_MODULE_FILE KDE_SESSION_VERSION; do\n"
        '  eval "isset=\\${$v+x}"; eval "val=\\${$v-}"\n'
        '  if [ -n "$isset" ]; then echo "$v=$val"; else echo "$v<unset>"; fi\n'
        "done\n"
    )
    fake.chmod(0o755)
    return app


def _run(app: Path, tmp_path: Path, *, appdir: bool = True, system_on_path: bool = True):
    system = tmp_path / "system-bin"
    path = [f"{app}/usr/bin/", f"{app}/usr/sbin/"]
    if system_on_path:
        path.append(str(system))
    path += ["/usr/bin", "/bin"]
    env = {
        "PATH": ":".join(path),
        "LD_LIBRARY_PATH": f"{app}/usr/lib/:{app}/usr/lib/x86_64-linux-gnu/:/opt/keep/lib",
        "LD_PRELOAD": "/usr/lib/selkies_input_interposer.so",
        "GIO_EXTRA_MODULES": f"{app}/usr/lib/x86_64-linux-gnu/gio/modules",
        "GDK_PIXBUF_MODULE_FILE": f"{app}//usr/lib/gdk-pixbuf-2.0/2.10.0/loaders.cache",
        "XDG_DATA_DIRS": f"{app}/usr/share/:{app}/usr/share:/usr/share",
        "KDE_SESSION_VERSION": "6",
        "HOME": str(tmp_path),
    }
    if appdir:
        env["APPDIR"] = str(app)
    # Started through PATH, as the app's process would start it.
    return subprocess.run(
        ["sh", "-c", 'exec xdg-open "$@"', "sh", "https://app.plex.tv/auth#?code=x"],
        env=env, capture_output=True, text=True, timeout=30,
    )


def _report(out: str) -> dict:
    got = {}
    for line in out.splitlines():
        if "<unset>" in line:
            got[line.replace("<unset>", "")] = None
        elif "=" in line:
            k, _, v = line.partition("=")
            got[k] = v
    return got


def _assert_clean(got: dict, app: Path):
    assert got["ARGS"] == "https://app.plex.tv/auth#?code=x"
    # Nothing that points into the app survives ...
    for key in ("PATH", "LD_LIBRARY_PATH", "XDG_DATA_DIRS"):
        assert str(app) not in (got[key] or ""), key
    assert got["GIO_EXTRA_MODULES"] is None
    assert got["GDK_PIXBUF_MODULE_FILE"] is None
    assert got["APPDIR"] is None
    # ... and everything that came from the desktop does.
    assert got["LD_LIBRARY_PATH"] == "/opt/keep/lib"
    assert got["XDG_DATA_DIRS"] == "/usr/share"
    assert got["LD_PRELOAD"] == "/usr/lib/selkies_input_interposer.so"
    assert got["KDE_SESSION_VERSION"] == "6"


def test_links_from_an_appimage_open_with_the_desktop_environment(tmp_path):
    app = _app(tmp_path)
    proc = _run(app, tmp_path)
    assert proc.returncode == 0, proc.stderr
    _assert_clean(_report(proc.stdout), app)


def test_the_shim_finds_its_app_without_appdir(tmp_path):
    """AppRun normally exports APPDIR, but an app started another way may not."""
    app = _app(tmp_path)
    proc = _run(app, tmp_path, appdir=False)
    assert proc.returncode == 0, proc.stderr
    _assert_clean(_report(proc.stdout), app)


def test_the_shim_never_calls_itself_when_the_desktop_has_no_xdg_open(tmp_path):
    app = _app(tmp_path)
    proc = _run(app, tmp_path, system_on_path=False)
    if Path("/usr/bin/xdg-open").exists() or Path("/bin/xdg-open").exists():
        return  # the test host has a real one; nothing to check
    assert proc.returncode == 3
    assert "not available" in proc.stderr


def test_the_driver_installs_the_shim_at_install_and_at_boot():
    """Install writes it into a new app; boot adds it to apps an older release
    installed, so an existing Plexamp is fixed by a restart."""
    text = SCRIPT.read_text()
    install = text[text.index("ai_install() {") :]
    install = install[: install.index("\n}\n")]
    assert 'ai_write_xdg_shim "${dest}"' in install
    boot = text[text.index("boot-proot | boot-appimage)") :]
    boot = boot[: boot.index(";;\n")]
    assert "ai_write_xdg_shim" in boot
    assert boot.index("ai_write_xdg_shim") < boot.index("is_active"), "must not wait on a queued boot task"


def test_shim_is_posix_sh():
    """Workspace images differ (dash on Debian/Ubuntu, busybox on Alpine)."""
    proc = subprocess.run(["sh", "-n", "/dev/stdin"], input=_shim_text(), capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    assert _shim_text().splitlines()[0] == "#!/bin/sh"
