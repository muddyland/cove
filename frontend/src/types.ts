export interface User {
  id: number
  username: string
  is_admin: boolean
  docker_allowed: boolean
  /** False: every zone. True: only allowed_zone_ids. Admins always have every zone. */
  zones_restricted: boolean
  allowed_zone_ids: number[]
  /** Per-account workspace caps: null follows the deployment default, 0 = no limit. */
  max_workspaces: number | null
  max_running: number | null
  /** Sign-in, sessions and streams only from the LAN networks (Admin → Settings). */
  lan_only: boolean
  /** Two-factor sign-in (local accounts). */
  totp_enabled: boolean
  passkey_count: number
  require_2fa: boolean
  /** The workspace (public_id) Cove opens right after sign-in; null: the dashboard. */
  auto_launch_workspace_id: string | null
  /** Set by an admin: the user can't change it or delete that workspace. */
  auto_launch_locked: boolean
  auth_provider: string
  created_at: string
  last_login_at: string | null
}

/** An admin creating a workspace for an account (Admin → Users). */
export interface AdminWorkspaceCreate {
  name: string
  image_id: number
  zone_id: number
  target_url?: string | null
  /** Make it the account's sign-in workspace (default), and lock that. */
  auto_launch: boolean
  locked: boolean
}

/** What the admin user form submits (password only when set). */
export interface UserFormPayload {
  username: string
  password?: string
  is_admin: boolean
  docker_allowed: boolean
  zones_restricted: boolean
  allowed_zone_ids: number[]
  max_workspaces: number | null
  max_running: number | null
  lan_only: boolean
  require_2fa: boolean
}

/** What the password step of sign-in answers. */
export type LoginStep =
  | { access_token: string }
  | { mfa_required: true; mfa_token: string; methods: ('totp' | 'passkey' | 'recovery')[] }
  | { mfa_setup_required: true; mfa_token: string }

export interface TwoFactorStatus {
  available: boolean
  passkeys_enabled?: boolean
  required: boolean
  totp: boolean
  recovery_codes_left: number
  passkeys: { id: number; name: string; created_at: string; last_used_at: string | null; transports: string[] }[]
}

export interface TotpSetup {
  secret: string
  uri: string
  /** data: URL of an SVG QR code */
  qr: string
  setup_token: string
}

/** WebAuthn options as JSON (binary fields base64url) plus the signed state to send back. */
export interface WebAuthnChallenge {
  options: Record<string, any>
  state: string
}

/** Enrolment answers: recovery codes on the first factor; a session when finishing setup at sign-in. */
export interface EnrolResult {
  recovery_codes?: string[]
  access_token?: string
}

/** What Cove sees of the admin's own request (Admin → Settings → Sign-in). */
export interface NetworkCheck {
  client_ip: string
  is_lan: boolean
  forwarded_for: string[]
  claimed: string[]
  warning: string | null
}

/** The caller's workspace caps and usage; 0 = no limit. */
export interface WorkspaceLimits {
  max_workspaces: number
  max_running: number
  workspaces: number
  running: number
}

export interface AuthConfig {
  oidc_enabled: boolean
  oidc_provider_name: string
  needs_setup: boolean
  oidc_only: boolean
  /** Passkey sign-in works on this server (COVE_APP_ORIGIN is a domain name). */
  passkeys?: boolean
}

export type ImageType = 'desktop' | 'browser' | 'link' | 'app'

export interface ExtensionInfo {
  // False when a build ships without the vendored extension.
  available: boolean
  version: string | null
  size_bytes: number
  filename: string
}

export interface BrowserFeatures {
  // Start-up options this browser image honours; the launcher hides the rest
  // rather than passing a flag the browser ignores.
  kiosk: boolean
  fullscreen: boolean
  dark: boolean
}

export interface WorkspaceImage {
  id: number
  name: string
  docker_image: string
  image_type: ImageType
  description: string | null
  internal_port: number
  url_env: string | null
  enabled: boolean
  logo_url: string | null
  created_at: string
  // Upstream category, e.g. "Image Editor" (comma-separated when several).
  category?: string | null
  // Effective capabilities: which launch/edit options this image supports.
  // Gate UI on these, never on image_type / url_env directly.
  capabilities: Capabilities
  // Which start-up options this image's browser honours (all false for a
  // non-browser image). Mirrors capabilities.kiosk/fullscreen/dark.
  browser: BrowserFeatures
}

