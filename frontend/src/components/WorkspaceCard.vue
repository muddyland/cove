<template>
  <div
    ref="cardEl"
    class="card"
    :class="{ interactive: ws.status === 'running' && ws.connectable, 'menu-open': actionsOpen, errored: ws.status === 'error' }"
    @click="open"
  >
    <!-- Live screen preview. Only for running workspaces: previews are dropped
         when a workspace stops, so a stopped card never shows a stale desktop. -->
    <div v-if="ws.status === 'running'" class="preview" :class="{ empty: !previewUrl }">
      <img v-if="previewUrl" :src="previewUrl" class="preview-img" alt="" />
      <MonitorPlay v-else :size="22" class="preview-icon" />
      <div class="preview-scan" aria-hidden="true" />
    </div>
    <div class="card-header">
      <div class="card-title" :title="ws.name">{{ ws.name }}</div>
      <div class="card-header-right">
        <StatusBadge :status="shownStatus" />
      </div>
    </div>
    <div class="card-meta">
      <span class="image-name">
        <img
          v-if="iconUrl"
          :key="iconUrl"
          :src="iconUrl"
          class="image-logo"
          alt=""
          @error="onIconError"
        />
        {{ ws.image_name }}
      </span>
      <span v-if="ws.target_url" class="target-url" :title="ws.target_url"><Globe :size="12" /> {{ truncateUrl(ws.target_url) }}</span>
    </div>

    <!-- At-a-glance settings, so similar workspaces can be told apart without
         opening Edit. -->
    <ul class="chips" aria-label="Workspace settings">
      <li v-if="ws.zone_id !== 0" class="chip zone" :title="`Runs on zone ${ws.zone_name || ''}`"><Server :size="11" /> {{ ws.zone_name || 'Zone' }}</li>
      <!-- Icon-only: the feature name lives in the tooltip (and a hidden label
           for screen readers). Only the VPN / Tailscale profile name stays
           visible, since that's what tells similar workspaces apart. -->
      <li
        v-if="ws.use_tailscale"
        class="chip ts"
        :class="{ 'icon-only': !ws.routing_profile_name }"
        :title="[`Tailscale`, ws.routing_profile_name && `profile “${ws.routing_profile_name}”`, ws.ts_exit_node && `exit node ${ws.ts_exit_node}`].filter(Boolean).join(' · ')"
      ><Network :size="11" /><span class="chip-label">Tailscale</span><template v-if="ws.routing_profile_name">{{ ws.routing_profile_name }}</template></li>
      <li
        v-else-if="ws.use_gluetun"
        class="chip vpn"
        :class="{ 'icon-only': !ws.routing_profile_name }"
        :title="ws.routing_profile_name ? `VPN · profile “${ws.routing_profile_name}”` : 'VPN · routed through Gluetun'"
      ><ShieldCheck :size="11" /><span class="chip-label">VPN</span><template v-if="ws.routing_profile_name">{{ ws.routing_profile_name }}</template></li>
      <li v-else class="chip icon-only" title="Direct · internet access without a VPN"><Globe :size="11" /><span class="chip-label">Direct</span></li>
      <li v-if="ws.ephemeral" class="chip warn icon-only" title="Ephemeral · nothing is kept: the home directory is wiped when it stops"><Flame :size="11" /><span class="chip-label">Ephemeral</span></li>
      <li v-else class="chip icon-only" :title="ws.shared_profile ? 'Shared profile · uses your shared browser profile' : 'Persistent · home directory is kept between runs'"><HardDrive :size="11" /><span class="chip-label">{{ ws.shared_profile ? 'Shared profile' : 'Persistent' }}</span></li>
      <li v-if="ws.lan_access" class="chip lan icon-only" title="LAN · can reach the local network directly"><Router :size="11" /><span class="chip-label">LAN</span></li>
      <li v-if="ws.allow_sudo && ws.workspace_type === 'desktop'" class="chip icon-only" title="sudo · allowed inside the workspace"><KeyRound :size="11" /><span class="chip-label">sudo</span></li>
      <li v-if="ws.use_docker" class="chip docker icon-only" title="Docker · Docker-in-Docker enabled"><Container :size="11" /><span class="chip-label">Docker</span></li>
      <li v-if="ws.gpu_accel" class="chip icon-only" title="GPU · hardware acceleration"><Zap :size="11" /><span class="chip-label">GPU</span></li>
    </ul>

    <!-- Starting: say what it's actually waiting on (a multi-GB first pull used
         to look like a hang). -->
    <div v-if="detail" class="progress-line" role="status">
      <span class="progress-text">{{ detail }}</span>
      <div v-if="pullPct !== null" class="stat-bar" :aria-label="`Downloaded ${pullPct}%`">
        <div class="stat-fill" :style="{ width: pullPct + '%' }"></div>
      </div>
    </div>

    <div v-if="stats" class="stats">
      <div class="stat">
        <div class="stat-head"><span><Cpu :size="11" /> CPU</span><span class="stat-val">{{ stats.cpu_pct.toFixed(0) }}%</span></div>
        <div class="stat-bar"><div class="stat-fill" :style="{ width: barWidth(stats.cpu_pct) }"></div></div>
      </div>
      <div class="stat">
        <div class="stat-head"><span><MemoryStick :size="11" /> MEM</span><span class="stat-val">{{ fmtBytes(stats.mem_used) }}</span></div>
        <div class="stat-bar"><div class="stat-fill" :style="{ width: barWidth(stats.mem_pct) }"></div></div>
      </div>
      <button
        v-if="stats.tailscale_ip"
        type="button"
        class="ts-ip"
        :title="`Tailscale address — click to copy\n${stats.tailscale_ip}`"
        @click.stop="copyIp(stats.tailscale_ip)"
      >
        <span><Network :size="11" /> TS</span>
        <span class="ts-ip-val">{{ stats.tailscale_ip }} <Copy :size="10" /></span>
      </button>
    </div>

    <!-- Time: uptime + auto-stop countdown when running, last use otherwise. -->
    <div class="timeline">
      <span :title="timeTitle"><Clock :size="11" /> {{ timeText }}</span>
      <span v-if="stopIn !== null" class="auto-stop" :class="{ soon: stopIn < 3_600_000 }" :title="`Auto-stops at ${stopAtText} (admin limit ${store.maxRuntimeHours} h)`">
        <Timer :size="11" /> stops in {{ fmtDuration(stopIn) }}
        <button v-if="stopIn < 3_600_000" type="button" class="link-btn" :disabled="extending" @click.stop="handleExtend">Extend</button>
      </span>
    </div>

    <!-- Which screen has the stream open (the stream lease), so you know
         before connecting that it'll take it from there. -->
    <div v-if="ws.status === 'running' && ws.in_use_by" class="in-use" :title="inUseTitle">
      <MonitorPlay :size="11" /><span class="in-use-text">In use by {{ ws.in_use_by }}</span>
    </div>

    <div v-if="ws.error_message" class="error-msg" role="alert">{{ ws.error_message }}</div>
    <div v-if="vpnHolder" class="vpn-lock-msg">
      <Lock :size="11" /> VPN profile{{ ws.routing_profile_name ? ` “${ws.routing_profile_name}”` : '' }} is connected in {{ vpnHolder.name }}
    </div>
    <div class="card-actions" :class="{ split: ws.status === 'running' && ws.connectable }" @click.stop>
      <!-- Icon-only, the row in quarters: a running workspace gets Connect
           (half) and Stop (a quarter), anything else one primary button
           (three quarters): Start / Restart, or a disabled progress button
           while it's changing state, which keeps its label. Actions always
           takes the last quarter. -->
      <template v-if="ws.status === 'running' && ws.connectable">
        <NeonButton
          variant="primary"
          class="connect-action"
          aria-label="Connect"
          title="Connect"
          @click="open"
        ><LogIn :size="16" /></NeonButton>
        <NeonButton
          variant="warn"
          class="stop-action"
          :loading="acting"
          aria-label="Stop"
          :title="ws.auto_remove ? 'Stop (deletes this workspace)' : ws.ephemeral ? 'Stop (its data is discarded)' : 'Stop'"
          @click="askStop"
        ><Square :size="15" /></NeonButton>
      </template>
      <NeonButton
        v-else-if="isStopped"
        variant="success"
        class="primary-action"
        :loading="acting"
        :disabled="vpnLocked"
        :aria-label="ws.status === 'error' ? 'Restart' : 'Start'"
        :title="vpnHolder ? `${vpnHolder.name} is using this VPN profile — one connection per profile. Stop it, or switch this workspace to another profile in Edit.` : ws.status === 'error' ? 'Restart' : 'Start'"
        @click="handleStart"
      ><component :is="vpnLocked ? Lock : ws.status === 'error' ? RotateCcw : Power" :size="16" /></NeonButton>
      <NeonButton v-else variant="secondary" class="primary-action" disabled :loading="true">{{ transientLabel }}</NeonButton>

      <!-- Everything else lives in the Actions menu. -->
      <div ref="actionsDd" class="actions-dd" :class="{ open: actionsOpen }">
        <NeonButton
          variant="secondary"
          class="actions-trigger"
          aria-haspopup="menu"
          aria-label="Actions"
          title="Actions"
          :aria-expanded="actionsOpen"
          @click="actionsOpen = !actionsOpen"
        >
          <Settings2 :size="16" />
        </NeonButton>
        <div v-show="actionsOpen" class="actions-menu" role="menu">
          <button
            type="button"
            role="menuitem"
            class="action-item"
            :disabled="!isStopped"
            :title="isStopped ? '' : 'Stop the workspace to edit — changes apply on the next start'"
            @click="act(() => (showEdit = true))"
          ><Pencil :size="14" /> Edit</button>
          <button v-if="ws.status === 'running' && ws.workspace_type === 'desktop'" type="button" role="menuitem" class="action-item" @click="act(() => (showApps = true))"><Package :size="14" /> Apps</button>
          <!-- Logs matter most when something went wrong, so offer them for
               error/starting too (the exited container's logs are still there). -->
          <button v-if="ws.status !== 'stopped'" type="button" role="menuitem" class="action-item" @click="act(() => (showDiag = true))"><Activity :size="14" /> Logs</button>
          <button v-if="ws.status === 'creating' || (ws.status === 'running' && !ws.connectable)" type="button" role="menuitem" class="action-item" @click="act(askStop)"><Square :size="14" /> Stop</button>
          <button v-if="isStopped" type="button" role="menuitem" class="action-item" @click="act(() => (showClone = true))"><CopyPlus :size="14" /> Clone</button>
          <button v-if="isStopped && zonesStore.hasRemote" type="button" role="menuitem" class="action-item" @click="act(() => (showMigrate = true))"><ArrowRightLeft :size="14" /> Migrate</button>
          <button
            type="button"
            role="menuitem"
            class="action-item danger"
            :disabled="ws.status === 'migrating' || lockedSignIn"
            :title="ws.status === 'migrating' ? 'Wait for the migration to finish before deleting'
              : lockedSignIn ? 'Your administrator set this workspace to open when you sign in' : ''"
            @click="act(openPurge)"
          ><Trash2 :size="14" /> Delete</button>
        </div>
      </div>
    </div>
  </div>
  <ConfirmModal
    v-model="showStopConfirm"
    title="Stop workspace"
    :message="stopMessage"
    confirm-label="STOP"
    :loading="acting"
    @confirm="confirmStop"
  />
  <ConfirmModal
    v-model="showConfirm"
    title="Delete workspace"
    :message="ws.ephemeral
      ? `Delete '${ws.name}'? It's ephemeral — the container and its data are destroyed.`
      : `Delete '${ws.name}'? Its container is removed; the home directory is kept unless you tick the box below.`"
    confirm-label="DELETE"
    :loading="removing"
    @confirm="handleRemove"
  >
    <!-- Ephemeral workspaces have no persistent home, so there's nothing to
         optionally keep — don't offer the "delete storage" choice. -->
    <label v-if="!ws.ephemeral" class="purge-storage">
      <input type="checkbox" v-model="purgeStorage" />
      <span>
        Also delete persistent storage
        <small>Permanently erases this workspace's home directory. Cannot be undone.</small>
      </span>
    </label>
  </ConfirmModal>
  <EditWorkspaceModal v-model="showEdit" :ws="ws" />
  <CloneModal v-model="showClone" :ws="ws" />
  <MigrateModal v-model="showMigrate" :ws="ws" />
  <DiagnosticsModal v-model="showDiag" :ws="ws" />
  <ProotAppsModal v-if="ws.workspace_type === 'desktop'" v-model="showApps" :ws="ws" />
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useWorkspacesStore } from '@/stores/workspaces'
import { useZonesStore } from '@/stores/zones'
import { useUiStore } from '@/stores/ui'
import { usePreviewsStore } from '@/stores/previews'
import { useAuthStore } from '@/stores/auth'
import StatusBadge from './StatusBadge.vue'
import NeonButton from './NeonButton.vue'
import ConfirmModal from './ConfirmModal.vue'
import EditWorkspaceModal from './EditWorkspaceModal.vue'
import CloneModal from './CloneModal.vue'
import MigrateModal from './MigrateModal.vue'
import DiagnosticsModal from './DiagnosticsModal.vue'
import ProotAppsModal from './ProotAppsModal.vue'
import { Globe, Network, Server, ArrowRightLeft, LogIn, Power, Square, Trash2, Pencil, Cpu, MemoryStick, Copy, CopyPlus, ShieldCheck, Lock, Activity, Settings2, MonitorPlay, RotateCcw, Package, Clock, Timer, Flame, HardDrive, Router, KeyRound, Container, Zap } from 'lucide-vue-next'
import { workspaceIconUrl } from '@/utils/workspaceIcon'
import {
  absoluteTime,
  autoStopAt,
  displayStatus,
  fmtBytes,
  fmtDuration,
  parseTs,
  pullPercent,
  relativeTime,
  startingDetail,
  statusLabel,
} from '@/utils/workspaceStatus'
import { useNow } from '@/composables/useNow'
import type { Workspace, WorkspaceStats } from '@/types'

