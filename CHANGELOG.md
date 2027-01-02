# Changelog

## Unreleased

- **Thin clients report observed display power.** Wake and Sleep toasts confirm
  the request, not the power change. The card shows unconfirmed power when Sway
  cannot confirm it, and surfaces persistent mismatches. Reconnecting to Sway
  does not restart the retry limit. Operator action: deploy only; devices pick
  up agent 1.2.2 on check-in.
- **Remote input wakes thin clients.** The agent missed virtual keyboards
  and pointers that send input straight to Sway, such as lan-mouse. These now
  dismiss the screensaver, wake a dark screen and reset idle sign-out.
  Operator action: deploy only; devices pick up agent 1.2.1 on check-in.
- **Thin clients show a moving Cove screensaver when idle.** A screen left on
  the sign-in page or the dashboard showed the same picture until it powered
  off, and with *Screen off after: never* it did so for good, which burns in.
  Now a Cove screen on which everything keeps moving covers it after **5 idle
  minutes**, and the monitor still powers off after its own time. Set both per
  device in Admin → Thin clients → Settings → Display (**Screensaver after**,
  next to **Screen off after**); either can be *never*, and if screen off is due
  first the screensaver never shows. The browser underneath isn't touched: the
  session, stream and any half-filled form are still there on wake, and the key
  or click that dismisses the screensaver doesn't reach the page. (A screen that
  went dark without a screensaver wakes as before.) Existing devices get the
  5-minute default too. Operator action: deploy only; each device updates its
  agent (1.2.0) by itself on its next check-in, without a sign-out.

## 1.6.0 — a self-updating image catalog and options that follow each image

- **The image catalog follows LinuxServer by itself, and every option follows
  what the image can do.** Cove used to know 21 LinuxServer images from a list
  in its code, filled the catalog once, and only changed it on a manual Sync;
  upstream publishes 96 images Cove can run. Now:
  - **Discovery:** Cove reads LinuxServer's API and checks each image's build
    files on GitHub (Selkies base, start-URL variable, Wayland, browser engine),
    caching those checks per image version, so a sync takes about a second.
  - **Scheduled sync** (default daily, ⚙ in Admin → Images) refreshes the images
    you have, records **conflicts** when upstream changes a field you edited
    (resolve with *Use upstream* / *Keep mine*), and never deletes or disables
    anything; an image upstream drops shows *removed upstream*. A failed or
    partial upstream answer changes nothing.
  - **Browse catalog** lists everything Cove can run (search, categories, *New*
    badges) to add from; new upstream images can also be auto-added.
    **Deleting** an image hides its catalog entry, so sync doesn't bring it
    back; *Show hidden* restores it.
  - **Update checks** run after each sync for downloaded images: *update
    available* badges and **Update all outdated**.
  - The table gets search, type/category/status filters, bulk enable/disable/
    update/delete, and grouped webtop variants.
  - **Capabilities:** each image records what it supports (start URL, kiosk,
    full-screen, dark, Wayland, proot-apps/AppImages, packages, sudo/SSH,
    Docker, GPU, browser lock, shared profile), detected upstream and
    adjustable per image in Edit. The launch wizard, Edit and the API only
    offer those, so new browsers such as Zen and Mullvad (no start-URL hook)
    launch without a URL field, and Firefox-based ones offer kiosk only.

  Two fixes came with it. **Disabled images vanished from Admin → Images**
  (since 2026-09-16 the page listed only enabled ones), so a disabled image
  looked deleted and Sync couldn't bring it back; the page now lists every
  image. **Edge ignored its start URL**: the image reads `EDGE_CLI`, Cove set
  `MSEDGE_CLI`; the first sync corrects it. Existing images are linked to the
  catalog on the first sync with their names, enabled state and edits kept.
  No operator action: deploy only. The control plane needs outbound HTTPS to
  `api.linuxserver.io` and `raw.githubusercontent.com` (as before for logos)
  and the registry it already pulls from.