export const CAPABILITY_NAMES = [
  'start_url', 'kiosk', 'fullscreen', 'dark', 'wayland', 'launchers',
  'packages', 'permissions', 'docker', 'gpu', 'browser_lock', 'shared_profile',
] as const
export type CapabilityName = typeof CAPABILITY_NAMES[number]
export type Capabilities = Record<CapabilityName, boolean>

export type WorkspaceStatus = 'creating' | 'running' | 'stopping' | 'migrating' | 'stopped' | 'error'

export interface WorkspaceStats {
  cpu_pct: number
  mem_used: number
  mem_limit: number
  mem_pct: number
  tailscale_ip?: string | null
}

export interface TailscaleStatus {
  available: boolean
  output: string
}

export interface ContainerLogs {
  source: 'desktop' | 'tailscale' | 'gluetun'
  available: boolean
  output: string
}

export interface ProotApp {
  // Default-repository app name; null for an app installed from another image.
  name: string | null
  // Upstream display name and icon, when known.
  full_name: string | null
  icon_url: string | null
  description?: string | null
  category?: string | null
  repo_url?: string | null
  folder: string
  installed: boolean
  downloading: boolean
  // In the workspace's saved list, so it's reinstalled on boot and migration.
  in_config: boolean
  installed_digest: string | null
  latest_digest: string | null
  // null when unknown (not checked, or the registry couldn't be reached).
  update_available: boolean | null
}

export interface ProotApps {
  available: boolean
  arch: string | null
  checked: boolean
  // A catalog app's latest build couldn't be resolved (apps outside the catalog aren't checked).
  check_failed: boolean
  apps: ProotApp[]
}

export interface AppImageApp {
  // Install directory, derived from the URL it came from.
  slug: string
  name: string
  // Where it was downloaded from; null for one installed before Cove recorded
  // provenance, so updating it needs a URL.
  url: string | null
  size_kb: number
  installed_at: number | null
  // False for one in the saved list that isn't on disk (e.g. after a migration).
  installed?: boolean
}

export interface ProotAppMeta {
  full_name: string | null
  icon_url: string | null
  // Upstream's summary and category; repo_url only when its GitHub repo is known.
  description?: string | null
  category?: string | null
  repo_url?: string
}

export type ProotTaskOp = 'install' | 'update' | 'remove'
export type ProotTaskState = 'queued' | 'running' | 'done' | 'failed' | 'interrupted'

export type AppKind = 'proot' | 'appimage'

export interface ProotTask {
  id: string
  kind: AppKind
  op: ProotTaskOp
  state: ProotTaskState
  exit_code: number | null
  apps: string[]
  failed_apps: string[]
  current_app: string | null
  done_count: number
  // Epoch seconds, from the workspace's clock.
  created_at: number | null
  started_at: number | null
  finished_at: number | null
  // Queued by the workspace coming up (its missing saved apps), not by a user.
  boot?: boolean
}

export interface WorkspaceProotTasks {
  workspace_id: number
  workspace_name: string
  tasks: ProotTask[]
}