const props = defineProps<{ ws: Workspace; stats?: WorkspaceStats | null }>()

function barWidth(pct: number): string {
  return Math.min(Math.max(pct, 0), 100).toFixed(0) + '%'
}
const store = useWorkspacesStore()
const zonesStore = useZonesStore()
const ui = useUiStore()
const router = useRouter()
const auth = useAuthStore()
// The workspace an admin locked this account to opening at sign-in: the API
// refuses to delete it (admins aren't held to it).
const lockedSignIn = computed(() =>
  !auth.isAdmin && !!auth.user?.auto_launch_locked && auth.user.auto_launch_workspace_id === props.ws.public_id,
)

// A VPN profile allows a single connection, so a stopped/errored VPN
// workspace can't start while another workspace on the same profile is active.
// (Different profiles — e.g. two keys for one provider — can run side by side.)
const vpnHolder = computed(() =>
  props.ws.use_gluetun &&
  (props.ws.status === 'stopped' || props.ws.status === 'error')
    ? store.items.find(
        w => w.id !== props.ws.id && w.use_gluetun &&
          w.gluetun_profile_id === props.ws.gluetun_profile_id &&
          (w.status === 'running' || w.status === 'creating'),
      ) ?? null
    : null,
)
const vpnLocked = computed(() => vpnHolder.value !== null)

