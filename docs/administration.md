# Administration

Admin users get an **Admin** section in the top navigation with seven tabs:
**Users**, **Sessions**, **Images**, **Zones**, **Storage**, **Audit**, and
**Settings**. All admin endpoints require an admin account; non-admins receive
`403`.

## Settings

**Admin → Settings** edits database-backed runtime settings that apply to **newly
started** workspaces (no restart needed). Existing running workspaces keep the
limits they started with.

| Setting | Default | Effect |
|---|---|---|
| **Default CPU limit (cores)** | `0` (unlimited) | Caps each new workspace container's CPU; fractions allowed. |
| **Default memory limit (MB)** | `0` (unlimited) | Caps each new workspace container's RAM. |
| **Process limit (pids)** | `8192` | Caps processes + threads per workspace container (a fork bomb otherwise exhausts the host). `0` = unlimited. |
| **Workspaces per account** | `0` (no limit) | How many workspaces each account may have. Override per account under Admin → Users. Admins are never limited. |
| **Require two-factor sign-in for every local account** | off | Every local account without a second factor sets one up at its next sign-in. |
| **LAN networks** | `10.0.0.0/8, 192.168.0.0/16, fc00::/7, fe80::/10` | Where **Local network only** accounts may be used from. See [Authentication](authentication.md#local-network-only-accounts). |
| **Trusted proxies** | _(none)_ | Proxies or tunnels in front of Cove's Traefik, skipped to find each visitor's address (rate limits, audit log, LAN-only). |
| **Running at once per account** | `0` (no limit) | How many of an account's workspaces may run at the same time (one that's starting counts; one that's stopping or in error doesn't, and one in error only comes back on its own while there's room). Override per account under Admin → Users. |
| **Max runtime (hours)** | `24` (`0` = unlimited) | Running workspaces older than this are auto-stopped. |
| **Force-disable sudo** | off | Applies `no-new-privileges` to **all** workspaces, overriding the per-launch "Allow sudo". |
| **GPU acceleration** (master toggle) | off | Allows workspaces to use host-GPU hardware video encode (each workspace must still opt in, and needs Wayland streaming). See [Workspaces → GPU acceleration](workspaces.md#gpu-acceleration). Remote zones inherit this and the two GPU settings below unless their own zone settings override them. |
| **GPU render node** | `/dev/dri/renderD128` | DRI device bind-mounted for GPU workspaces. Change only on multi-GPU hosts. |
| **GPU render group GID** | `992` | Group added so the workspace can open the render node. **Fallback only** — Cove auto-detects the node's real group on each host at launch; set this if detection can't run. |
| **Docker-in-Docker** (master toggle) | off | Allows workspaces to run a **privileged** nested Docker daemon — effectively **host root** for whoever holds it. A non-admin account must additionally be granted *Allow Docker-in-Docker* under [User management](#user-management); each workspace still opts in. A remote zone must also be opted in under **Admin → Zones → Settings** (see [Zones](zones.md#gpu-and-docker-in-docker-per-zone)). |
| **DinD image** | `docker:dind` | Image the per-workspace Docker-in-Docker sidecar runs (multi-arch). Shown only while the master toggle is on; blanking it restores the default. |
| **LAN access** (master toggle) | off | Allows workspaces to reach the LAN directly (each workspace must still opt in). |
| **Allowed LAN subnets** | _(empty)_ | IPv4 CIDRs reachable when LAN access is on. Invalid entries are dropped; bare IPs become `/32`. |
| **Tailscale sidecar image** | `tailscale/tailscale:latest` | Image used for the Tailscale sidecar (pin a tag/digest). |
| **Gluetun sidecar image** | `qmcgaw/gluetun:latest` | Image used for the Gluetun VPN sidecar. |
| **Trash retention (days)** | `30` (`0` = keep until emptied) | How long soft-deleted files stay in the file-browser trash before an hourly sweep purges them for good. Applies from the moment an item is trashed. |

> The Docker-internal range (`172.16.0.0/12`) and cloud-metadata range
> (`169.254.0.0/16`) are **always** blocked regardless of the LAN subnet list.

The page also shows a **read-only summary** of the env-configured settings
(domain, cookie-secure, token lifetimes, upload limit, timezone, OIDC status, DB
encryption, …) so you can confirm what the running process loaded. Secrets are
reported only as present/absent — never shown.

## User management

**Admin → Users** lists every account.

- **Create** — username + password (+ optional admin). Username rules: 1–64 chars of `[a-zA-Z0-9._-]`, not `.`/`..`; password ≥ 8 chars. Disabled in [OIDC-only mode](authentication.md#oidc-only-mode).
- **Edit** — rename, toggle admin, or reset the password. Notes: you **cannot demote the last admin**; passwords can only be set on **local** accounts (not SSO); a password reset invalidates that user's existing sessions.
- **Delete** — removes the account and background-stops all of that user's running workspaces. You can't delete your own account.

- **Allow Docker-in-Docker** (per user, off by default): lets the account enable
  Docker on its workspaces once the deployment-wide toggle is on. Because the
  nested daemon is privileged, treat this grant as handing out root on the host.
  Admins have it implicitly.
- **Limit to specific zones** (per user, off by default): restrict the account
  to the zones you tick, Local included, for example to keep a LAN zone for
  yourself. The account's zone pickers offer only those zones, and launching,
  starting, cloning or migrating a workspace anywhere else is refused, as is
  adding files to another zone's storage (upload, copy; the account can still
  download and delete what it has there). Errors never name a zone the account
  can't use. That
  applies even when an admin acts on the account's workspace, because the
  limit follows the workspace's owner. Existing workspaces on a zone the
  account loses are kept, but can't start until migrated to an allowed zone.
  Ticking no zones leaves the account unable to run any workspace. Admins
  always have every zone. The **Zones** column in the list shows each
  account's limit.
- **Require two-factor sign-in** (per user, local accounts): the account sets
  up an authenticator app or a passkey at its next sign-in. The list shows
  **2FA** once it has one (or **2FA pending**), and **Reset 2FA** removes
  them for a user who lost their phone or key. See
  [Authentication → Two-factor sign-in](authentication.md#two-factor-sign-in).
- **Local network only** (per user, off by default): the account can only be
  used from the LAN networks set under Settings → Sign-in. See
  [Authentication → Local network only accounts](authentication.md#local-network-only-accounts).
  The list shows **LAN only** next to the role.
- **Workspace limits** (per user): how many workspaces the account may have,
  and how many may run at once. Leave a field empty to follow the default from
  Admin → Settings, enter `0` for no limit, or a number to cap it. Past the cap,
  launching, cloning or starting another workspace is refused with a message
  saying which limit was hit; existing workspaces are never removed. The
  dashboard shows the account "2 of 3 running" and disables **Launch** when it
  has all the workspaces it may. Admins are never limited, and an admin can
  still start a user's workspace past that user's limit.
- **Workspace** (sign-in workspace): the workspace the account opens right
  after it signs in, on any browser or thin client, started first if it's
  halted. Pick one of the account's workspaces, or **New workspace…** to create
  one for it (name, image, and a zone the account may use; it's created under
  the account, started right away with the default launch options, and isn't
  held to the account's workspace limits). With **Lock it**, the user can't
  change the choice in Preferences or delete that workspace; without it, it's a
  starting point they can change. The list shows **sign-in workspace** or
  **locked to a workspace** next to the role. Deleting the workspace clears
  the choice, lock included. An account's sign-in workspace comes before a
  thin client's **After sign-in** setting.
![Admin → Users: alice and carol with 2FA set up and a Reset 2FA button, bob limited to the Local zone, lanuser marked LAN only](../screenshots/admin-users-2fa.png)

- Usernames may not begin with `.`, `_` or `cove-` — those prefixes name Cove's
  own directories under the storage root.


## Image catalog

**Admin → Images** manages the images users can launch. Cove discovers what it
can run from LinuxServer.io: every image built on their Selkies base (desktops,
single-app images and browsers; about 96 images, 117 entries with the webtop
variants), with names, descriptions, categories, logos and architectures.

### How the catalog stays current

- **Sync** reads the LinuxServer API, then checks each image's build files on
  GitHub (whether it's Selkies-based, its start-URL variable, Wayland support,
  browser engine). Those checks are cached per image and repeated only when the
  image's upstream version changes (or after 7 days), so a sync normally takes
  about a second.
- Sync runs **on a schedule** (default every 24 h; ⚙ catalog settings, 0 = off)
  and on **Sync now**. The status line shows when it last ran, when it runs
  next, and any error. A failed or partial upstream answer (API down, or fewer
  than half the images it saw last time) changes nothing.
- Sync **refreshes the images you have**: name, description, logo, category,
  type, port, start-URL variable and detected capabilities follow upstream.
  New upstream images don't appear by themselves: **Browse catalog** shows a
  **New** badge and a count. Set **Auto-add** in catalog settings to add new
  ones automatically (enabled, or disabled for you to review).
- Nothing is ever deleted or disabled by a sync. An image upstream removes or
  deprecates gets a **removed upstream** / **deprecated** badge and keeps working
  until you remove it.
- The first sync of a new install adds the featured set (webtop and Kali
  variants, the main browsers, a dozen apps).

### Your edits and conflicts

Fields you change in **Edit** are marked *edited* and a sync leaves them alone.
If upstream later changes a field you edited, the image shows a **conflict**
badge: open it to compare your value with upstream's and **Use upstream** (the
field follows upstream again) or **Keep mine**. **Reset to upstream…** in catalog
settings drops every edit on catalog images at once. Images you added yourself
(**Add custom image**) are never touched by a sync.

### Capabilities

Each image records what it can do, and the launch and edit dialogs only offer
those options: **Start URL** (and the browser's **Kiosk**, **Full-screen** and
**Dark** options), **Wayland**, **proot-apps/AppImages**, **Install packages**,
**sudo/SSH key**, **Docker**, **GPU**, **browser lock** and **shared profile**.
Defaults come from the image type and what sync detected (for example Zen and
Mullvad Browser have no start-URL hook, so they launch without a URL field;
Firefox-based browsers offer kiosk only). In **Edit → Capabilities** each one is
*Default* (shows the detected or type value), *On* or *Off*. On is locked where
it can't work (a start URL needs a start-URL variable; GPU needs Wayland).

### Browse catalog, hiding and deleting

**Browse catalog** lists everything Cove can run, with search, type and
category filters, and **Add** / **Add disabled** per image (desktop variants are
picked from one card). **Hide** keeps an image out of the list and out of
auto-add.

- **Disable** keeps an image in Admin → Images but hides it from users.
- **Delete** removes it and **hides its catalog entry**, so a sync never brings
  it back. To restore it: Browse catalog → **Show hidden** → **Add**.
- **Delete downloaded image only** frees the disk but keeps the entry. An image
  in use by a workspace can't be removed (`409`).

### The table

Search, filter by type, category or status (**Update available**, **Needs
attention** for conflicts and removed/deprecated images), and select rows for
bulk **Enable / Disable / Update / Delete**. Webtop's variants are grouped under
one collapsible row. Per zone, Cove checks the downloaded images against the
registry after each scheduled sync (or **Check for updates**); outdated ones
show **update available**, and **Update all outdated** pulls them in the
background.

> Newly started workspaces always pull the latest image first, so pulling
> ahead of time is mostly useful to pre-warm an image.

## Live sessions

**Admin → Sessions** shows **all** workspaces across **all** users that are
`running`, `creating`, or `stopping` — name, status, image, and start time. Use
**Kill** to stop and remove any session. (The regular dashboard only ever shows a
user their own workspaces, even for admins; this tab is the cross-user view.)

## Zones

**Admin → Zones** registers and manages the remote Docker hosts workspaces can run
on: mint an enrollment token, edit a zone's endpoint, rotate its mTLS client cert,
update its agent in place, or delete it. Full details — the enrollment flow, the
agent stack, and per-zone troubleshooting — are in [Zones](zones.md).

## Storage

**Admin → Storage** shows disk usage per zone (the control plane is listed as
**Local**), so you can see what is filling a host before containers stop starting
and streams begin to drop. Each zone card shows:

- **Host disk** — a used/total bar with free space, tinted amber past 80% and red past 90%. Unavailable on nodes that don't report it.
- **Docker breakdown** — a `docker system df`-style table of **Images**, **Containers**, **Local Volumes**, and **Build Cache**, each with active/total item counts, size, and reclaimable bytes.

A zone the control plane can't reach is shown as **Unreachable** with the daemon
error instead of a breakdown. A zone enrolled before disk usage worked on zones
says so instead: re-enroll it (**Admin → Zones → Enroll**, then re-run the
install command on that host) to update its agent stack. **Update agent** isn't
enough, because it replaces only the agent container, not the stack around it.

Two prune actions reclaim Docker disk on a zone (both confirm first):

| Action | Removes | Notes |
|---|---|---|
| **Prune** | Dangling (untagged) images + the build cache. | Running workspaces and their data are unaffected. |
| **Deep Prune** | **All** unused images (any image no container references) and **every** stopped container, plus the build cache. | Those images have to be re-pulled or rebuilt on next use, which is slow. |

> Named volumes — where workspace data lives — are **never** pruned. They are
> reported in the breakdown for visibility only, marked *(not pruned)*.

Each prune reports the bytes reclaimed and is recorded in the audit log as
`admin.storage.prune`. To reclaim space by removing a specific image instead, use
[Admin → Images](#image-catalog).

## Audit log

**Admin → Audit** shows the most recent **200** audited actions — timestamp,
user, action, detail, and client IP. Recorded actions include:

- **Auth:** `setup`, `login.success`, `login.fail`, `login.oidc`, `logout`, `stream.deny`.
- **Workspaces:** `workspace.launch`, `workspace.clone`, `workspace.update`, `workspace.stop`, `workspace.start`, `workspace.delete`, `workspace.migrate`.
- **Files:** `files.upload`, `files.delete`, `files.copy`, `files.move`, `files.trash`, `files.restore`, `files.purge`.
- **User secrets:** `user.tailscale.create` / `.update` / `.delete`, `user.gluetun.create` / `.update` / `.delete` (detail: profile name), `user.ssh.upload`, `user.ssh.generate`, `user.ssh.clear`.
- **Admin:** `admin.user.create`, `admin.user.update`, `admin.user.delete`, `admin.session.kill`, `admin.settings.update`, `admin.storage.prune`.
- **Zones:** `admin.zone.create`, `admin.zone.update`, `admin.zone.delete`, `admin.zone.enroll_token`, `admin.zone.rotate_cert`, `admin.zone.update_agent`.

The view shows the latest 200; there is no automatic pruning of the underlying
table.

## SPA routes

For reference, the admin views live at:

```
/app/admin/users      /app/admin/sessions    /app/admin/images
/app/admin/zones      /app/admin/storage     /app/admin/audit
/app/admin/settings
```

These are guarded — non-admins are redirected to `/app`. The full route list is in
[API reference → SPA routes](api-reference.md#spa-routes).