export interface Workspace {
  id: number
  public_id: string
  user_id: number
  name: string
  status: WorkspaceStatus
  workspace_type: ImageType
  container_id: string | null
  container_name: string | null
  zone_id: number
  zone_name: string | null
  image_id: number
  image_name: string
  image_logo: string | null
  target_url: string | null
  kiosk: boolean
  kiosk_dark: boolean
  kiosk_menu: boolean
  stream_url: string | null
  created_at: string
  started_at: string | null
  stopped_at: string | null
  error_message: string | null
  // When the server-side screen capture was taken (null if there is none). The
  // image is fetched separately; this only says whether to ask, and changes when
  // a newer frame exists.
  preview_at: string | null
  // When the site favicon was fetched, or null if this workspace has none (not a
  // browser, several sites open, or nothing decodable at the site). The PNG is
  // fetched separately; this says whether to ask, and changes when it's refetched.
  favicon_at: string | null
  // Running AND its stream has rendered a first frame (or the server's fallback
  // window for uncapturable images passed). Connect on this, not on status: a
  // stream opened before Selkies renders never recovers without a reload.
  connectable: boolean
  browser: BrowserFeatures
  // The image's effective capabilities (what options this workspace supports).
  capabilities: Capabilities
  use_tailscale: boolean
  use_gluetun: boolean
  tailscale_profile_id: number | null
  gluetun_profile_id: number | null
  routing_profile_name: string | null
  ephemeral: boolean
  auto_remove: boolean
  lan_access: boolean
  ts_exit_node: string | null
  ts_accept_routes: boolean
  ts_accept_dns: boolean
  custom_dns: boolean
  dns_servers: string | null
  install_packages: string | null
  proot_apps: string | null
  appimages: string | null
  allow_sudo: boolean
  inject_ssh_key: boolean
  pixelflux_wayland: boolean
  clear_browser_lock: boolean
  gpu_accel: boolean
  use_docker: boolean
  shared_profile: boolean
  // Live image download while a launch is still pulling (null otherwise). The
  // total grows as layers are discovered, so treat it as an estimate.
  pull_progress: PullProgress | null
  // When the user last pushed back the max-runtime auto-halt (see /extend).
  runtime_extended_at: string | null
  /** Where the stream is open right now ("Firefox on Linux", "Desk (thin client)"), and since when. */
  in_use_by?: string | null
  in_use_since?: string | null
}

export interface PullProgress {
  current: number
  total: number
  layers: number
}

export interface RuntimePolicy {
  // Admin max runtime in hours; 0 = unlimited.
  max_hours: number
}

export interface LanPolicy {
  enabled: boolean
  subnets: string[]
}

export interface GpuPolicy {
  enabled: boolean
}

export interface DockerPolicy {
  enabled: boolean
}

// A saved Tailscale identity (auth key + optional control server). The key is
// never returned, only whether one is stored.
export interface TailscaleProfile {
  id: number
  name: string
  has_auth_key: boolean
  login_server: string | null
  // Why it can't be used yet (null when ready).
  problem: string | null
  // Names of the workspaces that route through it.
  used_by: string[]
}

export type VpnType = 'openvpn' | 'wireguard'

// One of gluetun's built-in providers that works from a key / login alone.
export interface VpnProvider {
  value: string
  label: string
  types: VpnType[]
  wg_addresses: boolean
  wg_preshared_key: boolean
}

// A saved Gluetun VPN connection: an uploaded config file ("custom") or a
// built-in provider with a key / login. Secrets come back as presence flags.
export interface VpnProfile {
  id: number
  name: string
  mode: 'custom' | 'provider'
  provider: string | null
  provider_label: string | null
  vpn_type: VpnType
  has_config: boolean
  config_filename: string | null
  has_wireguard_private_key: boolean
  has_wireguard_preshared_key: boolean
  wireguard_addresses: string | null
  has_openvpn_user: boolean
  has_openvpn_password: boolean
  server_countries: string | null
  server_cities: string | null
  server_hostnames: string | null
  problem: string | null
  used_by: string[]
  // Running/starting workspace holding this profile's one connection.
  active_in: string | null
}

export interface SshKeyConfig {
  has_key: boolean
  public_key: string | null
  key_type: string | null
  fingerprint: string | null
}

export interface FileEntry {
  name: string
  type: 'dir' | 'file'
  size: number
  modified: string
}

export interface FileListing {
  path: string
  entries: FileEntry[]
}

export interface TrashEntry {
  id: number
  zone_id: number
  original_path: string
  name: string
  is_dir: boolean
  size: number
  deleted_at: string
  expires_at: string
}

export interface AppSettings {
  tailscale_image: string
  gluetun_image: string
  workspace_lan_access: boolean
  workspace_lan_subnets: string
  workspace_no_new_privileges: boolean
  workspace_max_runtime_hours: number
  workspace_cpu_limit: number
  workspace_memory_limit_mb: number
  workspace_pids_limit: number
  workspace_gpu_accel: boolean
  workspace_gpu_render_node: string
  workspace_gpu_render_gid: number
  workspace_docker: boolean
  dind_image: string
  trash_retention_days: number
  default_max_workspaces: number
  default_max_running: number
  signin_lan_networks: string
  trusted_proxies: string
  require_2fa_all: boolean
}

export interface EnvEntry {
  name: string
  value: string
}

export interface EnvSummary {
  entries: EnvEntry[]
}

