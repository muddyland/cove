from datetime import datetime
from typing import Optional
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    event,
    func,
    text,
    update,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from server.db import Base


class User(Base):
    __tablename__ = "user"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    password_hash: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    auth_provider: Mapped[str] = mapped_column(String(16), nullable=False, default="local")
    oidc_sub: Mapped[Optional[str]] = mapped_column(String(256), unique=True, nullable=True)
    is_admin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    tokens_valid_from: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    # Per-user grant for Docker-in-Docker: the sidecar runs a PRIVILEGED nested
    # daemon (host root for whoever holds it), so beyond the deployment-wide
    # toggle an admin must grant it per account. Admins are always allowed.
    docker_allowed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("0")
    )
    # Per-user SSH key, injected into containers' ~/.ssh by default. The private
    # key is encrypted at rest; the public key + type are not secret (shown so the
    # user can copy the public key elsewhere).
    ssh_private_key: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ssh_public_key: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ssh_key_type: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    # Zone access. False: every enrolled zone (the default). True: only the zones
    # listed in user_zone (possibly none). Admins always have every zone.
    zones_restricted: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("0")
    )
    # Workspace caps (server.workspace_limits). None: the deployment default
    # (Admin -> Settings); 0: no limit; N: at most N.
    max_workspaces: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    max_running: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # Local network only (server.lan_access): sign-in, sessions, the API and
    # workspace streams all refuse requests from outside the LAN networks.
    lan_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("0"))
    # Two-factor sign-in for local accounts (server.mfa, server.passkeys). The
    # TOTP secret is encrypted at rest; totp_last_step stops a code being used
    # twice. require_2fa: this account must set up 2FA at its next sign-in
    # (Admin -> Settings can also require it of every local account).
    totp_secret: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    totp_last_step: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    require_2fa: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("0"))
    # The workspace Cove opens right after this account signs in, started first
    # if it's halted (server.auto_launch). Its public_id; None: the dashboard.
    # The user sets it in Preferences, or an admin does in Admin -> Users, and
    # an admin can lock it: the user can then neither change it nor delete that
    # workspace. Cleared when the workspace is deleted (see the listener below).
    auto_launch_workspace_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    auto_launch_locked: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("0")
    )

    workspaces: Mapped[list["Workspace"]] = relationship(
        "Workspace", back_populates="user", cascade="all, delete-orphan"
    )
    vpn_profiles: Mapped[list["VpnProfile"]] = relationship(
        "VpnProfile", cascade="all, delete-orphan", order_by="VpnProfile.id"
    )
    tailscale_profiles: Mapped[list["TailscaleProfile"]] = relationship(
        "TailscaleProfile", cascade="all, delete-orphan", order_by="TailscaleProfile.id"
    )
    zone_links: Mapped[list["UserZone"]] = relationship(
        "UserZone", cascade="all, delete-orphan", passive_deletes=True
    )
    passkeys: Mapped[list["WebAuthnCredential"]] = relationship(
        "WebAuthnCredential", cascade="all, delete-orphan", passive_deletes=True,
        order_by="WebAuthnCredential.id",
    )
    recovery_codes: Mapped[list["RecoveryCode"]] = relationship(
        "RecoveryCode", cascade="all, delete-orphan", passive_deletes=True
    )

    @property
    def totp_enabled(self) -> bool:
        return bool(self.totp_secret)

    @property
    def passkey_count(self) -> int:
        return len(self.passkeys)

    @property
    def has_2fa(self) -> bool:
        return self.totp_enabled or bool(self.passkeys)

    @property
    def allowed_zone_ids(self) -> list[int]:
        """Zones a restricted user may use (meaningless when unrestricted)."""
        return sorted(link.zone_id for link in self.zone_links)