const acting = ref(false)
const removing = ref(false)
const showConfirm = ref(false)
const purgeStorage = ref(false)
const showEdit = ref(false)
const showClone = ref(false)
const showMigrate = ref(false)
const showDiag = ref(false)
const showApps = ref(false)

const isStopped = computed(() => props.ws.status === 'stopped' || props.ws.status === 'error')

const shownStatus = computed(() => displayStatus(props.ws))
const detail = computed(() => startingDetail(props.ws))
const pullPct = computed(() => pullPercent(props.ws))

// Label for the disabled progress button shown in transient states.
const transientLabel = computed(() => {
  if (pullPct.value !== null) return `DOWNLOADING ${pullPct.value}%`
  return statusLabel(shownStatus.value).toUpperCase()
})

// --- Time -------------------------------------------------------------------
const now = useNow()
const inUseTitle = computed(() =>
  props.ws.in_use_since
    ? `The stream is open on ${props.ws.in_use_by} (since ${relativeTime(props.ws.in_use_since, now.value)}). Connecting here takes it over.`
    : undefined,
)
const stopAt = computed(() => autoStopAt(props.ws, store.maxRuntimeHours))
const stopIn = computed(() => (stopAt.value === null ? null : Math.max(0, stopAt.value - now.value)))
const stopAtText = computed(() => (stopAt.value ? new Date(stopAt.value).toLocaleString() : ''))
const timeText = computed(() => {
  const ws = props.ws
  if (ws.status === 'running') {
    const t = parseTs(ws.started_at)
    return t ? `Up ${fmtDuration(now.value - t)}` : 'Running'
  }
  if (ws.status === 'error') return `Failed ${relativeTime(ws.stopped_at ?? ws.started_at ?? ws.created_at, now.value)}`
  if (ws.status === 'creating') return `Started ${relativeTime(ws.started_at ?? ws.created_at, now.value)}`
  const last = ws.stopped_at ?? ws.started_at
  return last ? `Last used ${relativeTime(last, now.value)}` : `Created ${relativeTime(ws.created_at, now.value)}, never started`
})
const timeTitle = computed(() => {
  const ws = props.ws
  const parts = [`Created ${absoluteTime(ws.created_at)}`]
  if (ws.started_at) parts.push(`Last started ${absoluteTime(ws.started_at)}`)
  if (ws.stopped_at) parts.push(`Last stopped ${absoluteTime(ws.stopped_at)}`)
  return parts.join('\n')
})