export interface AuditEntry {
  id: number
  ts: string
  user_id: number | null
  username: string | null
  action: string
  detail: string | null
  ip: string | null
  // The workspace a workspace.* entry refers to, while it still exists.
  workspace_id: number | null
  workspace_name: string | null
}

export interface AuditFacets {
  users: string[]
  actions: string[]
}

export interface AuditQuery {
  user?: string
  action?: string
  since?: string
  until?: string
  q?: string
  limit?: number
  offset?: number
}

export interface ImageDetail {
  status: 'present' | 'absent' | 'pulling'
  size: number | null
  updated_at: string | null
  workspace_count: number
  pull_progress: PullProgress | null
}

export interface ImageUpdateCheck {
  up_to_date: boolean | null
  local_digest: string | null
  remote_digest: string | null
  detail: string | null
}

export interface ZoneHealth {
  ok: boolean
  latency_ms: number | null
  docker_version: string | null
  containers_running: number | null
  error: string | null
  // Whether the zone's agent allows the Docker-in-Docker sidecar (null for the
  // local zone or an agent too old to say).
  agent_dind?: boolean | null
  // Whether the agent runs the control plane's own agent image (false = it
  // needs an Update; null for the local zone or when it can't be told).
  agent_current?: boolean | null
}

export interface Zone {
  id: number
  public_id: string
  name: string
  status: string
  endpoint_host: string | null
  endpoint_port: number
  enrolled_at: string | null
  last_seen_at: string | null
  created_at: string
  workspace_count: number
  // Per-zone GPU overrides (null = inherit Administration → Settings).
  gpu_accel: boolean | null
  gpu_render_node: string | null
  gpu_render_gid: number | null
  // Docker-in-Docker on this zone, and the agent host's own opt-in as last
  // reported (null = unknown).
  docker_enabled: boolean
  agent_allows_docker: boolean | null
}

export interface ZoneEnrollToken {
  token: string
  expires_at: string
  install_command: string
}

export interface ZoneOption {
  id: number
  name: string
}

export interface StorageCategory {
  key: string
  label: string
  total: number
  active: number
  size: number
  reclaimable: number
}

export interface HostDisk {
  total: number
  used: number
  free: number
}

export interface ZoneStorage {
  zone_id: number
  zone_name: string
  online: boolean
  error: string | null
  host: HostDisk | null
  categories: StorageCategory[]
}

export interface StorageInfo {
  zones: ZoneStorage[]
}

export interface PruneResult {
  zone_id: number
  deep: boolean
  space_reclaimed: number
}

// ── System info (stream page) ──────────────────────────────────────────────
export interface SysContainer {
  id: string
  name: string
  state: string | null
  started_at: string | null
  restart_count: number
  image_id: string
  cpu_limit: number | null
  mem_limit: number | null
  pids_limit: number | null
  shm_size: number | null
  privileged: boolean
  no_new_privileges: boolean
}

export interface SysResources {
  cpu_pct: number | null
  mem_used: number | null
  mem_limit: number | null
  mem_pct: number | null
  net_rx: number | null
  net_tx: number | null
  blk_read: number | null
  blk_write: number | null
  pids: number | null
  pids_limit: number | null
  online_cpus: number | null
}

export interface SysSidecar {
  name: string
  state: string | null
  health: string | null
  started_at: string | null
  restart_count: number
}

export interface SysNetwork {
  mode: 'direct' | 'tailscale' | 'gluetun'
  profile_name: string | null
  vpn_provider: string | null
  vpn_type: string | null
  vpn_servers: string | null
  tailscale_ip: string | null
  tailscale_hostname: string | null
  login_server: string | null
  exit_node: string | null
  accept_routes: boolean | null
  accept_dns: boolean | null
  bridge_ip: string | null
  custom_dns: string | null
  lan_access: boolean
  lan_subnets: string[]
  sidecar: SysSidecar | null
}

export interface SystemInfo {
  status: string
  zone_name: string | null
  image_name: string
  image_ref: string | null
  started_at: string | null
  auto_stop_at: string | null
  container: SysContainer | null
  resources: SysResources | null
  network: SysNetwork
  storage: { kind: 'persistent' | 'ephemeral' | 'shared'; measurable: boolean }
  features: Record<string, boolean>
}

export interface DiskUsage { bytes: number; files: number; partial: boolean }

