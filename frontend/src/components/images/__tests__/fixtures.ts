import { CAPABILITY_NAMES, type Capabilities, type ImageAdmin, type CatalogEntry, type SyncStatus } from '@/types'

// Shared fixtures for the Admin → Images specs.
export const allCaps = (on = false) =>
  Object.fromEntries(CAPABILITY_NAMES.map(n => [n, on])) as Capabilities

export function makeImage(over: Partial<ImageAdmin> = {}): ImageAdmin {
  return {
    id: 1,
    name: 'Firefox',
    docker_image: 'lscr.io/linuxserver/firefox:latest',
    image_type: 'browser',
    description: 'A browser',
    internal_port: 3000,
    url_env: 'FIREFOX_CLI',
    enabled: true,
    logo_url: null,
    created_at: '2026-01-01T00:00:00Z',
    category: 'Web Browser',
    capabilities: allCaps(),
    browser: { kiosk: true, fullscreen: false, dark: false },
    catalog_key: 'lscr.io/linuxserver/firefox:latest',
    base_name: 'firefox',
    tag: 'latest',
    upstream: {
      status: 'available', version: '1.0-ls1', project_url: 'https://firefox.com',
      github_url: 'https://github.com/linuxserver/docker-firefox', architectures: ['x86_64'], last_seen_at: null,
    },
    overrides: [],
    conflicts: {},
    capabilities_explicit: {},
    capabilities_detected: {},
    capabilities_base: {},
    ...over,
  }
}

export function makeEntry(over: Partial<CatalogEntry> = {}): CatalogEntry {
  return {
    key: 'lscr.io/linuxserver/firefox:latest',
    base_name: 'firefox',
    tag: 'latest',
    tag_desc: null,
    name: 'Firefox',
    image_type: 'browser',
    category: ['Web Browser'],
    description: 'Mozilla Firefox, a free and open-source web browser.',
    logo_url: null,
    project_url: 'https://www.mozilla.org/firefox/',
    github_url: 'https://github.com/linuxserver/docker-firefox',
    architectures: ['x86_64', 'arm64'],
    capabilities: {},
    status: 'available',
    hidden: false,
    featured: false,
    is_new: false,
    first_seen_at: null,
    image_id: null,
    image_enabled: null,
    stars: null,
    monthly_pulls: null,
    ...over,
  }
}

export function makeStatus(over: Partial<SyncStatus> = {}): SyncStatus {
  const now = Date.now()
  return {
    running: false,
    last_started_at: new Date(now - 2 * 3600_000 - 60_000).toISOString(),
    last_finished_at: new Date(now - 2 * 3600_000).toISOString(),
    last_result: {
      ok: true, error: null, added: 0, updated: 0, conflicts: 0, new_upstream: 0, removed_upstream: 0,
      deprecated: 0, probe_failed: [], warnings: [], total_entries: 100, duration_ms: 1000,
    },
    next_run_at: new Date(now + 22 * 3600_000).toISOString(),
    interval_hours: 24,
    auto_add: 'off',
    new_count: 0,
    conflict_count: 0,
    ...over,
  }
}
