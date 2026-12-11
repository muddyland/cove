// Shared helpers for Admin → Images and its catalog dialogs.
import { AppWindow, Globe, Link2, Monitor } from 'lucide-vue-next'
import { parseTs, relativeTime } from '@/utils/workspaceStatus'
import { ApiError } from '@/api/client'
import type { CapabilityName, ImageAdmin, ImageType, SyncResult, SyncStatus } from '@/types'

export function typeIcon(t?: ImageType | string) {
  return t === 'browser' ? Globe : t === 'app' ? AppWindow : t === 'link' ? Link2 : Monitor
}

export const CAPABILITY_LABELS: Record<CapabilityName, string> = {
  start_url: 'Start URL',
  kiosk: 'Kiosk',
  fullscreen: 'Fullscreen',
  dark: 'Dark mode',
  wayland: 'Wayland',
  launchers: 'Launchers',
  packages: 'Packages',
  permissions: 'Permissions',
  docker: 'Docker',
  gpu: 'GPU',
  browser_lock: 'Browser lock',
  shared_profile: 'Shared profile',
}

/** Human label for a synced field or a "cap:<name>" override. */
export const FIELD_LABELS: Record<string, string> = {
  name: 'Display name',
  description: 'Description',
  logo_url: 'Logo URL',
  image_type: 'Type',
  internal_port: 'Internal port',
  url_env: 'Start-URL variable',
  category: 'Category',
}
export function fieldLabel(field: string): string {
  if (field.startsWith('cap:')) {
    const cap = field.slice(4) as CapabilityName
    return `Capability: ${CAPABILITY_LABELS[cap] ?? cap}`
  }
  return FIELD_LABELS[field] ?? field
}

/** A field value for display ("on"/"off" for booleans, "—" for empty). */
export function fmtValue(v: unknown): string {
  if (v === null || v === undefined || v === '') return '—'
  if (typeof v === 'boolean') return v ? 'on' : 'off'
  if (Array.isArray(v)) return v.join(', ')
  if (typeof v === 'object') return JSON.stringify(v)
  return String(v)
}

/** "Image Editor,AI" → ["Image Editor", "AI"]. */
export function splitCategories(c: string | string[] | null | undefined): string[] {
  if (!c) return []
  const list = Array.isArray(c) ? c : c.split(',')
  return list.map(s => s.trim()).filter(Boolean)
}

/** Coarse "in" duration for schedules: "40 min", "22 h", "3 d". */
export function coarseDuration(ms: number): string {
  const min = Math.max(1, Math.round(ms / 60_000))
  if (min < 60) return `${min} min`
  const h = Math.round(min / 60)
  if (h < 48) return `${h} h`
  return `${Math.round(h / 24)} d`
}

/** The catalog status line: "Synced 2 h ago · next in 22 h". */
export function syncSummary(s: SyncStatus | null, now = Date.now()): string {
  if (!s) return ''
  if (s.running) return 'Syncing with LinuxServer…'
  const parts: string[] = []
  parts.push(s.last_finished_at ? `Synced ${relativeTime(s.last_finished_at, now)}` : 'Never synced')
  if (!s.interval_hours) {
    parts.push('scheduled sync off')
  } else {
    const next = parseTs(s.next_run_at)
    if (next !== null) parts.push(next <= now ? 'next sync due' : `next in ${coarseDuration(next - now)}`)
  }
  return parts.join(' · ')
}

/** Toast text for a finished sync. */
export function syncResultText(r: SyncResult): string {
  if (!r.ok) return `Sync failed: ${r.error || 'unknown error'}`
  const bits = [`${r.added} added`, `${r.updated} updated`]
  if (r.new_upstream) bits.push(`${r.new_upstream} new upstream`)
  if (r.conflicts) bits.push(`${r.conflicts} conflict${r.conflicts === 1 ? '' : 's'}`)
  if (r.removed_upstream) bits.push(`${r.removed_upstream} removed upstream`)
  return `Synced — ${bits.join(', ')} (${r.total_entries} in catalog)`
}

/** True when the API answered 409 (a sync is already running). */
export function isConflict(e: unknown): boolean {
  return (e instanceof ApiError || (typeof e === 'object' && e !== null && 'status' in e)) &&
    (e as { status: number }).status === 409
}

/** Images that need an admin's attention: conflicts, or gone/deprecated upstream. */
export function needsAttention(img: ImageAdmin): boolean {
  return Object.keys(img.conflicts ?? {}).length > 0 ||
    img.upstream?.status === 'removed' || img.upstream?.status === 'deprecated'
}

/** "webtop" → "Webtop", "kali-linux" → "Kali Linux". */
export function titleCase(s: string): string {
  return s.split(/[-_ ]+/).filter(Boolean).map(w => w[0].toUpperCase() + w.slice(1)).join(' ')
}

/** Display name for a group of variants: the shared "X — " prefix, else the base. */
export function groupName(base: string, names: string[]): string {
  const prefixes = new Set(names.map(n => n.split(' — ')[0].trim()))
  if (prefixes.size === 1) {
    const [p] = prefixes
    if (p && names.every(n => n.includes(' — '))) return p
  }
  return titleCase(base)
}

/** "owner/repo" from a GitHub URL. */
export function repoPath(url: string): string {
  return url.replace(/^https?:\/\/github\.com\//, '').replace(/\/$/, '')
}