const extending = ref(false)
async function handleExtend() {
  extending.value = true
  try {
    await store.extend(props.ws.id)
    ui.toast(`'${props.ws.name}' will keep running for another ${store.maxRuntimeHours} h`, 'success')
  } catch (e: any) {
    ui.toast(e.message || 'Could not extend', 'error')
  } finally {
    extending.value = false
  }
}

// Actions dropdown: run the chosen action and close the menu.
const actionsOpen = ref(false)
const actionsDd = ref<HTMLElement | null>(null)
function act(fn: () => void) {
  actionsOpen.value = false
  fn()
}
function onDocClick(e: MouseEvent) {
  if (actionsOpen.value && actionsDd.value && !actionsDd.value.contains(e.target as Node)) {
    actionsOpen.value = false
  }
}
// --- Screen preview -------------------------------------------------------
// Fetched only once the card is actually on screen: a grid of twenty nodes
// shouldn't pull twenty JPEGs for the fifteen the user never scrolls to.
const previews = usePreviewsStore()
const cardEl = ref<HTMLElement | null>(null)
const visible = ref(false)
let observer: IntersectionObserver | null = null

const previewUrl = computed(() => previews.urls[props.ws.id] ?? null)

function maybeLoadPreview() {
  if (visible.value && props.ws.status === 'running') previews.load(props.ws)
}