export interface PublicIp {
  ip: string
  city: string | null
  region: string | null
  country: string | null
  org: string | null
  timezone: string | null
  source: string
}

// ── Files inside a running workspace (stream page) ─────────────────────────
export interface WsFileEntry { name: string; type: 'dir' | 'file' | 'link'; size: number; modified: string }
export interface WsListing { path: string; entries: WsFileEntry[] }
export interface WsUpload { path: string; name: string; size: number }

// ── Thin clients ────────────────────────────────────────────────────────────

export type ThinClientRotation = 'normal' | '90' | '180' | '270'
export type ThinClientAutoOpen = 'off' | 'running' | 'pinned'

export interface ThinClientPolicy {
  screensaver_minutes: number
  screen_off_minutes: number
  brightness: number | null
  rotation: ThinClientRotation
  scale: number | null
  on_hours_start: string | null
  on_hours_end: string | null
  media_keeps_awake: boolean
  volume: number | null
  signout_minutes: number
  session_max_hours: number
  auto_open: ThinClientAutoOpen
  pinned_workspace_id: string | null
  extra_allowed_hosts: string[]
  color_scheme: 'dark' | 'light' | 'system'
  auto_update: boolean
  maintenance_hour: number
  auto_reboot: boolean
}

export interface ThinClientOutput {
  name: string | null
  make: string | null
  model: string | null
  active: boolean | null
  power: boolean | null
  mode: string | null
  transform: string | null
  scale: number | null
}

/** What the device last reported. Untrusted, display-only, and any field may
 *  be missing (older agents, a device that never checked in). */
export interface ThinClientState {
  hostname?: string
  ips?: string[]
  os?: string
  kernel?: string
  agent_version?: string
  browser_version?: string | null
  sway_version?: string | null
  session_running?: boolean
  uptime_s?: number | null
  /** null when the device cannot confirm display power */
  display_on?: boolean | null
  idle_s?: number
  media_playing?: boolean
  volume?: number | null
  muted?: boolean | null
  /** The default output's name; null when there's no real audio device. */
  audio_output?: string | null
  browser_running?: boolean
  browser_page?: string | null
  outputs?: ThinClientOutput[]
  upgradable?: number | null
  reboot_required?: boolean
  last_update_at?: string | null
  last_error?: string | null
}

export interface ThinClient {
  id: number
  public_id: string
  name: string
  location: string | null
  status: 'pending' | 'enrolled'
  online: boolean
  enrolled_at: string | null
  last_seen_at: string | null
  created_at: string
  policy: ThinClientPolicy
  policy_version: number
  applied_policy_version: number | null
  state: ThinClientState
  session_username: string | null
  session_started_at: string | null
  keep_awake_until: string | null
  bound_at: string | null
  screenshot_at: string | null
  pending_commands: number
  latest_agent_version: string | null
}

export type ThinClientCommandKind =
  | 'screen_on' | 'screen_off' | 'restart_browser' | 'identify' | 'screenshot'
  | 'apt_upgrade' | 'reboot' | 'poweroff' | 'logs' | 'set_volume' | 'set_mute'

export interface ThinClientCommand {
  id: number
  kind: ThinClientCommandKind
  args: Record<string, unknown>
  status: 'queued' | 'sent' | 'done' | 'failed' | 'lost'
  result: string | null
  created_by: string | null
  created_at: string
  sent_at: string | null
  finished_at: string | null
}

export interface ThinClientEnrollToken {
  code: string
  expires_at: string
  install_command: string
}

export interface ThinClientWorkspaceOption {
  public_id: string
  name: string
  username: string
  status: string
}

/** The thin client the current browser runs on (only on a kiosk). */
export interface ThinClientSelf {
  public_id: string
  name: string
  auto_open: ThinClientAutoOpen
  pinned_workspace_id: string | null
  signout_minutes: number
  screen_off_minutes: number
}

// The thin client a signed-in kiosk browser runs on, for the stream page's
// on-screen controls. The system fields are null unless `admin`.
export interface ThinClientKioskStatus {
  name: string
  online: boolean
  admin: boolean
  restart_pending: boolean
  updating: boolean
  rebooting: boolean
  os: string | null
  upgradable: number | null
  reboot_required: boolean | null
}
export type ThinClientKioskCommandKind = 'restart_browser' | 'apt_upgrade' | 'reboot'