class WorkspaceImage(Base):
    __tablename__ = "workspace_image"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    docker_image: Mapped[str] = mapped_column(String(256), nullable=False)
    image_type: Mapped[str] = mapped_column(String(16), nullable=False, default="desktop")
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    internal_port: Mapped[int] = mapped_column(
        Integer, nullable=False, default=3000, server_default=text("3000")
    )
    # For browser images: the env var used to pass a startup URL (e.g. CHROME_CLI).
    # NULL for non-browser images.
    url_env: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    # Project logo URL (from the LinuxServer API project_logo field), for display.
    logo_url: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    # Baked 512x512 PWA icon: the project logo with a small Cove watermark,
    # composited once at catalog-sync time (see server.icons) and embedded into
    # this image's per-workspace manifest. NULL until baked (falls back to the
    # raw logo). Cleared when logo_url changes so the next sync re-bakes it.
    icon_png: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    # The upstream catalog entry this row came from (CatalogEntry.key, e.g.
    # "lscr.io/linuxserver/blender:latest"); NULL for an admin's own image.
    catalog_key: Mapped[Optional[str]] = mapped_column(String(256), nullable=True, index=True)
    # Upstream category, e.g. "Image Editor" (comma-separated when several).
    category: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    # Explicit capability values (JSON object, see server.capabilities): what the
    # catalog sync detected or an admin set. Missing names use the type default.
    capabilities: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Fields an admin changed away from upstream (JSON list: "name",
    # "description", "logo_url", "image_type", "internal_port", "url_env",
    # "category", "cap:<capability>"). A sync never overwrites these.
    overrides: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Upstream changed a field the admin overrides: JSON {field: upstream value},
    # shown in Admin → Images until resolved (use upstream / keep mine).
    conflicts: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    workspaces: Mapped[list["Workspace"]] = relationship("Workspace", back_populates="image")


class Zone(Base):
    """A node that runs workspace containers. Zone id 0 is the implicit "local"
    zone — the control plane's own Docker daemon (seeded by a data migration).
    Remote zones are enrolled agent nodes the control plane dials over mTLS."""

    __tablename__ = "zone"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    public_id: Mapped[str] = mapped_column(
        String(64), unique=True, index=True, nullable=False, default=lambda: uuid4().hex
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    # Lifecycle: pending -> enrolling -> enrolled -> offline / error.
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    # The agent's single mTLS port that the control plane DIALS — it fronts
    # everything (workspace streams, the agent API, and the policy-filtered
    # Docker proxy). There is no separately-exposed Docker port.
    endpoint_host: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    endpoint_port: Mapped[int] = mapped_column(
        Integer, nullable=False, default=8443, server_default=text("8443")
    )
    # Enrollment (Phase 3): sha256 of the one-time token + single-use bookkeeping.
    enroll_token_hash: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    enroll_token_expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    enroll_consumed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    # mTLS material (Phase 2/3). Public certs in the clear; the CP's per-zone
    # client private key is encrypted at rest (encrypt_secret, enc:v1: prefix).
    ca_cert_pem: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    server_cert_pem: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    client_cert_pem: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    client_key_enc: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    agent_fingerprint: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    # A SECOND client cert (CN cove-edge-<id>) the central Traefik presents when
    # relaying browser traffic to the agent. Distinct from the control plane's
    # cove-cp-<id> cert so a relayed request can never satisfy the agent's CN pin
    # on its API/Docker paths. Issued at enrollment; older zones get one lazily.
    edge_cert_pem: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    edge_key_enc: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    enrolled_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    last_seen_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    # Per-zone GPU settings. Each zone host has its own GPU, so its render node
    # and that node's group differ from the control plane's. NULL inherits the
    # global value from Administration → Settings. The local zone (id 0) always
    # uses the global settings.
    gpu_accel: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    gpu_render_node: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    gpu_render_gid: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # Docker-in-Docker on this zone (admin opt-in; also needs the global master
    # toggle). The agent enforces its own opt-in on top (COVE_AGENT_ALLOW_DIND on
    # the zone host): the sidecar is privileged, so turning this on only takes
    # effect where the host's operator agreed to it.
    docker_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("0")
    )
    # What the agent last reported about its own DinD opt-in (NULL = not asked
    # yet / agent too old to say).
    agent_allows_docker: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)


