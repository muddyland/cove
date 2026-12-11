// Test fixtures for image/workspace capabilities. Mirrors the server's type
// defaults (backend/server/capabilities.py TYPE_DEFAULTS plus the derived
// rules), so a spec can build the `capabilities` an image of a given type gets
// from the API without hand-writing all twelve names.
import type { BrowserFeatures, Capabilities, CapabilityName, ImageType } from '@/types'

const OFF: Capabilities = {
  start_url: false, kiosk: false, fullscreen: false, dark: false, wayland: false, launchers: false,
  packages: false, permissions: false, docker: false, gpu: false, browser_lock: false, shared_profile: false,
}

const TYPE_DEFAULTS: Record<ImageType, Partial<Capabilities>> = {
  desktop: { start_url: true, wayland: true, launchers: true, packages: true, permissions: true, docker: true, gpu: true, shared_profile: true },
  app: { start_url: true, wayland: true, packages: true, permissions: true, docker: true, gpu: true, shared_profile: true },
  browser: { start_url: true, wayland: true, gpu: true, browser_lock: true, shared_profile: true },
  link: { start_url: true, wayland: true, gpu: true, browser_lock: true, shared_profile: true },
}

const CHROMIUM: BrowserFeatures = { kiosk: true, fullscreen: true, dark: true }
const ENGINES: Record<string, BrowserFeatures> = {
  VIVALDI_CLI: { kiosk: false, fullscreen: false, dark: false },
  FIREFOX_CLI: { kiosk: true, fullscreen: false, dark: false },
}

/** The effective capabilities of an image of `type` with `urlEnv`, plus explicit `overrides`. */
export function capsFor(
  type: ImageType,
  urlEnv: string | null = null,
  overrides: Partial<Record<CapabilityName, boolean>> = {},
): Capabilities {
  const engine = urlEnv ? (ENGINES[urlEnv] ?? CHROMIUM) : { kiosk: false, fullscreen: false, dark: false }
  const caps: Capabilities = { ...OFF, ...TYPE_DEFAULTS[type], ...engine, ...overrides }
  if (type === 'link') caps.start_url = true
  else if (!urlEnv) caps.start_url = false
  if (!caps.start_url) caps.kiosk = caps.fullscreen = caps.dark = false
  if (!caps.wayland) caps.gpu = false
  return caps
}

/** The legacy `browser` block the API sends next to `capabilities`. */
export function browserOf(caps: Capabilities): BrowserFeatures {
  return { kiosk: caps.kiosk, fullscreen: caps.fullscreen, dark: caps.dark }
}