// Home automation integration tokens (Admin → Integrations).
export type IntegrationScope = 'read' | 'control'

export interface IntegrationToken {
  id: number
  name: string
  prefix: string
  scope: IntegrationScope
  created_by: string | null
  created_at: string
  last_used_at: string | null
  last_used_ip: string | null
}

export interface IntegrationTokenCreated extends IntegrationToken {
  token: string
}

// ── Admin image catalog (Admin → Images, Browse catalog) ────────────────────

/** Upstream state of a catalog entry. */
export type CatalogStatus = 'available' | 'deprecated' | 'removed'

/** Capability values as the API sends them: only the names it knows about. */
export type CapabilityValues = Partial<Record<CapabilityName, boolean>>

/** A capability as an admin sets it: true/false, or null to follow the default. */
export type CapabilityPatch = Partial<Record<CapabilityName, boolean | null>>

/** What upstream says about a catalog-linked image (null for a custom image). */
export interface ImageUpstream {
  status: CatalogStatus
  version: string | null
  project_url: string | null
  github_url: string | null
  architectures: string[]
  last_seen_at: string | null
}

/** Upstream changed a field the admin had overridden: both values. */
export interface ImageConflict {
  mine: unknown
  upstream: unknown
}

/** GET /images/manage row: every image, enabled or not, with catalog state. */
export interface ImageAdmin extends WorkspaceImage {
  /** CatalogEntry.key (docker ref); null = a custom image. */
  catalog_key: string | null
  base_name: string | null
  tag: string | null
  upstream: ImageUpstream | null
  /** Synced fields the admin changed away from upstream ("cap:<name>" for capabilities). */
  overrides: string[]
  conflicts: Record<string, ImageConflict>
  capabilities_explicit: CapabilityValues
  capabilities_detected: CapabilityValues
  capabilities_base: CapabilityValues
}

/** PATCH /images/{id} body. */
export type ImagePatch = Partial<{
  name: string
  docker_image: string
  image_type: ImageType
  description: string | null
  internal_port: number
  url_env: string | null
  logo_url: string | null
  category: string | null
  enabled: boolean
}> & { capabilities?: CapabilityPatch }

/** One launchable upstream ref in the discovered catalog. */
export interface CatalogEntry {
  key: string
  base_name: string
  tag: string
  tag_desc: string | null
  name: string
  image_type: ImageType
  category: string[]
  description: string | null
  logo_url: string | null
  project_url: string | null
  github_url: string | null
  architectures: string[]
  capabilities: CapabilityValues
  status: CatalogStatus
  hidden: boolean
  featured: boolean
  is_new: boolean
  first_seen_at: string | null
  /** The linked Admin → Images row, if added. */
  image_id: number | null
  image_enabled: boolean | null
  stars: number | null
  monthly_pulls: number | null
}

export type CatalogAutoAdd = 'off' | 'disabled' | 'enabled'

/** Outcome of one catalog sync run. */
export interface SyncResult {
  ok: boolean
  error: string | null
  added: number
  updated: number
  conflicts: number
  new_upstream: number
  removed_upstream: number
  deprecated: number
  probe_failed: string[]
  warnings: string[]
  total_entries: number
  duration_ms: number
}

export interface SyncStatus {
  running: boolean
  last_started_at: string | null
  last_finished_at: string | null
  last_result: SyncResult | null
  next_run_at: string | null
  /** 0 = scheduled sync off. */
  interval_hours: number
  auto_add: CatalogAutoAdd
  /** Upstream entries first seen since the baseline and not added yet. */
  new_count: number
  conflict_count: number
}

export interface CatalogResponse {
  entries: CatalogEntry[]
  sync: SyncStatus
}

export interface CatalogSettings {
  interval_hours: number
  auto_add: CatalogAutoAdd
}

/** Cached registry check for one image on one zone (GET /images/updates). */
export interface ImageUpdateState {
  up_to_date: boolean | null
  checked_at: string | null
  local_digest: string | null
  remote_digest: string | null
  detail: string | null
}

export type ImageBulkAction = 'enable' | 'disable' | 'delete'

export interface ImageBulkResult {
  done: number[]
  failed: { id: number; detail: string }[]
}

export interface CatalogAddResult {
  added: ImageAdmin[]
  skipped: { key: string; reason: string }[]
}