class Workspace(Base):
    __tablename__ = "workspace"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    public_id: Mapped[str] = mapped_column(
        String(64), unique=True, index=True, nullable=False, default=lambda: uuid4().hex
    )
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("user.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="creating")
    workspace_type: Mapped[str] = mapped_column(String(16), nullable=False, default="desktop")
    container_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    container_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    # Which zone (node) this workspace runs on. 0 = the local control-plane daemon
    # (the default). A workspace is pinned to exactly one zone; moving it requires
    # an explicit migration that copies its /config to the destination zone.
    zone_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("zone.id"), nullable=False, default=0, server_default=text("0")
    )
    use_tailscale: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("0")
    )
    # Route egress through the user's Gluetun VPN sidecar (mutually exclusive with
    # use_tailscale). VPN details (config file + secrets) are stored per-user.
    use_gluetun: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("0")
    )
    # Which of the owner's saved profiles the routing sidecar uses. NULL means
    # "the owner's first profile" (and is what pre-profile rows hold until the
    # data migration fills it in). Plain integers rather than FKs: deleting a
    # profile that a workspace still names is refused by the API instead.
    gluetun_profile_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    tailscale_profile_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    gluetun_profile: Mapped[Optional["VpnProfile"]] = relationship(
        "VpnProfile",
        primaryjoin="foreign(Workspace.gluetun_profile_id) == VpnProfile.id",
        viewonly=True,
    )
    tailscale_profile: Mapped[Optional["TailscaleProfile"]] = relationship(
        "TailscaleProfile",
        primaryjoin="foreign(Workspace.tailscale_profile_id) == TailscaleProfile.id",
        viewonly=True,
    )
    # Ephemeral: skip the persistent /config bind mount entirely, so no data is
    # saved between sessions (the home lives only in the container's layer).
    ephemeral: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("0")
    )
    # `docker run --rm` for a workspace: delete the record once its container
    # stops, rather than leaving a card in the grid that can only ever start
    # blank. Gated on ephemeral — on a persistent workspace this would throw
    # away saved data, which is what Purge is for and asks about explicitly.
    auto_remove: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("0")
    )
    # Opt-in for direct (raw-bridge) egress to the admin-configured LAN subnets.
    # Only takes effect when the admin master toggle + LAN subnets are also set;
    # tailnet-routed LAN access is independent of this flag.
    lan_access: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("0")
    )
    # Per-workspace Tailscale routing options (auth_key + login_server stay per-user).
    ts_exit_node: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    ts_accept_routes: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("1")
    )
    ts_accept_dns: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("1")
    )
    image_id: Mapped[int] = mapped_column(Integer, ForeignKey("workspace_image.id"), nullable=False)
    target_url: Mapped[Optional[str]] = mapped_column(String(2048), nullable=True)
    # Open target_url in the browser's full-screen kiosk mode (no browser chrome).
    kiosk: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("0")
    )
    # Kiosk extras (browser images only): force dark mode, and keep the
    # right-click context menu / refresh (uses --start-fullscreen vs --kiosk).
    kiosk_dark: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("0")
    )
    kiosk_menu: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("0")
    )
    # Use custom (public) DNS resolvers instead of the Docker/host default. When
    # enabled, the container's resolver forwards to ``dns_servers`` (or sensible
    # public defaults if none are listed) rather than the local network's DNS.
    custom_dns: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("0")
    )
    # Space/comma separated DNS server IPs (e.g. "1.1.1.1 9.9.9.9").
    dns_servers: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    # Per-workspace distro packages (universal-package-install Docker Mod), free
    # text — pipe/comma/space separated package names.
    install_packages: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    # Per-workspace proot-apps (installed via the bundled init script), free text.
    proot_apps: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    # Per-workspace AppImage app URLs (downloaded + extracted + given a desktop
    # launcher by the bundled init script). Free text — newline/comma/space sep.
    appimages: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    # Whether in-container sudo is allowed. When False, the container gets the
    # no-new-privileges flag which blocks setuid (sudo).
    allow_sudo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("1")
    )
    # Inject the owner's account SSH key into this container's ~/.ssh. On by
    # default; can be disabled per workspace.
    inject_ssh_key: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("1")
    )
    # Use Wayland for the pixelflux/Selkies stream (on by default). Disable to
    # force the X11 fallback (PIXELFLUX_WAYLAND=false) when an app has Wayland
    # compatibility issues.
    pixelflux_wayland: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("1")
    )
    # Opt-in: clear a stale browser single-instance lock from the persistent
    # profile before launch (browser workspaces that won't start after an unclean
    # halt). Off by default. See scripts/clear-browser-lock.sh.
    clear_browser_lock: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("0")
    )
    # Opt-in: bind-mount the host DRI render node and set DRINODE/DRI_NODE so the
    # Selkies stream uses VAAPI hardware encode. Off by default; only effective
    # when the admin master toggle (workspace_gpu_accel) is on and the host has a
    # usable GPU. Hardware *encode* also requires Wayland streaming.
    gpu_accel: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("0")
    )
    # Opt-in: run a per-workspace Docker-in-Docker sidecar so the workspace can
    # build/run containers for development. The host Docker socket is NEVER
    # exposed — a nested (privileged) daemon runs in an isolated sidecar sharing
    # the workspace's netns + egress guard. Only effective when the admin master
    # toggle (workspace_docker) is on. See docker_manager._launch_dind_sidecar.
    use_docker: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("0")
    )
    # Share the user's persistent /config profile with their other shared-profile
    # workspaces instead of getting a private per-workspace home. Lets multiple
    # distros share one home (dotfiles, proot apps, VSCodium workspaces, ...). The
    # shared profile is per-user and is NEVER removed when a container/workspace is
    # deleted — see docker_manager._resolve_mount / delete_workspace_storage.
    shared_profile: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("0")
    )
    volume_name: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    stopped_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    # When the row last entered its current status. Anchors the reconciler's
    # transient-state timeouts (creating/stopping/migrating) so a control-plane
    # restart can't false-time-out a long-running transition (unlike created_at,
    # which is stale for a restarted workspace). Null on pre-upgrade rows.
    status_changed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    # When the user last pushed back the max-runtime auto-halt ("Extend"). The
    # runtime limit counts from the later of this and started_at. Cleared on start.
    runtime_extended_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # A still frame of the workspace's screen, captured from its own Selkies
    # stream once the stream comes up at launch (see server.preview). Doubles as
    # the launch readiness signal: a decodable frame proves the stream really
    # works, which an HTTP 200 from nginx does not.
    #
    # Cleared on halt/purge — a stopped workspace must not keep showing what was
    # last on its screen. Lives in the DB rather than on disk so it inherits the
    # deployment's at-rest encryption (COVE_DB_ENCRYPTION_KEY) and is removed
    # transactionally with the row.
    preview_jpg: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True)
    preview_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    # The favicon of the site a browser workspace opens, fetched and normalized
    # to a PNG by server.favicons — the workspace's icon everywhere it's drawn.
    # NULL unless this workspace opens exactly one site whose icon we could
    # decode; the card then falls back to the browser image's project logo.
    # ``favicon_origin`` records which site the stored icon belongs to, so an
    # edit that re-points the workspace refetches and an unchanged one doesn't.
    favicon_png: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True)
    favicon_origin: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    favicon_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    user: Mapped["User"] = relationship("User", back_populates="workspaces")
    image: Mapped["WorkspaceImage"] = relationship("WorkspaceImage", back_populates="workspaces")

    @property
    def capabilities(self) -> dict[str, bool]:
        """What this workspace's image can do *now* (server.capabilities): the
        options a launch applies and the edit form offers. Falls back to the
        defaults of ``workspace_type`` when the image row is gone."""
        from server import capabilities

        return capabilities.for_workspace(self)

    @property
    def takes_permissions(self) -> bool:
        """Whether in-container permissions (sudo, an SSH key) mean anything here
        (the ``permissions`` capability).

        A browser or link workspace runs one kiosk-ish program with no terminal:
        an injected key has nothing to use it, and sudo only drops
        no-new-privileges for no gain. Desktops and single-app images (VSCodium's
        terminal, say) genuinely use both.
        """
        return self.capabilities["permissions"]

    @property
    def kind(self) -> str:
        """The workspace's type as its image defines it *now*. ``workspace_type``
        is a copy taken at creation, so it goes stale when an admin retypes the
        image or a catalog reset corrects one (an app seeded as ``desktop``)."""
        return self.image.image_type if self.image is not None else self.workspace_type
    zone: Mapped[Optional["Zone"]] = relationship("Zone")