// Re-fetch when a newer capture exists (preview_at changes on reboot/refresh),
// and drop ours the moment the node stops so no stale desktop lingers.
watch(
  () => [props.ws.preview_at, props.ws.status] as const,
  ([, status]) => {
    if (status !== 'running') previews.clear(props.ws.id)
    else maybeLoadPreview()
  },
)

onMounted(() => {
  document.addEventListener('click', onDocClick)
  if (typeof IntersectionObserver === 'undefined') {
    // jsdom and very old browsers: just load eagerly rather than never.
    visible.value = true
    maybeLoadPreview()
    return
  }
  observer = new IntersectionObserver(
    entries => {
      if (!entries.some(e => e.isIntersecting)) return
      visible.value = true
      maybeLoadPreview()
      // One-shot: once loaded, the watcher above handles later frames.
      observer?.disconnect()
      observer = null
    },
    { rootMargin: '200px' },
  )
  if (cardEl.value) observer.observe(cardEl.value)
})
onUnmounted(() => {
  document.removeEventListener('click', onDocClick)
  observer?.disconnect()
  observer = null
})

// The site favicon (browser workspaces on a single site) or the image's project
// logo. A favicon that fails to load — an expired session, a row whose blob went
// missing — falls back to the logo rather than leaving a gap; if that fails too,
// the icon is dropped and the image name stands on its own.
const faviconBroken = ref(false)
const iconUrl = computed(() => {
  if (faviconBroken.value) return props.ws.image_logo
  return workspaceIconUrl(props.ws)
})
watch(() => props.ws.favicon_at, () => (faviconBroken.value = false))

function onIconError(e: Event) {
  if (!faviconBroken.value && props.ws.favicon_at && props.ws.image_logo) {
    faviconBroken.value = true
    return
  }
  ;(e.target as HTMLImageElement).style.display = 'none'
}

async function copyIp(ip: string) {
  try {
    await navigator.clipboard.writeText(ip)
    ui.toast(`Copied ${ip}`, 'success')
  } catch {
    ui.toast('Copy failed', 'error')
  }
}