- **The Apps dialog describes each app.** Installed proot-apps and the **Add
  apps** catalog (also the launch wizard's Apps step) now look like the image
  picker: icon, display name, the app's id, its category, upstream's
  description, and a link to the app's GitHub repo. The catalog is a card
  gallery with search (name and description) and category filters, and apps
  already in the workspace show as installed instead of selectable again. The
  description and category come from proot-apps' `metadata.yml`. The repo is
  read from the Dockerfile that builds each app: Cove fetches one tarball of
  the proot-apps repo (cached for the process) and keeps a GitHub repo only
  when it is named like the app, so a helper (GIMP's plugin) isn't shown as the
  app. Apps installed from distro packages (Firefox, Blender…) have no repo
  link. No operator action: deploy only (the control plane needs outbound
  access to `codeload.github.com`, alongside the GitHub hosts it already uses;
  without it the repo links are simply missing).

- **Workspace cards show settings as icons, and Edit leaves apps to Actions →
  Apps.** The settings chips on each card (Direct, VPN, Tailscale, Persistent,
  Ephemeral, LAN, sudo, Docker, GPU) are now icon-only, with the name and
  details in the tooltip and a hidden label for screen readers. VPN and
  Tailscale keep the profile name; the Tailscale exit node moved into the
  tooltip. LAN is now cyan and Docker blue, like the coloured network and
  Ephemeral icons. The Edit dialog no longer has the proot-apps picker or the
  AppImage URL box: those are managed from **Actions → Apps**, and Edit now
  leaves the saved app lists alone, so saving it can no longer undo an install
  or removal made there. No operator action: deploy only.

- **Links from AppImage apps open your browser again.** Clicking a link in an
  AppImage app (for example Plexamp's **Sign in with browser**) did nothing when
  the default browser came from another build, such as Brave installed as a
  proot app. The browser inherited the AppImage's own library and module paths
  and died before drawing a window (*"brave: error while loading shared
  libraries: libgpg-error.so.0"*). Cove now puts a small `xdg-open` into every
  installed AppImage that removes the app's paths before handing the link to
  the desktop. It's written at install and update, and at workspace start for
  apps installed earlier, so existing apps are fixed by a restart. Control-plane
  change only: deploy, then restart affected workspaces.

- **Previews and "ready" work again on current LinuxServer images, so new
  workspaces open promptly.** LinuxServer images built since 5 December ship
  Selkies 2.3, a single compiled program that no longer brings the Python
  `websockets` package along, and Cove's frame grabber imported it. Every
  capture died on that import (*"Preview capture failed in cove-ws-N via
  /lsiopy/bin/python (rc=1)"*), so no workspace got its first frame: a launch
  sat on **Starting container…** for the 30-second first-frame wait, then stayed
  unconnectable for the 90-second fallback, and every card showed a blank
  preview. The grabber now speaks WebSocket with Python's standard library, so it
  needs only an interpreter, which both the old and new images have. The stream
  protocol itself is unchanged, and a capture still joins as a viewer, so it
  never takes over the stream of someone who is watching (checked live against
  Selkies 2.3 with a browser connected). Control-plane change only: deploy, no
  agent update or re-enrolment.

### Security and maintenance

- **Frontend build tooling:** Vite 6.4.6 (CVE-2026-140097, critical and in
  CISA KEV: a network-reachable dev server could be made to run injected
  JavaScript), glob 14.0.9 and minimatch 11.0.13 through npm overrides (five
  ReDoS, ignore-bypass and cancellation advisories, among them CVE-2026-140006
  and CVE-2026-137196; the parents pin majors with no fixed release), and
  semver 6.3.2 / 7.8.6 (range-parser ReDoS, CVE-2026-137201). All are
  devDependencies: the image ships the built SPA and never starts the dev
  server, so nothing affected reaches a deployment. This also clears the
  glob/minimatch findings carried since 1.4.0.
- **Library refresh:** every dependency moved to the newest release on its
  current line (no major versions). Backend: fastapi 0.168.3, uvicorn
  0.58.0, SQLAlchemy 2.0.59, pydantic-settings 2.16.4, bcrypt 4.3.0,
  python-multipart 0.0.37, webauthn 3.1.0 (plus test-only httpx2 2.18.1 and
  pytest-asyncio 1.5.0). Frontend: Vue 3.5.48, vue-router 4.6.5, marked
  18.4.2 and the two font packages. No known advisory prompted these; the
  backend suite and the frontend checks pass unchanged.
- **The frontend build moves to Node 24** (the current LTS line), because
  the internal registry's pull policy refuses `node:22-alpine` for a fixable
  critical finding. The image's build stage now runs `npm ci`, so it
  installs exactly the reviewed lockfile instead of re-resolving it. This
  only affects building the image; the runtime image is unchanged.
- An OSV scan of every lockfile at the release finds no open advisories
  (0 of 511 packages).

## 1.5.0 — sign-in workspaces, a safer stream page and security fixes

- **Security: fixes from the post-1.4.0 review.** An external review found one
  critical and several high-severity bugs; all were in released versions.
  - *The file browser could write anywhere as root through a planted symlink
    (critical).* Copy checked the destination name with `exists()`, which is
    false for a dangling symlink, and `shutil.copy2` then followed it: a user
    with a workspace could `ln -s /any/new/path /config/out/x.py` and have
    **Files → Copy** create that file with their content and mode bits, as root
    on the host (another user's home, or the control-plane container, which is
    host root). More generally every file operation checked a path and then
    reopened it by name, so a workspace swapping a folder for a symlink in
    between could read (`/app/data/secret.key`, which signs every token) or
    write outside the user's storage; the regression test reproduces that with
    uploads. `storage_local.py` is rewritten to walk every path from the user's
    storage folder one component at a time with `O_NOFOLLOW` and act only on
    the descriptors it opened: new files and folders are created with
    `O_EXCL` (a planted name gets a ` (2)` suffix instead), copies drop
    setuid/setgid bits, uploads go to a temporary file renamed into place,
    downloads are served from the descriptor that was checked, symlinks are
    copied as links and never followed, and FIFOs and device nodes are never
    opened (a FIFO used to hang a worker). Paths with `..` are now refused
    rather than resolved, and a symlinked folder can no longer be browsed into
    from **Files** (it is listed, as a file). Workspace **Clone** copied the
    home with `shutil.copytree` the same way (racy against a crashed
    workspace's still-running sidecar) and now uses the same walk. Same code
    on zone agents.
  - *Subpath mode sent the viewer's session to the workspace container.* The
    `cove_session` cookie (which the API also accepts as a Bearer token) went
    upstream with every stream request, so a workspace's owner could capture an
    admin's session when the admin opened it. The per-workspace headers
    middleware now removes `Cookie` and `Authorization` after ForwardAuth has
    checked them (and, on a zone, the relayed stream token after the agent's
    ForwardAuth). A workspace app that relies on its own cookies needs
    subdomain mode.
  - *Subpath mode: an admin opening another user's workspace is enforced by the
    server.* The "belongs to another user" warning was only in the app, so a
    link to `/workspace/<id>/` ran that user's page on the app origin with the
    admin's rights. ForwardAuth now refuses a non-owner until they confirm in
    the app (recorded per workspace container, audited as
    `stream.foreign_open`), and refuses every top-level navigation to a stream
    (`Sec-Fetch-Dest: document`): streams load only inside the app's frame.
  - *The zone agent let an updater exec carry its own environment.* The policy
    checked the exec's `Cmd` but not its `Env`, and the recreate's
    `docker compose` reads the host's opt-ins from the environment first, so
    `Env: ["ALLOW_DIND=1"]` turned on privileged containers on any zone. The
    updater now accepts only the exact body an agent update sends: no `Env`,
    `User`, `WorkingDir`, TTY or other options. Agent updates themselves are
    not verified on the zone, so the control plane's client key remains root on
    every zone; the security docs now say so.
  - *The control plane's client key was readable by the edge Traefik.* It was
    staged in `data/zone-certs`, which is mounted into the internet-facing
    Traefik, so the separate stream-only edge cert protected nothing. It now
    lives in `data/zone-client-certs` (not mounted anywhere), and the copies
    earlier releases left in `zone-certs` are removed at startup.
  - *Deleting a user left their containers running.* The rows were deleted
    before the background teardown ran, and the teardown stopped at the missing
    row. Every workspace with a container (crashed ones included) is now torn
    down before the user is deleted. A teardown that fails (an unreachable
    zone) is audited as `admin.user.delete.teardown_failed` with the container
    name.
  - **Operator action:** deploy, then **Update** the agent on every zone in
    Administration → Zones (the exec check and the file-browser rewrite run on
    the agent). Look for containers left behind by users deleted before this
    release: `docker ps -a --filter label=cove.user_id` (on each zone too) and
    remove any whose user no longer exists. If you can't rule out that the
    `zone-certs` mount was exposed, rotate each zone's control-plane client
    cert (`POST /api/admin/zones/{id}/rotate-client-cert`); the old one stays
    valid until it expires, as Cove has no certificate revocation yet.

- **Thin client controls on the stream page.** On a thin client, sorting out
  a stuck screen meant finding an admin with Admin → Thin clients open
  elsewhere. The stream page's top bar there now has an amber **Restart
  browser** button for anyone signed in (it warns first that the stream
  disconnects and they're signed out of that screen; the workspace keeps
  running), and, for admins, a thin client menu showing the device's OS,
  pending updates and whether a reboot is needed, with **Update system** (no
  confirmation; a message says when it's done) and **Reboot** (confirmed,
  and disabled while an update runs). New endpoints under
  `/api/thin-client/self/` accept these only from a browser bound to that
  device whose session was started there, so no other browser gets them;
  repeating a pending command returns it rather than queueing it twice. They
  reuse the existing agent commands, so no agent update is needed. Audited as
  `thin_client.on_screen_command`. **Operator action:** none.

- **Warn before taking over a stream that's open elsewhere; amber Stop; Connect
  half, Stop and Actions a quarter each.** Opening a workspace whose stream is
  open on another screen (another browser, window or thin client) used to
  take it over silently, disconnecting that screen. The stream page now asks
  first: **Already in use** names the screen and since when, with **Take over
  here** or **Back**. It applies however the page was reached (card, quick
  switch, link, sign-in workspace); **Take it back here** after losing the
  stream counts as the choice. A new `peek` on `GET
  /api/workspaces/{id}/stream-lease` asks without claiming anything. A stream
  page also now lets go when its tab closes or reloads (`pagehide`, with a
  keepalive request), where before the workspace read as in use by a gone tab
  for up to 2½ minutes, which would have set the new warning off. On the
  dashboard, a running card's Stop is amber and the row is Connect half, Stop
  and Actions a quarter each (laid out as a grid, so the quarters are equal).
  **Operator action:** none.

- **Dashboard cards: Stop next to Connect, and a clearer Connect icon.** A
  running workspace's card now has Connect and Stop side by side (three
  eighths of the row each) with the Actions menu in the last quarter; Stop
  leaves the menu there. Connect's icon is now "enter" rather than a play
  triangle. Since Stop is now one click from Connect, it asks first when the
  stop would lose something: an ephemeral workspace's data, an auto-remove
  workspace itself, or a stream open on another screen (it says which).
  **Operator action:** none.

- **Styled tooltips everywhere.** Every hint in the app (the `title` text on
  buttons, badges, chips and links) now shows in a Cove-styled tooltip after a
  short hover or on keyboard focus, instead of the browser's own after about a
  second. One layer at the app root draws them (`TooltipLayer.vue`), so
  existing titles work unchanged, multi-line ones keep their lines, and cards
  or menus that clip their content don't cut them off; it flips below an
  element near the top of the window. Touch and the stream iframe are left
  alone; `data-no-tooltip` opts an element out. **Operator action:** none.

- **Dashboard cards: icon buttons, and where a workspace is in use.** The
  card's buttons drop their labels: Connect / Start / Restart is an icon
  taking three quarters of the row, the Actions menu a ⚙ icon in the last
  quarter, each with a tooltip and named for screen readers. A running workspace
  whose stream is open somewhere says **In use by** that browser or thin
  client ("Firefox on Linux", "Desk (thin client)"), from the stream leases
  Cove already keeps for one-screen-at-a-time, so you know connecting will
  take it over. The workspace list (`GET /api/workspaces`, and Admin →
  Sessions) gains `in_use_by` / `in_use_since`. **Operator action:** none.

- **Launch a new workspace from inside a stream.** The workspace name's
  quick-switch menu on the stream page ends with **New workspace…**, which
  opens the dashboard's launch dialog over the stream and switches to the new
  workspace once it's launched, so you no longer go back to the grid to start
  another. It's greyed out when the account has all the workspaces its limit
  allows, as the dashboard's **Launch** is. Not shown in a per-workspace
  installed app, which has no quick-switch menu. **Operator action:** none.

- **Sign-in workspace: open a workspace right after signing in, per account.**
  Auto-opening a workspace was a thin client setting only, so it followed the
  screen rather than the person. An account can now have a sign-in workspace
  that opens as soon as it signs in, on any browser or thin client, started
  first if it's halted (once per sign-in, so the dashboard stays reachable,
  and a session you already had still lands on the dashboard). Users pick it
  under **Preferences → Sign-in workspace**. Admins set it under
  **Admin → Users → Workspace**, where they can also **lock** it (the user
  can then neither change it nor delete that workspace) and create a workspace
  for an account that has none, so it's waiting at the first sign-in (created
  as the account's, checked against its zones but not its workspace limits).
  It comes before a thin client's **After sign-in** setting, which now covers
  accounts without one. Deleting the workspace clears the choice. The OIDC
  callback now lands on `/app?signed_in=1` so SSO sign-ins count too. New
  endpoints: `PUT /api/users/me/auto-launch`, and `GET/POST
  /api/admin/users/{id}/workspaces` and `PUT /api/admin/users/{id}/auto-launch`.
  **Operator action:** none (control plane only; the new `user` columns are
  added by the startup migrations).

### Security and maintenance

- **Frontend build tooling:** terser 5.51.4 (5.51.3 stops an input source
  map's `sourceMap.content` leaking original source into the output),
  cross-spawn 7.1.2 (three Windows command and argument injection advisories,
  CVE-2026-137197/-137198/-137199) and ws 8.23.1 (memory exhaustion via
  automatic pong replies, CVE-2026-140009). All dev-only; none ship in the
  image. The registry's CVE policy blocked the old cross-spawn, so until this
  bump no pipeline could install the frontend's dependencies.
- **Backend:** no dependency changes and no known advisories.
- **Known, build-time only:** moderate advisories in glob and minimatch,
  pulled in by workbox-build and vue-tsc, as in 1.4.0. Their fixes are still on
  major versions those parents don't accept; none of them ships in the image.

## 1.4.0 — thin clients, two-factor sign-in and Home Assistant

- **Security: fixes from the pre-release review.** A last review of this
  release's new features found these; none was in a released version.
  - *Thin clients need Cove on https://.* Over plain http, the install
    one-liner, the installer and the agent's self-update could all be swapped
    by anything on the network path, which gives root on the device. Cove now
    refuses to hand out an install command (or serve `install.sh`) for an
    `http://` address (`COVE_THIN_CLIENT_ALLOW_HTTP=true` allows it for a
    throwaway test setup), and the installer and agent never follow a redirect
    with the enrolment code or device token.
  - *A kiosk forgets an SSO sign-in that never reached Cove.* The idle timeout
    only wiped the browser while someone was signed in to Cove. A sign-in left
    at the identity provider (abandoned, timed out, or refused afterwards, say
    for a LAN-only account) kept the provider's cookie, and the next person's
    *Sign in with SSO* came back as that user. The idle timeout now also wipes
    a browser that was used since it last started fresh. Revoking a user's
    sessions (**Revoke sessions**, an admin's password or 2FA reset, deleting
    the user, or a normal *Log out* elsewhere) now also restarts every kiosk
    they're signed in on, on a wiped profile. Agent **1.1.2**, which thin
    clients install by themselves.
  - *Integration tokens follow their creator's admin rights everywhere.* An SSO
    admin taken out of the admin group at the identity provider kept working
    Home Assistant tokens (only Cove's own demote and delete revoked them). The
    SSO sign-in now revokes them, and every request checks that the token's
    creator still exists and is an admin.
  - *A workspace recovering from error can't break the running limit.* The
    status monitor brings a workspace in error back to running once its desktop
    answers (a VPN sidecar recovering), without checking the limit, so an
    account could launch more while one was in error and then have it come
    back too. It now stays in error, saying its owner is at the running limit.
  - *Two-factor sign-in:* removing factors is serialised per account, so two
    removals racing can no longer leave an account that requires 2FA with none.
    A code typed with non-ASCII digits (Arabic-Indic, full-width) is a wrong
    code instead of a server error. Passkey sign-in no longer shows which
    accounts have passkeys when a name is compared with a differently-cased
    spelling of it.

- **Security: zone agents keep containers off their own network.** The
  agent's create policy checked `HostConfig.NetworkMode` but not
  `NetworkingConfig`, which Docker also uses to attach a new container to any
  network it names. A create naming the agent's own compose network put a
  container next to the agent's unfiltered socket proxy: root on the zone host
  for whoever holds the control plane's client certificate, which is what the
  policy exists to stop. Network connect likewise checked which container was
  attached but not to which network. The agent now accepts only Cove workspace
  networks in both places, refuses legacy links (Cove never uses them), and
  refuses object paths deeper than docker-py ever sends
  (`/containers/<a>/<b>/exec`). Present in every release since 1.0.
  **Operator action:** deploy, then Administration → Zones → **Update agent**
  on each zone.

- **At-rest database encryption works.** With `COVE_DB_ENCRYPTION_KEY` set,
  every release since 1.0 failed on its first database connection with
  `near "?": syntax error` and never started: the key was bound as a query
  parameter, which SQLite doesn't allow in a `PRAGMA`. The key is now sent as a
  quoted literal (a quote in it is escaped), the standard SQLCipher passphrase
  form. Deployments without the key (the default) are unaffected. To encrypt
  an existing database, export it with the `sqlcipher` tool; setting the key on
  a plain database doesn't convert it.

- **Fix the stream's pointer sitting below the mouse.** Since recent
  Selkies images, the desktop's pointer in a workspace (stream page and thin
  clients) was a constant distance below the browser's mouse: the drawn cursor
  looked too high, hover and menus reacted to the spot below, and submenus
  (e.g. the desktop's right-click → arrange icons) couldn't be reached, while
  clicks landed where the mouse was. Cause: Selkies now sends pointer motion
  from `pointerrawupdate`, and inside an iframe Chromium reports that event's
  coordinates relative to the top page instead of the frame, so motion was off
  by the height of Cove's top bar. Clicks use other events and were right. The
  Selkies init script Cove mounts (`install-cove-theme.sh`) now adds a small
  script to the dashboard's `index.html` that turns `pointerrawupdate` off when
  the stream is framed, so Selkies falls back to `pointermove`/`mousemove`.
  A stream opened directly, outside Cove, is unchanged. **Operator action:**
  deploy, then Administration → Zones → **Update agent** on each zone; each
  workspace gets the fix the next time it starts (restart running ones).

- **Two-factor sign-in: authenticator apps, passkeys and security keys.**
  Local accounts can add a code from an authenticator app, a passkey, or a
  USB / NFC security key (Preferences → Two-factor sign-in), with ten
  one-time recovery codes. A passkey signs in on its own (username, then the
  key and its PIN, no password and no code). Admins can require 2FA per
  account (Admin → Users) or for every local account (Admin → Settings →
  Sign-in); such accounts set it up while signing in. **Reset 2FA** (Admin →
  Users) helps a user who lost their phone or key. On a thin client, sign-in
  asks for the username, then the password or **Use security key**; Debian's
  udev rules already let the kiosk use a plugged-in key. SSO accounts are
  unaffected. Adding a first factor signs out the account's other sessions.
  **Operator action:** passkeys are offered only when `COVE_APP_ORIGIN` is
  Cove's public address by domain name (`docker-compose.prod.yml` sets it);
  they're tied to that name. Without it, only authenticator apps are offered.
  Also: full-width buttons (sign-in) centre their label, and a mistyped
  current password (Preferences → Change password) shows an error instead of
  signing you out (it now answers 403, not 401).
- **Local network only accounts.** Tick **Local network only** on an account
  (Admin → Users) and it can only sign in, keep a session, call the API and
  open workspaces from your own network, so a leaked password or stolen
  session is useless from the internet. Admin → Settings → Sign-in sets which
  networks count as local and which proxies sit in front of Cove, and shows
  how Cove sees your own connection. **Operator action:** if Cove is behind
  another reverse proxy or a tunnel, add it under **Trusted proxies** before
  using this (and in Traefik's `forwardedHeaders.trustedIPs`), then check from
  a phone off the Wi-Fi that Cove reports *outside the local network*.
- **Workspace limits per account.** Admin → Settings sets how many workspaces
  each account may have and how many may run at once (default: no limit), and
  Admin → Users overrides either for one account. Launching, cloning or
  starting past a limit is refused with a message naming the limit; the
  dashboard shows "2 of 3 running" and disables **Launch** at the cap. A
  workspace that's starting counts toward the running limit, one that's
  stopping doesn't, and two starts racing for the last slot can't both get
  it. Admins are never limited.
- **Admin pages: fixes from a visual check.** Thin client thumbnails no
  longer go missing when several load at once (the same race could drop an
  image's update check). The thin client page's help text, labels and the
  settings dialog's hints are readable (they used the theme's decoration
  colour, 2.8:1) and look the same throughout. The System line is spaced and
  shows its full text on hover. For an account with no zone it may use, the
  launch wizard no longer says "Ready to launch" under the explanation, and
  Launch is disabled. Admin → Integrations now says that screenshots need
  **Control** and that tokens go with their creator's admin rights. The
  in-app Help skips the screenshots added to the docs (they're shown on
  GitLab; the image doesn't ship them).
- **Security: smaller fixes from the same review.**
  - *Home Assistant:* thin client screenshots now need a **Control** token
    (a **Read** token used to fetch them, showing what someone had on screen),
    and taking one is audited. Integration tokens are revoked when the admin
    who created them is deleted or loses admin rights. The integration refuses
    a plain `http://` Cove address (except `localhost`), and its diagnostics
    download no longer contains who is signed in where. Re-download the
    integration from **Admin → Integrations** to get these. Status polls reuse
    a fresh Docker stats sample instead of re-sampling every container each
    time a workspace starts or stops.
  - *Zone limits:* a limited account can no longer upload or copy files into
    a zone it may not use (it can still download and delete what's there).
    Launch, clone and migrate check the limit before anything that names the
    zone, the GPU and Docker policy endpoints read as off for such a zone, and
    the error no longer names it.
  - *Thin clients:* the screenshot upload checks the device token before
    reading the body. Only failed binds count toward the bind rate limit, so
    junk requests can't lock out kiosks behind the same address. A policy
    change's audit entry lists the changed values (for example new allowed
    hosts). A device name can no longer splice values into the install script.
    The install USB requires an `https://` Cove address, and its first-boot
    screen offers **Power off** instead of a root shell when there's no
    network.
  - *Session moved:* stopping or deleting a workspace (from any path, including
    auto-halt and an admin's halt) forgets which screen held it, so a reused
    workspace id or the Home Assistant status never shows a stale holder.
- **Security: thin client sessions end properly.** Found in a review of the
  new thin client code:
  - *The session cap never reset the kiosk.* When **Longest session** passed,
    Cove stopped accepting the session's tokens but never told the device, so
    the browser kept its profile, and the identity provider's cookie in it. The
    next person to press *Sign in with SSO* was signed in as the previous user.
    Cove now signs the device out at the cap, the same way as an admin's **Sign
    out**: it revokes the device's tokens and restarts the browser on a wiped
    profile. Signing in again after the cap also restarts the session clock;
    before, the same user signing in again had idle sign-out switched off.
  - *A stale binding gave an ordinary session.* A kiosk browser whose binding
    cookie was revoked (signed out while the agent was offline), expired (30
    days without a restart) or whose device was deleted could still sign in.
    It got a normal session that no device sign-out, idle timer or cap ever
    ended. Such a browser is now refused (`403`) until the agent re-binds it.
    The binding cookie lasts 400 days, and Cove re-binds an idle device weekly.
  - *Stream cookies outlived the device session.* A workspace opened on a kiosk
    now gets a stream cookie tied to that device session, which ends with it.
  - *Kiosk user to root.* The agent (root) changed ownership through the kiosk
    user's `~/.pki`, and wrote `~/.bash_profile` through a temp file, both
    following symlinks. Code running as the kiosk user could use either to take
    over a root-owned file. The NSS import now runs as the kiosk user, and the
    agent's writes never follow symlinks. Agent **1.1.1**, which thin clients
    install by themselves.
  - *Longest session = Cove default* now means Cove's normal sign-in lifetime
    (`COVE_REFRESH_TOKEN_DAYS`), not "no cap".
  - Audit: the session cap is logged as `thin_client.session_cap`. Browser
    resets other than the idle timeout (*Restart browser*, rebind) are logged
    as `thin_client.browser_reset` with the reason, instead of
    `thin_client.idle_signout`.
- **Security: zone agents refuse paths that change on the way to Docker.**
  The agent's Docker proxy checked a request's path as written, but forwarded
  it with dot segments resolved. A path like `/_ping/..%2fcontainers/create`
  was therefore checked as a ping and served as a container create, which
  skipped the create policy (privileged containers, host binds). That gives
  root on the zone host to anyone holding the control plane's client
  certificate, which is exactly what the agent policy exists to stop. The agent now
  refuses any path with dot or empty segments, backslashes, or encoded
  slashes, dots or percent signs (`400`), and the client-certificate pin
  exempts only its exact internal paths instead of every path that starts
  with one. docker-py never sends such paths, so nothing legitimate changes.
  **Operator action:** after deploying, run **Admin → Zones → Update agent**
  on every zone.

- **Home Assistant integration.** **Admin → Integrations** mints tokens for
  Home Assistant and offers its integration as a download (unzip into Home
  Assistant's config folder). It adds Cove as a device with user and workspace
  counts, each zone with its running workspaces and their summed CPU and memory,
  and each thin client with who is signed in, the workspace on screen, screen,
  volume, audio, updates and the last screenshot. A **Control** token adds
  switches for the screen, mute and keep-awake, a volume slider, and buttons to
  identify, screenshot, restart the browser, sign out, reboot and power off.
  Tokens work only on the new `/api/integration/v1` and never as a sign-in.
  Home Assistant polls over Cove's usual HTTPS address, so nothing new is
  exposed. See [Home Assistant](docs/home-assistant.md). Needs Home Assistant
  2026.10 or newer.
- **Thin clients: volume and mute commands.** `set_volume` and `set_mute`
  change a device's output without pinning it in the policy. Devices pick them
  up with agent 1.1.0, which they install by themselves.
- **Zones without workspaces show their real status.** The status monitor now
  pings every enrolled zone, not only those running workspaces, so an idle
  zone that goes down shows **offline**.

- **Limit users to certain zones.** Under **Admin → Users → Edit**, *Limit to
  specific zones* restricts an account to the zones you tick (Local included).
  Its zone pickers show only those, and the server refuses to launch, start,
  clone or migrate the account's workspaces anywhere else, even when an admin
  does it. Existing workspaces on a zone the account loses stay put, but must be
  migrated before they can start. Admins always have every zone, and accounts
  without a limit keep every zone as before. The launch wizard now defaults to
  the first zone you may use, so an account limited to one remote zone launches
  there without seeing a picker.
- **Admin → Storage works for remote zones.** Their cards showed
  `403 … Request forbidden by administrative rules`: the agent's local Docker
  socket proxy didn't allow `/system/df` (disk usage), unlike the control
  plane's. New zones' agent stacks allow it (`SYSTEM=1`; the agent's policy
  filter still allows no other `/system` endpoint). **Operator action:**
  re-enroll each existing zone (**Admin → Zones → Enroll**, then re-run the
  install command on that host) — **Update agent** doesn't rewrite the stack.
  Until then, its Storage card says exactly that instead of the raw error.
- **Opening a workspace elsewhere explains itself on the screen that had it.**
  A workspace streams to one screen at a time, so opening it on another
  browser or a thin client disconnected the first page, which was left showing
  a dead stream. That page now shows **Session moved**, naming where the
  workspace went and since when, with **Take it back here**. Each stream page
  claims the workspace with Cove when its stream loads and checks every few
  seconds whether it still holds it.
- **Thin client fixes from the first real device.**
  - **Screenshots show in Admin → Thin clients.** They were drawn from `blob:`
    URLs, which Cove's Content Security Policy blocks behind Traefik. They are
    now `data:` URLs, like workspace previews.
  - **The volume keys work, and the volume starts at 100%.** The kiosk bound no
    keys at all. It now binds volume up, down and mute (and nothing else), up to
    150%. New outputs start at 100% instead of Debian's near-silent 40%, and
    devices already installed are lifted to 100% once. The card shows the
    current volume, and the volume setting goes up to 150%.
  - **A device with no usable sound card says so.** When PipeWire has nothing
    to play through (it falls back to a silent "Dummy Output", for example a VM
    sound device with no audio backend), the card shows **no audio output**
    instead of a volume that can't change.
  - **Sign-in pages can render dark.** A new **Colour scheme for web pages**
    setting (default dark) tells pages such as an OIDC sign-in page the user's
    preferred scheme. Before, Chromium on a kiosk always said light.
- **Saved apps install on first boot on every zone, and the dialog can install
  them all.** A migration doesn't copy app files, so a workspace's first boot on
  the new zone reinstalls them from its saved lists. That install was an init
  script bind-mounted from the zone host's own copy of Cove's scripts, staged by
  its agent. An agent older than the script had no copy, Docker mounted an
  empty directory in its place, and nothing installed: every app had to be
  installed again one by one. Now the control plane queues the missing apps
  through the workspace's shell (as the Apps dialog already does) once the
  desktop is up. It's one background task per kind, marked **saved apps** in
  the tasks menu, which now checks for it as soon as the workspace comes up.
  The Apps dialog counts saved apps that aren't installed, lists missing
  AppImages too, and has **Install all**. Control-plane change: deploy only.
- **Agent updates ship the control plane's own image.** Updating a zone's agent
  pushed whatever image was tagged `cove:local` on the control plane host (the
  `COVE_ZONE_AGENT_IMAGE` default), not the image the control plane runs. A
  control plane deployed from a registry image doesn't run `cove:local`, so
  Update and re-enrolling kept shipping an old agent, and GPU workspaces on zones
  kept failing with *"blocked by Cove agent policy: device /dev/dri/renderD129 is
  not allowed"* even though the policy allowing render nodes had shipped. Unless
  `COVE_ZONE_AGENT_IMAGE` is set, the agent image is now the exact image the
  control plane container runs. Update tags it on the zone as the ref the zone's
  compose file runs, so existing zones need no reinstall. Zone health shows
  **agent outdated** while an agent runs a different build. A launch refused by
  a zone's agent policy now says to update the agent, and Update fails up front
  when the control plane can't find an image to ship. **Operator action:** deploy,
  then **Update** each zone's agent.
- **GPU and Docker-in-Docker settings per zone.** Each zone host has its own
  GPU, but GPU used the control plane's global toggle, render node and group
  for every zone, so a zone whose GPU sits at a different node (or a zone that
  shouldn't use GPU at all) couldn't be set up. Docker-in-Docker was local-only,
  and a DinD workspace migrated to a zone could no longer be edited: every save
  failed with *"Docker-in-Docker is only available on the local zone"*, and the
  edit form hid the Docker toggle there, so it couldn't be turned off either.
  Now **Admin → Zones → Settings** sets a zone's GPU (inherit/on/off, render
  node, fallback GID) and **Allow Docker-in-Docker on this zone**. Because the
  DinD sidecar is privileged (root on the zone host), the agent also needs its
  host's own opt-in (`COVE_AGENT_ALLOW_DIND`, which re-running the installer
  sets from the zone setting); with it, the agent accepts exactly one privileged
  shape, the `cove-dind-<id>` sidecar in a workspace's netns. The launch and
  edit forms ask for the policies of the workspace's own zone. A workspace that
  already has DinD stays editable on a zone without it, and migrating a DinD
  workspace to such a zone is refused with a clear message. **Operator action:**
  deploy, then **Update** each zone's agent. To use DinD on a zone, turn it on
  in the zone's settings, click **Enroll** and re-run the installer on that host.
- **Thin clients.** Turn a spare mini PC into a kiosk that boots straight into
  Cove, and manage it from **Admin → Thin clients**. The device runs Debian,
  sway with no key bindings, and Chromium in kiosk mode, locked to Cove's own
  hosts. A small agent dials out to Cove (a long-poll over HTTPS), so the device
  needs no open port. Set one up with a one-liner on a fresh Debian 12/13
  install, or with an install USB built by `thinclient/iso/build-iso.sh`. Per
  device you get screen-off after idle and on-hours, an idle sign-out that ends
  **only that screen's** session (the user stays signed in elsewhere), a hard
  session cap, auto-opening the running or a pinned workspace after sign-in,
  rotation, scale, brightness (backlight or DDC/CI) and volume, and nightly
  updates with optional reboots. Admins can also wake it, put it to sleep, sign
  it out, take a screenshot, show an identify banner, see logs, reboot it, or
  keep it awake. The agent updates itself whenever Cove ships a new one, without
  dropping the session on screen. See [Thin clients](docs/thin-clients.md).
- **Thin clients work with a self-signed Cove.** Set `COVE_THIN_CLIENT_CA_FILE`
  (the `lan-tls` override does) and the install one-liner pins the server's key,
  while the installer trusts the certificate before it enrols. The install USB
  takes the same file with `--ca-file`. Without it, enrolment failed with
  `CERTIFICATE_VERIFY_FAILED`.
- **The TLS overrides start again on current Docker Compose.** The base file
  publishes `:80` on loopback and the `lan-tls`/`prod` overrides publish it on
  all interfaces. Compose appended the two, so Traefik failed with "address
  already in use". The overrides now replace the base port list.
- **The login page focuses the username field**, so you can start typing
  straight away (handy on a kiosk).

### Security and maintenance

- **Backend dependencies:** FastAPI 0.162.0 (from 0.137.1; Starlette stays at
  1.10.0), pydantic-settings 2.16.2, docker 7.2.0, python-multipart 0.0.33 and
  sqlcipher3-binary 0.6.0, which bundles SQLCipher 4.12 instead of 4.6 (the
  file format is unchanged: databases written by either version open in the
  other). Test-only: pytest 9.2.0, httpx2 2.16.0, pytest-asyncio 1.4.1. No
  known advisories in the backend before or after.
- **Frontend:** Vue 3.5.44, marked 18.1.2, @vue/test-utils 2.5.1 and an
  in-range refresh of the lockfile. CI's frontend jobs move from Node 20, which
  is end-of-life, to Node 22, the version the Dockerfile already builds with.
- **Held back on purpose:** SQLAlchemy 2.1, bcrypt 5 (it raises on passwords
  over 72 bytes where 4.x truncated them, so it needs its own change), httpx
  0.28 (it deprecates the `verify`/`cert` arguments the zone mTLS client
  uses), and the frontend's new major versions (Vite 8, Pinia 4, Vue Router 5,
  TypeScript 7, vue-tsc 3, vite-plugin-pwa 2, lucide 1, jsdom 29).
- **Known, build-time only:** moderate advisories in glob and minimatch and a
  low one in deepmerge, pulled in by workbox-build, vue-tsc and jake. Their
  fixes are on major versions those parents don't accept yet; none of them
  ships in the image.

## 1.3.1 — Pillow security fixes and remote-zone repairs

- **GPU workspaces on remote zones use the render node's real group.** Before a
  GPU launch Cove checks which group owns the render node, so the workspace
  user can open it. On zones that check bound the host's `/dev`, which the
  agent policy refuses, so Cove silently fell back to the GID in Admin →
  Settings, and a wrong value there meant a stuttering, software-encoded
  stream. On zones the check now maps just the render node (which the agent
  allows) and reads its group; a missing node now fails the launch with a clear
  message there too. Uses the render-node policy below, so zones need that
  agent update.
- **Remote-zone workspaces come up promptly and show previews.** Every Docker
  exec on a zone went through the agent's reverse proxy, which can't carry
  docker-py's upgraded exec socket, so exec output came back empty or garbled.
  Workspaces sat on *Starting container…* while the first-frame capture timed
  out, then on *Waiting for the first frame…* until the 90-second fallback, and
  the Files browser, app installs and Tailscale status misbehaved on zones too.
  Execs now start as plain HTTP requests, which any proxy relays (control-plane
  change only; agents need no update).
- **GPU workspaces launch on remote zones.** The zone agent's Docker policy only
  allowed the TUN device, so a GPU workspace failed with *"blocked by Cove agent
  policy: device /dev/dri/renderD128 is not allowed"*. It now also allows DRI
  render nodes (`/dev/dri/renderD<N>`, same path in the container); card/primary
  nodes and every other device stay blocked. Update each zone's agent
  (Administration → Zones → Update agent) to pick it up.
- **Zones connect again on Python 3.14.** Since the image moved to Python 3.14,
  the control plane's TLS clients verify with `VERIFY_X509_STRICT`, which
  rejects certs without key identifiers, so every zone showed unreachable
  (`certificate verify failed: Missing Authority Key Identifier`). The zone CA
  now gets a Subject Key Identifier (an existing CA is re-signed in place with
  the same key) and every leaf carries Subject and Authority Key Identifiers.
  **Re-enroll each existing zone once** after upgrading: its agent server cert
  and stored CA copy were issued without them.

### Security and maintenance

- **Pillow 13.0.0** (from 12.3.0) fixes 41 advisories, six of them critical:
  heap overflows in the JPEG, FlashPix and TIFF code (GHSA-8g5g-8vmr-9782,
  GHSA-5x8w-8jj5-q52h, GHSA-332p-7hrc-92wf), stale image storage reused by
  multi-frame loaders (GHSA-v9pv-5gc8-w2m6) and argument injection into
  Ghostscript (GHSA-w889-685w-c8fh). The rest are denial-of-service and memory
  disclosure bugs in Pillow's decoders. Cove decodes favicons it downloads from
  the sites that browser workspaces point at, so a hostile site could reach these
  decoders. Upgrading the image is the whole fix.
- **Frontend build tooling:** Vite 6.4.5, Vitest 4.1.12, serialize-javascript
  7.1.4 and fast-uri 3.1.9 (launch-editor command injection on Windows, Vite dev
  server file access, Vitest mock injection, a serialize-javascript XSS and
  fast-uri parsing issues). All dev-only; none ship in the image. They also turn
  the dependency audit green again, and while it was red no image was built.

## 1.3.0 — VPN profiles, in-stream files and a usability pass

- **System info on the stream page.** The separate VPN and Tailscale indicators
  and the CPU/memory gauge are now one **System info** button (it keeps a green
  lock / network icon when a route is up). The dialog adds what was missing:
  uptime and auto-stop with Extend, processes, network and disk I/O, the real
  container limits, the VPN profile / provider / servers or tailnet IP /
  hostname / exit node with the sidecar's health and restarts, LAN access, the
  public IP the workspace really exits from (on request), home folder type and
  size, and container details (image ID, restarts, zone, options, hardening).
- **Files on the stream page.** Drop files onto the stream to copy them into the
  workspace (`~/Desktop`, or `~/Downloads` for browser/app workspaces), with
  progress and no overwrites. **Menu → Files** browses the home folder, downloads
  files, makes folders and uploads (button or drop). It works through the
  container, so ephemeral and remote-zone workspaces are covered, and files
  belong to the workspace user.

- **The browser extension understands VPN and Tailscale profiles** (Open in
  Cove 0.2.0). Since profiles landed, the extension still read the removed
  single-config endpoints, so VPN and Tailscale showed as unavailable in its
  launcher for everyone. It now lists your profiles under the network choice,
  disables incomplete ones with the reason, warns when a VPN profile is already
  connected elsewhere (and pre-selects a free one), sends the chosen profile,
  and remembers it by name. Against an older Cove it falls back to the single
  config. Also fixes "Connecting to Cove…" lingering under the loaded form.
- **The extension download moved to the user menu** (your account name, top
  right → **Browser extension**), out of Preferences: it is a download, not a
  setting. It opens the same instructions in a dialog, and the item only shows
  when this build ships the extension.

- **Several VPN and Tailscale profiles per user.** Preferences now keeps a list
  of **VPN profiles** and **Tailscale profiles** instead of one config each, and
  you pick the profile per workspace when launching or editing it. A VPN profile
  can come from an uploaded config file (as before) or from one of Gluetun's
  built-in providers (Mullvad, Proton VPN, AirVPN, NordVPN, Surfshark,
  Windscribe, IVPN, PIA and others): pick the provider, paste the key or login,
  optionally choose countries / cities / servers — no file needed. The "one VPN
  workspace at a time" rule is now **one connection per profile**, so two keys
  for the same provider can be connected at once. Each profile shows whether it
  is ready (or what it is missing), which workspaces use it, and where it is
  connected; one still in use can't be deleted. The dashboard card names the
  profile and, when a start is blocked, which workspace holds it.
  *Upgrade:* each user's existing Gluetun and Tailscale config becomes a profile
  named "Default" that their existing workspaces point at. The old
  `GET/PUT /api/users/me/gluetun` and `/me/tailscale` endpoints are replaced by
  `/api/users/me/vpn-profiles` and `/me/tailscale-profiles`; creating a workspace
  with just `use_gluetun` / `use_tailscale` still works and uses the first profile.
- **Files rows are less crowded.** The five per-row icon buttons (download, copy,
  cut, trash, delete) are now a download button plus a **⋯** menu, which right-
  clicking the row also opens at the cursor. Trash rows keep **Restore** and move
  the permanent delete into the menu. The menu is shared with the Images page,
  renders outside the table's scroll box so it is never clipped, flips up near
  the bottom of the screen, keeps one menu open at a time, and works from the
  keyboard (arrows, Home/End, Enter, Esc).
- **The dashboard no longer shows a dead workspace as running.** The grid only
  re-read the list while something was starting or stopping, so a workspace that
  crashed, hit the max-runtime auto-stop, or was stopped from another device or by
  an admin kept its RUNNING badge, a CONNECT button and its last CPU/memory until
  a reload. The list now refreshes all the time (3 s while anything is changing,
  10 s otherwise), pauses in a background tab and refreshes on return, survives a
  failed poll with back-off, and drops the stats of anything not running.
- **Connecting to a workspace that died says why, within seconds.** The stream
  page re-reads the workspace while it waits for the route, so the real error
  replaces the spinner instead of a generic "taking longer than usual" after 25 s.
  A workspace stopped or deleted while its page is open shows that (with Start /
  Back) instead of a frozen frame.
- **The first start of an image shows its download.** Image pulls are streamed and
  their progress surfaces on the card, the stream page and the Images page
  ("Downloading image · 1.2 GB / 4.7 GB"). The wizard marks images that aren't on
  the chosen zone yet and warns before launching one.
- **Failed workspaces get their own "Needs attention" section** at the top of the
  grid, with Logs available on them (it was only offered while running).
- **One set of words for workspace state:** Starting / Running / Stopping /
  Migrating / Stopped / Error, and Start / Connect / Stop / Delete — instead of
  Online/Offline, Boot, Halt and Purge/Terminate depending on the screen.
- **Cards say more:** uptime or "last used", a countdown to the max-runtime
  auto-stop with **Extend** in its last hour (new `POST /workspaces/{id}/extend`),
  and chips for network, persistent/ephemeral, LAN, sudo, Docker and GPU.
- **Admin "Halt" on the sessions page deleted the workspace.** It called the
  delete path, so the owner lost the workspace and its settings. It now stops it
  like the owner's Stop; the page is renamed **Running** and shows owner, zone and
  uptime.
- **Audit log:** workspace entries show the workspace name, with filters (user,
  action or action group, date range, text), paging and CSV export.
- **Images:** size, when it was last pulled, how many workspaces use it, and a
  per-image "Check for update" against the registry. Destructive actions moved
  into a row menu.
- **Zones:** a live health check per zone (reachable, latency, engine, running
  containers); the local zone reads "this host" instead of dashes.
- **Users:** "Sign out" invalidates every login of a user.
- **Timestamps** from the API are naive UTC and were being shown as local time;
  they are now parsed as UTC everywhere.
- **Styling:** secondary text contrast raised from ~2.8:1 to ~5.8:1 and small text
  sized up; native controls (file pickers, selects, scrollbars) render dark; table
  rows no longer have a broken border under the actions column; content pages are
  capped to a readable width; Preferences and Settings use the width (Settings
  gets section links and a sticky Save with an unsaved-changes hint); the ADMIN
  menu matches the other nav items; the wizard's step labels no longer truncate on
  phones; field labels lost their `//` prefixes.
- **Fonts are bundled** (Orbitron, Share Tech Mono via fontsource) instead of
  loaded from Google Fonts, so the UI looks right on networks without internet and
  no longer contacts Google on every page load. The CSP drops the Google hosts.

### Security and maintenance

- **python-jose is replaced by PyJWT.** python-jose 3.5.0 lets a DER-encoded
  public key slip past its algorithm-confusion guard (CVE-2024-33663, 9.1) and
  has no fixed release. PyJWT 2.15.1 is a drop-in for what Cove uses; OIDC still
  accepts only the asymmetric allowlist, and app tokens keep HS256 and the same
  claims, so sessions issued before the upgrade stay valid.
- **Frontend dependencies:** Vue 3.5.43 (the `@vue/server-renderer` attribute
  XSS, GHSA-g2v6-rqmx-r4w6 — only reachable in the tests, since Cove is a
  client-rendered SPA), source-map-js 1.2.2, brace-expansion 2.1.7 / 5.0.12 and
  fast-uri 3.1.8. All build-time or dev-only.
- **Python 3.14.** The image, CI and ruff target move from 3.12. The image can
  also be built on a Docker Hardened Image (no shell, no package manager): layer
  `docker-compose.dhi.yml` onto a stack, or set `USE_DHI=true` in CI. Slim stays
  the default. The runtime stage runs no commands now, the app starts as
  `python -m uvicorn` and runs as root explicitly. The image build honours
  `PIP_INDEX_URL` and `NPM_CONFIG_REGISTRY`.
- **CI:** Docker client and dind on 29.8.2 (builds pass `--provenance=false
  --sbom=false` so the registry gets a single manifest), and job and base images
  come straight from Docker Hub. The backend suite runs in about 3½ minutes
  instead of 10 and no longer prints warnings (uvicorn 0.54.0, httpx2 for the
  test client).

## 1.2.0 — apps, browsers and provider-generic SSO

- **Screen previews work again on current LinuxServer images, which also unblocks
  connecting.** Selkies moved its stream socket from `/websockets` to
  `/api/websockets` and 404s the old path, so every capture came back empty: no
  screenshot on any card, and — since a workspace is held back from connecting
  until its first frame exists — every launch sat at **Online / STARTING** for the
  full 90-second fallback before it would open. Cove now tries the current
  endpoint first and falls back to the legacy one, so it spans images on either
  side of the change.
  - The capture also joins as `?role=viewer` where that exists: a connection the
    stream will not promote to primary, verified against a live session (the
    watcher kept streaming, where a plain connection triggers Selkies' "KILL a new
    primary client connected"). It can only take a frame the stream is already
    broadcasting, so starting one still means connecting as primary.
  - **A capture that fails now says so.** A non-zero exit from the in-container
    client was read as "wrong interpreter, try the next one", which is exactly how
    a moved endpoint stayed invisible at every log level above DEBUG. A client
    that runs and dies, or an endpoint that answers nowhere, is a warning naming
    the workspace and the reason.
- **The in-stream Selkies menu is themed again.** Its dashboard was rebuilt around
  primitive design tokens (`--bg`, `--surface`, `--border-soft`, `--text`,
  `--accent`) with the old `--sidebar-*` variables derived from them, so overriding
  only the derived ones left everything newer — the stream-stats tiles, meters and
  graphs, the files modal, the gamepad tester — reading stock colours next to
  Cove's. The injected theme now sets the primitives too (and the `--stat-*`
  colours the stats panel scopes to itself), so current components inherit the
  palette and future ones will as well.

- **OIDC works with any provider, not just Authentik.** Everything beyond the
  issuer and client credentials is now read from the issuer's discovery
  document, so Kanidm, Authentik, Keycloak, Entra ID, Okta and Google all work
  from the same three settings. Concretely:
  - **PKCE (S256)** is used whenever the provider advertises it, with the
    verifier held in an httpOnly cookie. Kanidm *requires* PKCE and previously
    rejected the login outright.
  - **Token-endpoint client auth** follows `token_endpoint_auth_methods_supported`,
    preferring HTTP Basic (the OIDC default, and the only method Kanidm accepts).
    Cove previously always posted the secret in the request body.
  - **Group matching** accepts every shape providers emit — bare names, SPNs
    (`cove-admins@idm.example.com`), Keycloak paths (`/cove-admins`), object
    entries and delimited strings — case-insensitively and always whole-value,
    never as a substring. `COVE_OIDC_ADMIN_GROUP` takes a comma-separated list,
    and `COVE_OIDC_GROUPS_CLAIM` takes a dotted path for nested claims
    (Keycloak's `realm_access.roles`).
  - **Usernames** come from a configurable claim list
    (`COVE_OIDC_USERNAME_CLAIMS`) and `user@realm` is trimmed to `user`, so a
    Kanidm SPN no longer becomes `alice-idm-example-com`.
  - **The groups scope is only requested when an admin group is configured**, so
    providers that reject unknown scopes don't fail login over data Cove has no
    use for.
  - **Userinfo claims are merged in** for providers that expose group membership
    only there — underneath the verified ID-token claims, and only when the
    subject matches, so a bearer-fetched claim can never override a verified one.
  - **Discovery and JWKS are cached with a TTL** (`COVE_OIDC_METADATA_TTL_SECONDS`)
    instead of forever, and an unknown `kid` forces one refetch — provider
    signing-key rotation no longer locks everyone out until a restart.
  - **Issuer mismatch fails loudly** at discovery instead of quietly accepting
    either the configured or the advertised issuer at verification time.
  - Startup logs the negotiated PKCE, client-auth method and scopes, which is the
    first thing to look at when SSO breaks after changing providers.

  Existing Authentik deployments need no config change. `COVE_OIDC_SCOPES` now
  defaults to `openid email profile` (the groups scope is appended automatically),
  and the `COVE_OIDC_PROVIDER_NAME` default in `docker-compose.yml` is now `SSO`
  rather than `Authentik`.

- **Cove serves the browser extension.** *Open in Cove* is vendored into the image
  and offered under **Preferences → Browser extension** as a zip, with install
  steps — no store, no internet access needed. It is for Chrome-based browsers;
  the Firefox manifest entry it carried was never a build anyone ran. The
  extension now also hides start-up options the chosen browser ignores, the same
  way the launcher does.

- **Helium, Vivaldi and Opera** join the browser catalog (run **Admin → Images →
  Sync LinuxServer** to pick them up).
- **Start-up options follow the browser.** Kiosk mode, dark mode and the
  "allow the menu" variant are only offered where the chosen browser honours
  them, and unsupported flags are no longer passed. Verified per image: Firefox
  takes its own `--kiosk` but has no full-screen or dark switch; Vivaldi honours
  none of them. Firefox previously received Chromium flags that did nothing.
- **Dark mode stands on its own again** in the launcher, rather than only under
  kiosk, and starts on when the browser you're launching from is in dark mode.
  Previously the form only sent it when kiosk was on, so "dark without kiosk"
  silently did nothing; the flags themselves always worked.
- **Browser workspaces no longer offer sudo or SSH-key injection.** Neither means
  anything without a terminal, and sudo would drop the container's
  no-new-privileges for nothing. They're hidden in the launcher and the edit
  form, refused on create/edit, and ignored at launch for rows that already carry
  them. The extension drops its sudo toggle for the same reason.
- **One launcher.** *Deploy Node* and *Open Website* are now a single **Launch**
  flow that asks what you want — Desktop, Browser or App — and then shows only
  the images of that kind. Browser launches keep the URL entry and options the
  old website flow had, including remote-zone launches always being ephemeral.

- **Manage AppImages from the Apps dialog.** A workspace's installed AppImages
  are listed with their size and source URL, and can be installed (paste a URL),
  updated (paste the URL to install over one — the new copy is swapped in only
  after it extracts, so a failed update keeps the working app) and removed. The
  saved list follows along, so rebuilds and migrations reinstall what you have.
  There is deliberately no update check: an AppImage URL carries no version to
  compare. Cove never fetches these URLs itself — the workspace does, under its
  egress rules.
- `scripts/install-proot-apps.sh` and `scripts/install-appimages.sh` are now one
  driver, `scripts/cove-apps.sh`, mounted under both init names; both app kinds
  share one task queue per workspace.

- **Manage proot-apps in a running workspace.** Actions → Apps lists installed
  proot-apps, flags the ones with an update available (compared against ghcr.io
  without downloading), and installs, updates or removes them. Booting still
  never updates an installed app.
- **Background tasks in the navbar.** proot-apps installs, updates and removals —
  including the ones a workspace runs at boot — show in a tasks menu with
  progress and logs, across all of your running workspaces.
- **proot-apps and AppImages are desktop-only, end to end.** A workspace's type
  now follows its image, so one created while its image was mistyped (a curated
  app like VSCodium seeded as `desktop`) no longer offers the Apps dialog or
  launcher fields. The API refuses them for app, browser and link workspaces, a
  clone onto such an image drops them, and launch skips them on older rows.
  Catalog sync corrects a curated app still typed `desktop`. App workspaces now
  get the Apps step for packages and Docker (usable from the app's terminal).
- The stream iframe allows `screen-wake-lock`, which Selkies requests to keep
  the screen awake; it was logging a permissions-policy violation.
- The boot-time proot-apps install now runs entirely as the desktop user; it
  previously appended its log in `/config` as root.
- **Removed the in-browser thumbnail refresh.** An open workspace no longer
  opens a second stream socket every minute to update its grid card, which
  rarely produced a frame and made each workspace's Selkies server leak a pair
  of stats tasks per connection. Cards show the frame taken at launch. The
  SPA's CSP drops the `wss://*.<workspace domain>` connect source that existed
  only for it.
- **No connecting before the desktop is drawing.** A workspace can be opened only
  once its stream has produced its first frame (new `connectable` field; cards
  show STARTING, the stream page "Starting desktop"). Previously a workspace
  whose first frame took longer than the launch wait went running early, and a
  per-workspace app opened then needed a manual reload. The status monitor keeps
  retrying the frame, and streams Cove can't capture open after 90 seconds. The
  reconciler no longer stamps `preview_at` when it promoted without a frame.

## 1.1.0 — security hardening release

Upgrading from 1.0.x is in-place: pull, rebuild, `docker compose up -d`. The
database migrations are additive and idempotent, existing zones keep working,
and no new environment variable is required. Read **Behaviour changes** below
before upgrading a multi-user or multi-zone install.

### Behaviour changes to know about

- **The base compose file now binds plain HTTP to `127.0.0.1`.** It serves
  cleartext with Secure cookies off, which was only ever safe on the machine
  itself. If you deliberately run the base file on a trusted LAN, set
  `COVE_HTTP_BIND=0.0.0.0` in `.env`. The TLS overrides (`prod`, `lan-tls`,
  `dns`) publish `:443` on all interfaces as before.
- **Docker-in-Docker is now granted per account.** The deployment-wide toggle
  still exists, but a non-admin user must also be granted *Allow
  Docker-in-Docker* (Admin → Users). The nested daemon is privileged, which is
  host root; the toggle and the docs now say so plainly. Existing users start
  without the grant.
- **A remote zone is not usable until it is enrolled (mTLS).** Registering a
  zone with an endpoint no longer marks it `enrolled`; run the installer. The
  old plain-TCP fallback for un-enrolled zones is off unless
  `COVE_ALLOW_INSECURE_ZONES=true`.
- **A browser workspace's target URL no longer opens a hole through the LAN
  block.** Reaching a private-address site now requires the admin LAN policy
  (toggle + subnets + the workspace's LAN opt-in), like everything else.
- **Custom DNS servers must be public resolvers.** Private addresses are
  rejected because Docker's embedded resolver would forward to them from the
  host's network namespace, bypassing the egress guard.
- **Usernames may not start with `.`, `_` or `cove-`.** Those prefixes name
  Cove's own staging directories under the storage root. Existing accounts are
  untouched; new ones (local or SSO-derived) are validated.
- **The egress guard fails closed.** A workspace whose firewall could not be
  installed now ends in `error` instead of running unguarded.
- **Every workspace container gets a `pids_limit`** (default 8192, Admin →
  Settings, 0 = unlimited).
- **The access token is no longer persisted in `localStorage`.** Sessions
  resume from the httpOnly refresh cookie; nothing changes for users.

### Zone agents

An updated control plane keeps working with 1.0.x agents. Update agents
(Admin → Zones → *Update agent*) to get the new policy on the agent side.

- The Docker create policy is now an **allow-list** of `HostConfig` keys with
  case-insensitive, duplicate-rejecting parsing. It closes `VolumesFrom`,
  volume driver options, `DeviceCgroupRules`, `DeviceRequests`, `MaskedPaths`,
  `ReadonlyPaths`, `SecurityOpt` (other than `no-new-privileges`), `Sysctls`,
  container-mode PID/IPC namespaces and non-Cove networks and volumes.
- The proxy now also applies policy to `volumes/create`, `networks/create`,
  `networks/{id}/connect`, exec-create, `archive` and refuses `rename`. Exec is
  allowed only into workspace and routing-sidecar containers, plus the single
  fixed recreate command in the updater sidecar. Versioned paths can no longer
  reach unlisted API families such as `build` or `commit`.
- The central Traefik relays streams with a **separate per-zone edge cert**
  (`cove-edge-<id>`), so a relayed browser request can never satisfy the agent's
  control-plane CN pin. Existing zones get an edge cert automatically.
- Subpath-mode streams on remote zones now work: the control plane no longer
  strips the `/workspace/<id>` prefix before relaying, and hands the agent a
  per-request stream token (`X-Cove-Stream-Auth`) its own ForwardAuth verifies.
- Enrollment pins the endpoint to what the admin configured, and validates the
  CSR before consuming the single-use token. Zone `status` is no longer
  client-settable. Deleting a zone removes its staged keys from disk.

### Fixes

- The token minted by *change password* was rejected immediately (revocation
  compared microseconds against a whole-second `iat`).
- Production subpath mode: workspace routers had no TLS section, so streams
  answered 404 over HTTPS. `prod` and `dns` overrides now force TLS on the
  `websecure` entrypoint (as `lan-tls` already did), and the subpath router
  label itself carries `tls=true` on TLS deployments and on every remote zone
  (whose agent entrypoint is mTLS-only — its workspace routers never matched).
- The `dns` override fed the whole `.env` into Traefik; Cove's own secrets are
  now blanked in that container.
- The ForwardAuth and remote-zone config endpoints are refused by Traefik
  itself on the public entrypoints (HTTP 418 from its no-op service),
  regardless of the `Host` header.
- Stop/remove now also tear down a container by name, so a launch that failed
  before its id was recorded, or a halt landing mid-launch, no longer leaves a
  running container behind. Deleting an `error` workspace that still has a
  container goes through the manager.
- Start/stop transitions are conditional updates, so two concurrent starts can
  no longer launch two containers.
- Archive downloads and directory sizes no longer follow symlinks a user
  planted inside a workspace; clone refuses a pre-existing destination.
- Favicon lookups check every host they connect to, including redirect hops,
  and are bounded to 30 s. Preview capture caps what it reads from the
  container and the stripe sizes it decodes.
- OIDC: a string `groups` claim is no longer a substring match for the admin
  group; the issuer check no longer depends on the discovery document alone.
- Admin settings reject `Infinity` CPU limits (which broke every launch) and
  validate the GPU render node path.
- Passwords over bcrypt's 72-byte limit return 400 instead of 500.
- Tailscale `ts_exit_node` and `login_server` are validated; they were joined
  into `tailscale up` arguments unescaped.
- Helper scripts are staged atomically; the readiness probe no longer re-pulls
  its helper image every 10 s per stuck workspace.
- LAN-TLS override redirects HTTP to the published HTTPS port
  (`COVE_HTTPS_PORT`), and the CSP admits the subdomain-mode preview WebSocket.

### Still open (tracked, not in this release)

- Subpath routing mode frames streams same-origin with the app. An admin
  opening another user's workspace now gets an explicit warning, but the real
  fix is subdomain routing; multi-user installs should set
  `COVE_WORKSPACE_DOMAIN`.
- The stream signing key is shared by all agents. Per-zone derivation needs a
  re-enrollment step and is planned for 1.2.
- Per-user workspace quotas and zone-cert expiry monitoring/renewal.