class UserTailscale(Base):
    __tablename__ = "user_tailscale"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("user.id"), unique=True, nullable=False
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    auth_key: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    login_server: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    # Legacy columns — Tailscale routing options moved to the Workspace level.
    # Still mapped (with defaults) so inserts satisfy the NOT NULL constraint that
    # exists in databases created before the move. Not exposed in the API.
    exit_node: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    accept_routes: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("1")
    )
    accept_dns: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("1")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )


class UserGluetun(Base):
    """Per-user Gluetun VPN config: a custom OpenVPN/Wireguard config file plus
    optional credential overrides. The config file and secrets are encrypted at
    rest (they carry VPN credentials)."""

    __tablename__ = "user_gluetun"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("user.id"), unique=True, nullable=False
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # "openvpn" or "wireguard".
    vpn_type: Mapped[str] = mapped_column(String(16), nullable=False, default="openvpn")
    # The uploaded .ovpn / wg .conf file contents (encrypted at rest).
    config_file: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    config_filename: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    # Optional direct-secret overrides (encrypted). When set, these override the
    # corresponding values inside the config file.
    wireguard_private_key: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    openvpn_user: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    openvpn_password: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )


class VpnProfile(Base):
    """One saved Gluetun VPN connection. A user can keep several (e.g. two
    WireGuard keys for the same provider, or different providers) and pick one
    per workspace.

    ``mode`` is ``custom`` (an uploaded .ovpn / wg .conf, as before) or
    ``provider`` (gluetun's built-in provider support: provider name + key or
    credentials + optional server filters, no file). Every secret and the
    config file are encrypted at rest; the server filters and WireGuard
    interface addresses are not secret."""

    __tablename__ = "vpn_profile"
    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_vpn_profile_user_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("user.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    mode: Mapped[str] = mapped_column(String(16), nullable=False, default="custom")
    provider: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    # "openvpn" or "wireguard".
    vpn_type: Mapped[str] = mapped_column(String(16), nullable=False, default="openvpn")
    config_file: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    config_filename: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    wireguard_private_key: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    wireguard_preshared_key: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    wireguard_addresses: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    openvpn_user: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    openvpn_password: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    server_countries: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    server_cities: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    server_hostnames: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )


class TailscaleProfile(Base):
    """One saved Tailscale identity: an auth key (encrypted at rest) and an
    optional control server, so a user can join workspaces to different
    tailnets / Headscale servers or use separate keys (e.g. tagged vs
    untagged)."""

    __tablename__ = "tailscale_profile"
    __table_args__ = (
        UniqueConstraint("user_id", "name", name="uq_tailscale_profile_user_name"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("user.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    auth_key: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    login_server: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )


class AppSetting(Base):
    __tablename__ = "app_setting"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    user_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    username: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    detail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ip: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)


class TrashEntry(Base):
    """A soft-deleted file/dir from the file browser.

    The *metadata* lives here (in the control-plane DB) for every zone; the *bytes*
    live under ``{base}/{username}/.trash/{token}/{name}`` on the owning zone's
    filesystem (zone 0 = local, otherwise the agent's disk). The control plane owns
    all bookkeeping so restore/purge/expiry work identically for local and remote
    zones — the agent only ever moves bytes. Rows past ``expires_at`` are swept by
    the periodic purge task in ``main._trash_purge_monitor``.
    """

    __tablename__ = "trash_entry"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("user.id"), index=True, nullable=False
    )
    # Zone the bytes live on (0 = local control plane).
    zone_id: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    # Opaque per-item directory name under .trash/ (keeps names collision-free).
    token: Mapped[str] = mapped_column(String(64), nullable=False)
    # Path (relative to the user's storage base) the item was deleted from, and its
    # display name, so it can be restored to where it came from.
    original_path: Mapped[str] = mapped_column(String(4096), nullable=False)
    name: Mapped[str] = mapped_column(String(512), nullable=False)
    is_dir: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    deleted_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    user: Mapped["User"] = relationship("User")


class ThinClient(Base):
    """A kiosk device (Debian + sway + locked-down Chromium) that shows the Cove
    SPA. Its agent dials OUT to Cove (long-poll over HTTPS), so a thin client
    never needs an inbound port. Cove holds the desired policy; the device
    reports its state and runs the commands queued for it."""

    __tablename__ = "thin_client"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    public_id: Mapped[str] = mapped_column(
        String(64), unique=True, index=True, nullable=False, default=lambda: uuid4().hex
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    location: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    # pending (never enrolled) -> enrolled. Online/offline is derived from last_seen_at.
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    # Single-use enrolment code (sha256 of the normalised code) + its lifetime.
    enroll_token_hash: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    enroll_token_expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    enroll_consumed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    # sha256 of the long-lived bearer token the agent authenticates with.
    device_token_hash: Mapped[Optional[str]] = mapped_column(
        String(128), unique=True, index=True, nullable=True
    )
    enrolled_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    last_seen_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    # What the agent last reported (JSON object; untrusted, display-only).
    state_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Desired policy (JSON, validated by schemas.ThinClientPolicy) and a counter
    # bumped on every change so the agent knows when to re-apply it.
    policy_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    policy_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    # Every token and browser binding minted for this device before this instant
    # is revoked. Signing out a thin client bumps it — and only it, so a kiosk
    # timing out never signs the same user out of their other browsers.
    session_valid_from: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    # Who is signed in on it right now (best effort; cleared on sign-out).
    session_user_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    session_username: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    session_started_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    # One-time browser binding ticket the agent opens Chromium with.
    ticket_hash: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    ticket_expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    # When a browser last bound to this device. The agent restarts Chromium if a
    # launch never binds, so a kiosk can't quietly run unscoped sessions.
    bound_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    # "Keep awake" override: treat the device as active until this instant.
    keep_awake_until: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    screenshot_png: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True)
    screenshot_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())

    commands: Mapped[list["ThinClientCommand"]] = relationship(
        "ThinClientCommand", cascade="all, delete-orphan", order_by="ThinClientCommand.id"
    )


