# Cove — Thin clients

A **thin client** is a small machine whose whole job is to show Cove: it boots
straight into a locked-down, full-screen browser on the Cove dashboard, and you
manage it from **Admin → Thin clients**. Sit down, sign in, and carry on in the
workspace you started somewhere else. Walk away, and it shows a screensaver,
darkens its screen and signs you out of *that screen* on its own.

Each thin client runs Debian, sway (a Wayland compositor whose only key bindings
are the volume keys, so there's nothing to escape to) and Chromium in kiosk mode, plus the small Cove
thin client agent. The agent **dials out** to Cove over HTTPS, the same way a
browser does, so a thin client needs no open port and no network setup beyond
reaching Cove.

```
  thin client (Debian)                                   Cove
 ┌──────────────────────────────────┐                ┌─────────────────────┐
 │ tty1 autologin → sway (no keys)  │                │ SPA + API           │
 │   └ Chromium --kiosk  ───────────┼─── HTTPS ─────▶│ (normal sign-in,    │
 │       wiped profile per session  │                │  device-scoped      │
 │       URL allowlist: Cove only   │                │  sessions)          │
 │ cove-thin-client agent (root) ───┼─── HTTPS ─────▶│ /api/thin-client/*  │
 │   idle · display · updates       │  long-poll,    │ policy · commands   │
 │   commands · self-update         │  outbound only │ agent file + sha256 │
 └──────────────────────────────────┘                └─────────────────────┘
```

---

## 1. What you need

- **Hardware**: anything that runs Debian and a browser well. An ex-office
  thin client (Dell Wyse 5070, HP t630/t640, Fujitsu Futro) or a mini PC is
  ideal; x86-64 is what's tested. Hardware video decode (most Intel/AMD iGPUs)
  keeps streams smooth.
- **Debian 12 (bookworm) or 13 (trixie)**, freshly installed. The netinst image
  with only *standard system utilities* selected is enough: no desktop. Or let
  the [install USB](#3-the-install-usb) do the Debian install for you.
- The machine must reach Cove's URL over HTTPS. A self-signed or private-CA
  certificate works too (see [Private certificates](#9-private-certificates)).
  Cove refuses to hand out an install command for a plain `http://` address:
  the device installs and updates a root agent from Cove, and over http
  anything on the network path could swap it. (`COVE_THIN_CLIENT_ALLOW_HTTP=true`
  lifts this for a throwaway test setup only.)

## 2. Set one up (Debian already installed)

1. **Admin → Thin clients → Add Thin Client.** Give it a name ("Workbench",
   "Rack") and, optionally, a location.
2. Cove shows an **enrolment code** (`XXXX-XXXX-XXXX-XXXX`) and an install
   one-liner. The code works **once**, and expires after 1 hour by default (24
   hours or 7 days if you choose, for example for an install USB).

   <img src="../screenshots/thin-client-enroll.png" width="60%" alt="The Enroll dialog: a one-time code valid for 1 hour, the install one-liner pinned to Cove's certificate, and Copy command and Copy code buttons" />

3. On the machine, as root:

   ```bash
   curl -fsSL "https://cove.example.com/thin-client/install.sh?code=XXXX-XXXX-XXXX-XXXX" | sudo bash
   ```

It takes a few minutes. When it finishes, the console switches to the kiosk and
the card in Cove goes **online**.

What the installer does:

| Step | Detail |
|---|---|
| Enrol | Swaps the code for a long-lived device token, stored root-only in `/etc/cove-thin-client/device.token`. Only its sha256 is kept in Cove. |
| Agent | Downloads the agent from Cove and checks its sha256, into `/usr/local/lib/cove-thin-client/agent.py`. |
| Packages | sway, swaybg, chromium, grim, PipeWire, ddcutil, unattended-upgrades, plymouth, VA-API drivers, fonts. |
| Kiosk user | `kiosk`: a locked password, auto-logged-in on tty1 only, which runs sway and nothing else. |
| Lockdown | sway without XWayland and with no key bindings except volume up, down and mute, with `Ctrl+Alt+F<n>` console switching disabled. No spare consoles (`NAutoVTs=0`). A managed Chromium policy blocks every URL except Cove's own. |
| Boot | A Cove boot splash, a 1-second GRUB menu, and a capped journal. |
| Service | `cove-thin-client.service` (the agent). Chromium runs in its own transient unit, `cove-browser`; the screensaver is a second one, `cove-screensaver`, with its own profile and no network. |

Re-running the installer with a new code is safe: that's also how you
**re-enrol** a device (Admin → … → *Re-enroll*). Using a new code replaces the
device's token, so the old install stops working.

## 3. The install USB

For a machine without Debian (or to rebuild one from scratch), build an install
image once and reuse it:

```bash
thinclient/iso/build-iso.sh --cove-url https://cove.example.com \
  --keymap gb --timezone Europe/London --ssh-key ~/.ssh/id_ed25519.pub
sudo dd if=cove-thin-client.iso of=/dev/sdX bs=4M conv=fsync status=progress
```

It downloads the current official Debian netinst image (and verifies its
sha256), then adds one boot entry at the top of the menu: **Install Cove thin
client (ERASES THE DISK)**. That entry installs a minimal Debian unattended on
the first disk that isn't the USB stick. Then, on first boot, the console asks
for Cove's address (prefilled) and an enrolment code, and runs the installer
above. Debian's own menu entries are left as they are, and still ask before
they touch a disk.

| Option | |
|---|---|
| `--cove-url` | Required, and must be `https://` (use `--ca-file` for a self-signed Cove). Prefilled on first boot. |
| `--code` | Bake in an enrolment code (mint it with a 7-day lifetime). First boot then needs no typing. If the code has expired or been used, first boot asks for a new one. |
| `--ssh-key` | Installs SSH with key-only logins for the `coveadmin` account. |
| `--password` | Password for `coveadmin` (sudo). Generated and printed if omitted. |
| `--keymap`, `--timezone`, `--locale`, `--hostname` | Install settings. The keymap also becomes the kiosk's keyboard layout. |
| `--ca-file` | Cove's certificate, if it isn't publicly trusted (see [Private certificates](#9-private-certificates)). |
| `--iso` | Use a netinst image you already have. |

The script needs `xorriso`, `curl` and `openssl`. Without them it runs itself
in a `debian:trixie` container (Docker).

> **Treat a baked-in code like a password** until it has been used: anyone who
> boots the stick before you can enrol their machine in its place. Leave
> `--code` out for a stick you keep around.

First boot never drops to a shell: with no network it offers **Retry** or
**Power off**, and it accepts only an `https://` address.

## 4. Managing thin clients

![Admin → Thin clients: a device waiting to enrol and two online kiosks with their screenshots, session, screen, display, audio, system and agent](../screenshots/thin-clients.png)

Each card in **Admin → Thin clients** shows the last screenshot, whether the
device is online, who is signed in, whether the screen is on (and how long it
has been idle), the monitor and mode, the OS with pending updates or a needed
reboot, and the agent version. A device that misses a few check-ins shows
**offline**. Commands queued for it then run when it comes back.

The card reports **on** or **off** only when all active Sway outputs agree.
If they disagree or power cannot be read, the card shows **unconfirmed** and
offers both **Wake** and **Sleep**. **Wake requested** and **Sleep requested**
mean the agent accepted the request, not that power changed. The agent gives
Sway two seconds to settle before retrying, at most twice, even across
reconnects. A persistent mismatch appears under **Error**.

| Action | What it does |
|---|---|
| **Wake / Sleep** | Turn the screen on, or off until someone touches it. |
| **Sign out** | Ends the session on that screen only, and resets its browser. |
| **Screenshot** | Captures the screen now (scaled down above 2000 px wide). While the screensaver is up, that's the screensaver. |
| **Identify** | Shows a banner with the device name and address for 15 s. |
| **Restart browser** | Fresh browser on a wiped profile (signs out). |
| **Keep awake for 2 hours** | Treat the device as active, for example during a film. |
| **Update system now** | `apt-get update && full-upgrade && autoremove`; the output is in *Activity*. |
| **Agent logs / System warnings** | The agent's, browser's and screensaver's journal, or this boot's warnings. |
| **Reboot / Power off** | After a confirmation. |
| **Activity** | The last 50 commands, with their output. Commands from Home Assistant show as `integration:<token name>`. |

Click a screenshot to see it full size, and take a new one from there.

<img src="../screenshots/thin-client-screen.png" width="80%" alt="A thin client's Screen dialog: the full-size screenshot of an XFCE desktop streamed from Cove, with Take a new one" />

Home Assistant can show these devices and drive most of these actions, plus
volume and mute. See [Home Assistant](home-assistant.md).

### On the screen itself

The stream page's top bar on a thin client has controls for that device, so a
stuck screen can be sorted out from where you're sitting:

- **Restart browser** (amber ↺), for everyone signed in there. The same as the
  admin action: a fresh browser on a wiped profile. It asks first, since the
  stream disconnects and you're signed out of this screen; the workspace keeps
  running, so sign in again to carry on. It shows in the audit log as
  `thin_client.on_screen_command`, then `thin_client.browser_reset
  (on_screen)`.
- **The thin client menu** (a monitor with a cog), for admins only. It shows the
  device's name, whether its agent is online, its OS, pending updates and
  whether a reboot is needed (a dot on the button means one of those last two).
  - **Update system** runs *Update system now* without a confirmation: the
    screen stays usable, and a message says when it's done (and whether a
    reboot is needed to finish).
  - **Reboot** asks first, since it disconnects the stream and signs you out.
    It's disabled while an update runs, so a reboot can't cut an upgrade off
    halfway.

Other browsers never get these, admin or not: Cove only accepts them from a
browser bound to the device (its `cove_tc` cookie) whose session was also
started on that device. Asking again for something already queued returns the
queued command rather than running it twice. If the agent is offline, the
confirmation says so, and the command runs when it's back.

### Settings

<img src="../screenshots/thin-client-settings.png" width="60%" alt="A thin client's settings dialog, Display tab: screen-off idle time, on-hours, audio keeps it awake, rotation, scale, brightness and volume" />

Changes apply within seconds on an online device, and when it next checks in
otherwise.

**Display**

- **Screensaver after** N idle minutes (default 5, or never): a Cove screen on
  which everything keeps moving, so nothing burns in. It covers whatever the
  browser shows (sign-in page, dashboard, stream, *LINK DOWN*) without touching
  it: the session, the stream and a half-filled form are still there afterwards.
  Any key, click, mouse move or touch dismisses it, and that first input isn't
  passed on to the page. It works without a connection to Cove and names no
  user, workspace or device.
- **Screen off after** N idle minutes (default 15, or never). If this is due at
  or before the screensaver, the screensaver never shows; the dialog says so.

  Idle means the same for both: no keyboard, mouse or touch input. The agent
  monitors the kernel and Sway, so a Wayland virtual keyboard or pointer
  (for example, lan-mouse) also wakes the screen and resets idle sign-out.
- **On hours**: outside this window (device local time, may wrap midnight)
  the screen goes dark after a single idle minute, without a screensaver.
- **Playing audio keeps it awake**: films and music count as activity, so
  neither the screensaver nor screen off starts.
- **Rotation**, **scale**, **brightness** (a laptop backlight, or the monitor
  itself over DDC/CI) and **volume** (up to 150%; above 100% amplifies, which
  small monitor speakers often need). Rotation and scale persist across
  reboots. Brightness and volume are set when you change them.

The keyboard's **volume keys** (up, down, mute) work on the device, up to 150%.
A device's speakers start at 100%; Debian's default of 40% is far too quiet.
The card shows the current volume, and whether it's muted.

**Session**

- **Sign out after** N idle minutes. The device resets its browser on a wiped
  profile, which signs whoever was using it out **of that screen only**. Their
  other browsers, like the upstairs desktop where they started the workspace,
  stay signed in. The workspace itself keeps running.
- **Longest session**: a hard cap on how long a sign-in on this screen lasts,
  however busy it is. Cove enforces it, not the device.
- **After sign-in**: show the dashboard; open the workspace if exactly one is
  running (the "start upstairs, carry on downstairs" case); or open a **pinned
  workspace**. A pinned workspace opens only for its owner, and is started first
  if it's halted. An account with a **sign-in workspace** of its own
  (Preferences, or set by an admin in Admin → Users) gets that one instead, on
  every screen; this setting covers everyone else.

**Browser**

- **Extra allowed hosts**: by default Chromium can only open Cove, your OIDC
  provider, and the workspace domain. Add hosts this screen may open directly,
  one per line (`kvm.lan`, `*.docs.example.org`). Prefer reaching such things
  *through* a Cove workspace (see [Recipes](#8-recipes)): that keeps Cove's
  sign-in, timeouts and audit log in front of them.
- **Colour scheme for web pages** (default **dark**): what pages such as your
  OIDC provider's sign-in page see as the user's preferred scheme. A kiosk has
  no desktop setting to follow, so without this Chromium tells pages "light".
  It takes effect when the browser next starts: at once if nobody is signed
  in, otherwise at the next sign-out.

**Updates**

- **Install updates every night** in the **maintenance hour**, skipped while
  someone is signed in. Debian's unattended security upgrades run regardless.
- **Reboot when an update needs it**: only in the maintenance hour, and never
  while someone is signed in.

The **agent** updates itself: whenever the agent file Cove serves changes (a
Cove upgrade), each device downloads it, checks the sha256 and restarts the
agent in place. The browser keeps running, so nobody is signed out.

## 5. Sessions and sign-out

Sign-in on a kiosk asks for the username first, then the password or a USB
security key. See [Authentication → Two-factor sign-in → On a thin
client](authentication.md#on-a-thin-client).

Signing in on a thin client is ordinary Cove sign-in (local or OIDC/SSO). What
differs is that the session belongs to the **device**:

- When Chromium starts, the agent asks Cove for a one-time ticket and opens
  `/thin-client/bind?ticket=…`. That sets an httpOnly cookie naming the device.
  The device token itself never enters the browser. A browser that fails to
  bind is restarted. The page fails closed and never falls back to an unscoped
  login: a browser whose binding is revoked, expired or whose device is gone
  can't sign in at all ("This screen's thin client binding has expired") until
  the agent restarts it with a fresh one.
- The binding lasts far longer than any session, and Cove re-binds a device
  nobody is using once a week, so it never lapses under a kiosk.
- Every token minted in that browser carries the device's id and the time the
  sign-in started, and so do the stream cookies of workspaces opened there.
  Cove accepts them only while the device is enrolled, until the device is
  signed out, and never past the **longest session** cap.
- When the cap passes, the device is signed out like any other way: Cove
  revokes its tokens and tells it to restart the browser on a wiped profile
  (`thin_client.session_cap` in the audit log). *Cove default* means Cove's
  normal sign-in lifetime (`COVE_REFRESH_TOKEN_DAYS`, 7 days), never "forever".
- Signing out there, by the idle timeout, the SPA's *Log out*, an admin's
  **Sign out**, or deleting the device, revokes that device's sessions and
  nothing else. A normal *Log out* elsewhere, **Users → Revoke sessions**, an
  admin's password or 2FA reset, or deleting the user, still signs the user
  out everywhere, and every thin client they're signed in on restarts its
  browser on a wiped profile too.
- Every sign-out also wipes the browser profile, so nothing (cookies, stream
  tokens, cached pages) is left for the next person.
- The idle timeout also wipes a browser someone used without a Cove session
  coming of it, for example an SSO sign-in abandoned at the identity provider:
  the provider's cookie would otherwise sign the next person in as them.

Idle sign-outs appear in the audit log as `thin_client.idle_signout`, other
browser resets with someone signed in (a *Restart browser* command, a rebind)
as `thin_client.browser_reset` with the reason, and the session cap as
`thin_client.session_cap`. Logging out on a kiosk appears as
`logout.thin_client`.

## 6. Updates in detail

| What | How |
|---|---|
| Agent | Automatic, from Cove (sha256-checked, parsed before it's swapped in, rolled out on the next check-in). |
| Missing packages | A newer agent that needs a package installs it on start. |
| Debian security updates | `unattended-upgrades`, daily. |
| Everything else | Nightly in the maintenance hour (if enabled), or **Update system now**. |
| Reboots | In the maintenance hour if allowed, or **Reboot**. |

## 7. Security model

- **No inbound exposure.** The agent only makes outbound HTTPS requests to Cove:
  a long-poll check-in about every 25 s, plus command results and screenshots.
- **The device token** is a random bearer token, stored root-only, and only as a
  sha256 in Cove. Deleting a device in Cove, or re-enrolling it, kills it at once.
- **Commands are a fixed list** (the table above). Their arguments are validated
  on both ends, and there is no "run this shell command".
- **Trust runs one way: Cove is trusted with root on its thin clients.** The agent
  self-updates from Cove, so whoever controls your Cove server can change what
  runs on them. That is the point of "updatable from Cove", and the same trust
  you already give Cove over its zones. To pin a device's agent, set
  `"allow_agent_update": false` in `/etc/cove-thin-client/config.json`. Cove can
  then still manage it, but not replace its code.
- **The agent never acts as root inside the kiosk user's home.** The NSS
  database is written as the `kiosk` user, and files the agent writes there are
  replaced without following symlinks, so code running as `kiosk` (a browser
  exploit) can't turn the agent into a way to root.
- **The kiosk is for honest users.** No key bindings beyond volume, no consoles, URL
  allowlisting and no DevTools stop casual escapes. Someone with physical access
  and time can still boot other media or enter GRUB's recovery mode. Set a BIOS
  password and boot order if that matters where the device sits.
- **Screenshots** are admin-only, taken only on request, and kept as the single
  latest one per device.

## 8. Recipes

**Workbench (videos, specs, printing, music)**: *After sign-in* = open the
running workspace; *Sign out after* 60–120 min; *Playing audio keeps it awake*
on; *Screen off after* 15 min. Start a workspace upstairs, walk down, sign in:
it opens on its own. Use **Keep awake for 2 hours** for a silent film.

**Server rack terminal**: *Screen off after* 2 min (so no screensaver); *Sign out after* 10 min;
*Longest session* 1 hour; *On hours* empty.

**KVM console on the rack**: launch a **browser workspace** pointed at your KVM's
web UI (kiosk mode, with LAN access allowed for that workspace in its network
settings). Then set the rack thin client's *After sign-in* to **Open a pinned
workspace**. The KVM stays behind Cove's sign-in, timeouts and audit log. The
cost is streaming video twice (KVM, then workspace, then thin client), which is
fine for a console. If you'd rather open the KVM directly on the thin client,
add its host under **Extra allowed hosts**. It is then reachable without Cove.

## 9. Private certificates

If Cove's certificate isn't publicly trusted (self-signed, or from your own CA),
point `COVE_THIN_CLIENT_CA_FILE` at a PEM file holding it. The
[LAN TLS setup](deployment.md) (`docker-compose.lan-tls.yml`) already does this
with `certs/cove.crt`. For a private CA, put the CA and the server certificate
in the file. Cove then:

- **Pins the key in the one-liner.** The install command becomes
  `curl -fsSLk --pinnedpubkey "sha256//…" "…/install.sh?code=…" | sudo bash`.
  `-k` only skips the CA check; curl still refuses any server whose key doesn't
  match the pin, so even the first download is verified.
- **Ships the certificate in the install script.** The script adds it to the
  device's trust store before enrolling. The agent also copies it into the kiosk
  browser's own trust store, because Chromium on Linux doesn't read `/etc/ssl`.

For the install USB, pass the same file with `--ca-file certs/cove.crt`.

Without the setting, the installer fails at *Enrolling* with
`CERTIFICATE_VERIFY_FAILED`. The code isn't used up by that failure, so set the
variable, restart Cove, and run the new install command.

## 10. Troubleshooting

| Symptom | Check |
|---|---|
| Install was interrupted (reboot, dropped SSH) | Once enrolled, the agent is enabled before the long package step: reboot and it finishes the setup by itself, or run `python3 /usr/local/lib/cove-thin-client/agent.py install` as root. No new code is needed. |
| Card stays **pending** | The installer never reached `/api/thin-client/enroll`. Run it again with a fresh code and read its output. |
| **offline** | `systemctl status cove-thin-client`, then `journalctl -u cove-thin-client -e`. Is Cove's URL reachable from the device? |
| Kiosk shows **LINK DOWN** | The device can't reach Cove. It retries, and switches to Cove by itself once Cove is reachable. |
| Kiosk shows **DEVICE REVOKED** | The device was deleted or re-enrolled elsewhere. Mint a code and re-run the installer. |
| **BINDING FAILED** | A launch ticket expired or was reused. The agent restarts the browser. If it repeats, check the device clock and the agent log. |
| Black screen, card says *no session on screen* | sway didn't start: `journalctl -t cove-session -b`. Common causes are GPU drivers and a missing `/dev/dri`. |
| Card says **no audio output**, volume keys do nothing | PipeWire found no sound card to play through and fell back to a silent dummy output. On a VM, the sound device needs an audio backend: in Proxmox, set the Audio Device (Intel HDA) backend driver to **spice**, then stop and start the VM. Check with `cat /proc/asound/cards` and `dmesg \| grep -i codec` ("no codecs found" means no backend). |
| The screensaver doesn't show | *Screen off after* is due at or before it, it's outside the on hours, or audio is playing. If it failed to start or crashed, the card shows `screensaver: …`, and the device tries again after the next input. Its messages are in **Agent logs**. |
| Brightness does nothing | The monitor may not support DDC/CI (often a menu option), or the cable or adapter drops it. Run `ddcutil detect` on the device. |
| Need a shell | SSH as `coveadmin` (install USB with `--ssh-key`), or boot GRUB's recovery entry. |

Files on the device: `/etc/cove-thin-client/` (config, token, sway config),
`/var/lib/cove-thin-client/` (browser profile, cached policy), and
`/usr/local/lib/cove-thin-client/agent.py`. Run `agent.py status` to print the
config and the cached policy.

## 11. Testing

`thinclient/test/e2e.py` runs the whole flow in containers: a real Cove image,
and a plain Debian 13 container booting systemd. It runs the install one-liner,
the browser binding, a sign-in typed into the kiosk, the idle screensaver,
screen-off and sign-out, commands, rotation, an agent self-update that keeps the browser
running, and revocation. sway runs on a headless output there, so it doesn't
test real displays, DDC/CI, or tty1 autologin.

```bash
docker build -t cove:tc-e2e .
python3 thinclient/test/e2e.py --shots /tmp/tc-shots
```

`thinclient/test/iso_vm.py --work DIR` tests the install USB: it builds an image
pointing at a Cove container, installs it into a QEMU VM unattended, boots it,
and waits for the device to enrol and come online. This covers what the
container test can't: the tty1 autologin and sway on a (virtual) display. It is
slow without KVM.

The agent's unit tests run with `cd thinclient && python -m pytest`.