function truncateUrl(url: string) {
  const urls = url.trim().split(/\s+/).filter(Boolean)
  const first = urls[0] ?? url
  let label: string
  try {
    const u = new URL(first)
    label = u.hostname + (u.pathname !== '/' ? u.pathname.slice(0, 20) : '')
  } catch {
    label = first.slice(0, 30)
  }
  return urls.length > 1 ? `${label} +${urls.length - 1} more` : label
}

function open() {
  if (props.ws.status === 'running' && props.ws.connectable) router.push(`/app/workspace/${props.ws.id}`)
}

// Stop is one click next to Connect, so ask first when that click would lose
// something: an ephemeral workspace's data, an auto-remove workspace itself,
// or a stream open on another screen right now.
const showStopConfirm = ref(false)
const stopMessage = computed(() => {
  const w = props.ws
  const parts: string[] = []
  if (w.in_use_by) parts.push(`It's open on ${w.in_use_by} right now.`)
  if (w.auto_remove) parts.push('It deletes itself when it stops.')
  else if (w.ephemeral) parts.push("It's ephemeral: everything in it is discarded.")
  return `Stop '${w.name}'? ${parts.join(' ')}`.trim()
})
function askStop() {
  const w = props.ws
  if (w.in_use_by || w.ephemeral || w.auto_remove) showStopConfirm.value = true
  else handleStop()
}
async function confirmStop() {
  await handleStop()
  showStopConfirm.value = false
}

async function handleStop() {
  acting.value = true
  try { await store.stop(props.ws.id) }
  catch (e: any) { ui.toast(e.message, 'error') }
  finally { acting.value = false }
}

async function handleStart() {
  acting.value = true
  try { await store.start(props.ws.id) }
  catch (e: any) { ui.toast(e.message, 'error') }
  finally { acting.value = false }
}

function openPurge() {
  purgeStorage.value = false
  showConfirm.value = true
}

async function handleRemove() {
  removing.value = true
  try {
    await store.remove(props.ws.id, purgeStorage.value)
    showConfirm.value = false
    ui.toast(purgeStorage.value ? 'Workspace and its storage deleted' : 'Workspace deleted', 'success')
    purgeStorage.value = false
  } catch (e: any) { ui.toast(e.message, 'error') }
  finally { removing.value = false }
}
</script>

<style scoped>
.purge-storage {
  display: flex;
  gap: 8px;
  align-items: flex-start;
  margin: -8px 0 20px;
  cursor: pointer;
  font-size: 13px;
  color: var(--text);
}
/* Reset the global `input { width: 100% }` so the checkbox doesn't stretch
   across the row (which squeezed the label into a sliver + overflowed the modal). */
.purge-storage input { width: auto; margin: 0; padding: 0; flex-shrink: 0; margin-top: 3px; }
.purge-storage span { min-width: 0; }
.purge-storage small { display: block; color: var(--text-muted); font-size: 11px; margin-top: 2px; }

.card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 18px;
  display: flex;
  flex-direction: column;
  gap: 12px;
  height: 100%;
  transition: border-color 0.2s, box-shadow 0.2s;
  position: relative;
  overflow: hidden;
}
/* Let the Actions dropdown escape the card's clip (and sit above neighbours). */
.card.menu-open { overflow: visible; z-index: 10; }