class ThinClientCommand(Base):
    """A command queued for a thin client: queued -> sent -> done | failed."""

    __tablename__ = "thin_client_command"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    client_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("thin_client.id", ondelete="CASCADE"), index=True, nullable=False
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    args_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    result: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class UserZone(Base):
    """A zone a zone-restricted user may use (see User.zones_restricted)."""

    __tablename__ = "user_zone"

    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
    )
    zone_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("zone.id", ondelete="CASCADE"), primary_key=True
    )


class IntegrationToken(Base):
    """A long-lived bearer token for a home-automation integration (Home
    Assistant). It works only on ``/api/integration/v1``, never as a session,
    so a leaked token can read Cove's counters and, with the ``control`` scope,
    drive thin clients, but can't reach workspaces, files or administration.
    Only its sha256 is stored; the plaintext is shown once."""

    __tablename__ = "integration_token"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    # The first characters of the token, so an admin can tell tokens apart.
    prefix: Mapped[str] = mapped_column(String(16), nullable=False)
    # "read" (stats only) or "control" (stats + thin client commands).
    scope: Mapped[str] = mapped_column(String(16), nullable=False, default="read")
    created_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    last_used_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    last_used_ip: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)


class WebAuthnCredential(Base):
    """A passkey or security key registered to a local account (server.passkeys)."""

    __tablename__ = "webauthn_credential"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("user.id", ondelete="CASCADE"), nullable=False, index=True)
    # base64url of the authenticator's credential id.
    credential_id: Mapped[str] = mapped_column(String(1400), unique=True, nullable=False)
    public_key: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    sign_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    transports: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    last_used_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class RecoveryCode(Base):
    """A one-time 2FA recovery code; only its sha256 is stored."""

    __tablename__ = "recovery_code"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("user.id", ondelete="CASCADE"), nullable=False, index=True)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    used_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