/* --- Screen preview --- */
.preview {
  position: relative;
  /* Bleed to the card edges: the padding would otherwise frame the screenshot
     in a way that reads as a thumbnail rather than a window onto the node. */
  margin: -18px -18px 0;
  aspect-ratio: 16 / 9;
  /* Never absorb the card's flex shrinkage. The <img> is height:100%, so this
     box has a min-content height of ~0 and would otherwise be the one item that
     collapses when a row is shorter than its content — a preview that silently
     disappears rather than a card that overflows. */
  flex: none;
  background: var(--bg, #05070a);
  border-bottom: 1px solid var(--border);
  overflow: hidden;
  display: flex;
  align-items: center;
  justify-content: center;
}
.preview-img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  /* Desktops are busy; settle them down so the card's own text stays readable. */
  filter: saturate(0.9) contrast(0.96);
  animation: preview-in 0.35s ease-out;
}
@keyframes preview-in {
  from { opacity: 0; }
  to { opacity: 1; }
}
.preview.empty { background: color-mix(in srgb, var(--surface) 88%, #000); }
.preview-icon { color: var(--text-muted); opacity: 0.35; }
/* Scanlines + a faint accent wash, matching the stream's CRT treatment. */
.preview-scan {
  position: absolute;
  inset: 0;
  pointer-events: none;
  background:
    linear-gradient(
      color-mix(in srgb, var(--accent) 8%, transparent),
      transparent 40%
    ),
    repeating-linear-gradient(
      to bottom,
      rgba(0, 0, 0, 0.16) 0 1px,
      transparent 1px 3px
    );
}
.card.interactive:hover .preview-img { filter: saturate(1) contrast(1); }

@media (prefers-reduced-motion: reduce) {
  .preview-img { animation: none; }
}
/* Corner accent */
.card::before {
  content: '';
  position: absolute;
  top: 0; left: 0;
  width: 32px; height: 2px;
  background: var(--border);
  transition: background 0.2s, box-shadow 0.2s;
}
.card.interactive { cursor: pointer; }
.card.interactive:hover {
  border-color: var(--accent);
  box-shadow: 0 0 16px rgba(0, 245, 255, 0.1);
}
.card.interactive:hover::before {
  background: var(--accent);
  box-shadow: var(--glow-sm);
}

.card-header { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.card-title {
  font-family: var(--font-mono);
  font-weight: 600;
  font-size: 13px;
  letter-spacing: 0.5px;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.card-header-right { display: flex; align-items: center; gap: 8px; flex-shrink: 0; }
.card-meta { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
.image-name { font-size: 12px; color: var(--text-muted); font-family: var(--font-mono); display: inline-flex; align-items: center; gap: 6px; }
.image-logo { width: 20px; height: 20px; border-radius: var(--radius-sm); object-fit: cover; flex-shrink: 0; }
.target-url { font-size: 12px; color: var(--accent); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; display: inline-flex; align-items: center; gap: 4px; }
.target-url svg { flex-shrink: 0; }
.chips { display: flex; flex-wrap: wrap; gap: 4px; list-style: none; }
.chip {
  display: inline-flex; align-items: center; gap: 4px;
  font-family: var(--font-mono); font-size: 11px; line-height: 18px;
  color: var(--text-muted);
  border: 1px solid var(--border); border-radius: var(--radius-sm);
  padding: 0 6px; max-width: 100%;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.chip svg { flex-shrink: 0; }
.chip { position: relative; }
.chip.zone { color: var(--accent); }
.chip.ts { color: var(--accent-2); border-color: color-mix(in srgb, var(--accent-2) 35%, var(--border)); }
.chip.vpn { color: var(--green); border-color: color-mix(in srgb, var(--green) 35%, var(--border)); }
.chip.warn { color: var(--amber); border-color: color-mix(in srgb, var(--amber) 35%, var(--border)); }
.chip.lan { color: var(--accent); border-color: color-mix(in srgb, var(--accent) 35%, var(--border)); }
.chip.docker { color: var(--docker-blue); border-color: color-mix(in srgb, var(--docker-blue) 35%, var(--border)); }
/* Square-ish chip around a lone icon, same height as the text chips. */
.chip.icon-only { padding: 0 4px; }
/* The feature name, for screen readers only (sighted users get the tooltip). */
.chip-label {
  position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px;
  overflow: hidden; clip: rect(0, 0, 0, 0); white-space: nowrap; border: 0;
}

.progress-line { display: flex; flex-direction: column; gap: 5px; font-family: var(--font-mono); font-size: 12px; color: var(--amber); }

.timeline {
  display: flex; flex-wrap: wrap; justify-content: space-between; gap: 4px 10px;
  font-family: var(--font-mono); font-size: 12px; color: var(--text-muted);
}
.timeline > span { display: inline-flex; align-items: center; gap: 5px; }
.auto-stop.soon { color: var(--amber); }
.link-btn {
  background: none; border: none; padding: 0; margin-left: 4px;
  color: var(--accent); font: inherit; text-decoration: underline; cursor: pointer;
}
.link-btn:disabled { opacity: 0.5; cursor: wait; }
.card.errored { border-color: color-mix(in srgb, var(--red) 45%, var(--border)); }
.card.errored::before { background: var(--red); }
.in-use {
  display: flex; align-items: center; gap: 5px;
  font-family: var(--font-mono); font-size: 12px; color: var(--green);
  min-width: 0;
}
.in-use svg { flex-shrink: 0; }
.in-use-text { min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.vpn-lock-msg {
  font-size: 11px; color: var(--amber); font-family: var(--font-mono);
  display: inline-flex; align-items: center; gap: 5px;
  background: rgba(255, 170, 0, 0.06);
  border: 1px solid rgba(255, 170, 0, 0.2);
  border-radius: var(--radius-sm); padding: 6px 8px;
}
.vpn-lock-msg svg { flex-shrink: 0; }

.stats { display: flex; flex-direction: column; gap: 8px; }
.stat { display: flex; flex-direction: column; gap: 4px; }
.stat-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-family: var(--font-mono);
  font-size: 11px;
  letter-spacing: 1px;
  color: var(--text-muted);
}
.stat-head > span:first-child { display: inline-flex; align-items: center; gap: 5px; }
.stat-val { color: var(--accent); }
.stat-bar {
  height: 4px;
  border-radius: 2px;
  background: var(--surface-2);
  overflow: hidden;
}
.stat-fill {
  height: 100%;
  background: var(--accent);
  box-shadow: 0 0 6px rgba(0, 245, 255, 0.4);
  border-radius: 2px;
  transition: width 0.4s ease;
}

/* Tailscale address row — a copyable chip styled to match the stat heads. */
.ts-ip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  padding: 4px 8px;
  font-family: var(--font-mono);
  font-size: 11px;
  letter-spacing: 1px;
  color: var(--text-muted);
  cursor: pointer;
  transition: border-color 0.2s, color 0.2s;
}
.ts-ip:hover { border-color: var(--accent-2); color: var(--text); }
.ts-ip > span:first-child { display: inline-flex; align-items: center; gap: 5px; color: var(--accent-2); }
.ts-ip-val { display: inline-flex; align-items: center; gap: 5px; color: var(--accent-2); }
.ts-ip svg { flex-shrink: 0; }

.error-msg {
  font-size: 12px;
  color: var(--red);
  background: rgba(255, 32, 85, 0.06);
  border: 1px solid rgba(255, 32, 85, 0.2);
  border-radius: var(--radius-sm);
  padding: 6px 8px;
  font-family: var(--font-mono);
}

/* Pin the action row to the bottom so cards of varying body length keep
   their buttons aligned across the row, on a single line so every card has an
   identical full-width footer. */
.card-actions { gap: 6px; margin-top: auto; }
.card-actions :deep(.btn) {
  min-width: 0;
  justify-content: center;
  padding: 8px 8px;
  letter-spacing: 0.5px;
  white-space: nowrap;
}
/* Icon-only buttons, the row in quarters: one primary action takes three, or
   Connect two and Stop one; the Actions menu always takes the last one. A grid,
   not flex: flex-basis 0 still adds each button's padding and border on top of
   its share, which left the Actions quarter narrower than Stop's. */
.card-actions { display: grid; grid-template-columns: minmax(0, 3fr) minmax(0, 1fr); }
.card-actions.split { grid-template-columns: minmax(0, 2fr) minmax(0, 1fr) minmax(0, 1fr); }

/* Actions dropdown */
.actions-dd { position: relative; display: flex; min-width: 0; }
.actions-trigger { width: 100%; }
.actions-menu {
  position: absolute;
  bottom: calc(100% + 6px);   /* open upward — cards sit in a grid */
  right: 0;
  min-width: 168px;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  box-shadow: var(--glow-sm), var(--shadow);
  padding: 5px;
  z-index: 50;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.action-item {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 9px 12px;
  background: none;
  border: none;
  cursor: pointer;
  color: var(--text-muted);
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 1px;
  text-transform: uppercase;
  font-family: var(--font-mono);
  border-radius: var(--radius-sm);
  text-align: left;
  transition: all 0.15s;
}
.action-item:hover { color: var(--text); background: var(--accent-dim); }
.action-item:disabled { opacity: 0.4; cursor: not-allowed; }
.action-item:disabled:hover { color: var(--text-muted); background: none; }
.action-item svg { flex-shrink: 0; }
.action-item.danger { color: var(--red); }
.action-item.danger:hover { background: color-mix(in srgb, var(--red) 14%, transparent); }
</style>