@event.listens_for(Workspace, "after_delete")
def _forget_auto_launch(mapper, connection, target: Workspace) -> None:
    """A deleted workspace stops being anyone's sign-in workspace, lock and all.
    Every delete path (the owner's, the stop of an auto-remove workspace, the
    manager's teardown) goes through the ORM, so this one hook covers them."""
    connection.execute(
        update(User.__table__)
        .where(User.__table__.c.auto_launch_workspace_id == target.public_id)
        .values(auto_launch_workspace_id=None, auto_launch_locked=False)
    )


class CatalogEntry(Base):
    """One launchable upstream image ref (server.catalog_sync): what Admin →
    Images → Browse catalog lists. Rows are never deleted: an image that leaves
    upstream is marked ``removed``, and ``hidden`` (set when an admin deletes
    the image it became) keeps the sync from bringing it back."""

    __tablename__ = "catalog_entry"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # The docker ref, e.g. "lscr.io/linuxserver/webtop:ubuntu-kde".
    key: Mapped[str] = mapped_column(String(256), unique=True, nullable=False)
    base_name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    tag: Mapped[str] = mapped_column(String(128), nullable=False, default="latest")
    tag_desc: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    image_type: Mapped[str] = mapped_column(String(16), nullable=False, default="app")
    internal_port: Mapped[int] = mapped_column(Integer, nullable=False, default=3000)
    url_env: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    category: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    logo_url: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    project_url: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    github_url: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    # Comma list, e.g. "x86_64,arm64".
    architectures: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    # Detected capability values (JSON object), only those differing from the
    # image's base capabilities.
    capabilities: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # 'available' | 'deprecated' | 'removed'
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="available")
    hidden: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    featured: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    upstream_version: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    stars: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    monthly_pulls: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    changed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class CatalogSource(Base):
    """Probe cache, one row per upstream image (server.catalog_sync): whether
    its repo builds on baseimage-selkies, its start-URL variable, browser engine
    and Wayland support. A failed re-probe keeps the facts of the last good one
    (``last_ok_at`` set) and only flips ``ok`` / ``error``."""

    __tablename__ = "catalog_source"

    base_name: Mapped[str] = mapped_column(String(128), primary_key=True)
    # Upstream version (API ``version``) the facts were probed at.
    version: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    probed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    ok: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_selkies: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    url_env: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    # 'chromium' | 'firefox' (browsers only)
    engine: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    wayland: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # When the facts above were last probed successfully (NULL = never).
    last_ok_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class ImageUpdateState(Base):
    """Cached "is the local copy current?" per image and zone, written by the
    scheduled and manual update checks (server.catalog_sync)."""

    __tablename__ = "image_update_state"

    image_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("workspace_image.id", ondelete="CASCADE"), primary_key=True
    )
    zone_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    up_to_date: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    local_digest: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    remote_digest: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    checked_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    detail: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
