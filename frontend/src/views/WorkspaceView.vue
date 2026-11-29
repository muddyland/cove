<template>
  <div class="workspace-page">
    <div class="top-bar">
      <RouterLink v-if="!lockedToWorkspace" to="/app" class="back-link"><span aria-hidden="true">←</span><span class="bl-label"> GRID</span></RouterLink>
      <div class="ws-info">
        <!-- Locked to this one node when launched as its own installed app: a
             per-workspace PWA is single-purpose, so no cross-node switching. -->
        <div v-if="lockedToWorkspace" class="ws-switcher">
          <span class="ws-name ws-name-locked">
            <img v-if="ws" class="ws-icon" :src="iconUrl || '/favicon.svg'" alt="" />
            {{ ws?.name }}
          </span>
        </div>
        <div v-else class="ws-switcher">
          <button class="ws-switch-btn" :class="{ open: menuOpen }" @click.stop="menuOpen = !menuOpen">
            <img v-if="ws" class="ws-icon" :src="iconUrl || '/favicon.svg'" alt="" />
            <span class="ws-name">{{ ws?.name }}</span>
            <ChevronDown :size="14" class="chev" />
          </button>
          <div v-if="menuOpen" class="switch-menu" @click.stop>
            <button
              v-for="w in switchable"
              :key="w.id"
              type="button"
              class="switch-item"
              :class="{ current: w.id === wsId }"
              @click="selectNode(w)"
            >
              <span class="switch-dot" :class="w.status" :title="statusLabel(w.status)" />
              <span class="switch-name">{{ w.name }}</span>
              <span class="switch-img">{{ w.image_name }}</span>
              <Power v-if="w.status !== 'running'" :size="12" class="switch-boot" />
            </button>
            <p v-if="!switchable.length" class="switch-empty">No workspaces</p>
            <button
              type="button"
              class="switch-item switch-new"
              :disabled="atTotalCap"
              :title="atTotalCap ? `Your account may have at most ${limits?.max_workspaces} workspaces` : undefined"
              @click="openLaunch"
            >
              <Plus :size="13" class="switch-plus" />
              <span class="switch-name">New workspace…</span>
            </button>
          </div>
        </div>
        <StatusBadge v-if="ws" :status="displayStatus(ws)" class="ws-status" />
        <span
          v-if="stopIn !== null && stopIn < 3_600_000"
          class="auto-stop-warn"
          :title="`The admin limit stops workspaces after ${store.maxRuntimeHours} h`"
        >
          <Timer :size="13" /> stops in {{ fmtDuration(stopIn) }}
          <button type="button" class="link-btn" :disabled="extending" @click="handleExtend">Extend</button>
        </span>
        <!-- One entry point for resources, route and container details. The
             route glyph keeps the at-a-glance "VPN / Tailscale is up" signal
             the separate indicators used to give (a running node with a
             routing flag has a healthy sidecar, or it would be in error). -->
        <button
          v-if="ws?.status === 'running'"
          class="sys-btn"
          :class="{ vpn: ws.use_gluetun, ts: ws.use_tailscale }"
          :title="sysInfoTitle"
          aria-label="System info"
          @click="showSysInfo = true"
        >
          <Gauge :size="14" />
          <Lock v-if="ws.use_gluetun" :size="13" class="route-glyph" />
          <Network v-else-if="ws.use_tailscale" :size="13" class="route-glyph" />
        </button>
      </div>
      <RouterLink v-if="!lockedToWorkspace" to="/app" class="brand-center" title="Back to grid">
        <img src="/favicon.svg" alt="" />
        <span>COVE</span>
      </RouterLink>
      <div class="top-actions">
        <!-- On a thin client: restart this screen's browser (anyone), and the
             device's update / reboot for admins. Before Fullscreen, so the
             workspace's own controls stay together on the right. -->
        <ThinClientControls
          v-if="thinClient.info && auth.user"
          ref="tcControls"
          :ws-name="ws?.name"
          @menu-open="actionsMenuOpen = false; menuOpen = false"
        />
        <button
          v-if="ws?.status === 'running'"
          class="bar-btn fs-btn"
          :title="isFullscreen ? 'Exit fullscreen' : 'Fullscreen'"
          :aria-label="isFullscreen ? 'Exit fullscreen' : 'Fullscreen'"
          @click="toggleFullscreen"
        ><component :is="isFullscreen ? Minimize : Maximize" :size="16" /></button>
        <button
          v-if="ws"
          class="bar-btn help-btn"
          title="Workspace help"
          aria-label="Workspace help"
          @click="showHelp = true"
        ><HelpCircle :size="16" /></button>
        <!-- CRT / Install as app / Logs / Halt collapse into a single hamburger on
             the right so the stream keeps as much of the bar as possible. -->
        <div
          v-if="ws?.status === 'running'"
          class="actions-menu-dd"
          :class="{ open: actionsMenuOpen }"
        >
          <button
            class="bar-btn menu-trigger"
            title="Actions"
            aria-label="Workspace actions"
            :aria-expanded="actionsMenuOpen"
            @click.stop="actionsMenuOpen = !actionsMenuOpen"
          ><Menu :size="16" /></button>
          <div v-if="actionsMenuOpen" class="actions-menu" @click.stop>
            <button class="menu-item" :class="{ active: ui.crt }" @click="runAction(ui.toggleCrt)">
              <ScanLine :size="15" /> CRT effect <span class="menu-state">{{ ui.crt ? 'On' : 'Off' }}</span>
            </button>
            <button v-if="!standalone" class="menu-item" @click="runAction(handleInstall)">
              <Download :size="15" /> Install as app
            </button>
            <button
              v-if="ws?.status === 'running' && ws.workspace_type === 'desktop'"
              class="menu-item"
              @click="runAction(() => (showApps = true))"
            >
              <Package :size="15" /> Apps
            </button>
            <button class="menu-item" @click="runAction(() => (showFiles = true))">
              <FolderOpen :size="15" /> Files
            </button>
            <button class="menu-item" @click="runAction(() => (showDiag = true))">
              <Activity :size="15" /> Logs
            </button>
            <button class="menu-item danger" :disabled="stopping" @click="runAction(handleStop)">
              <Square :size="15" /> {{ stopping ? 'Stopping…' : 'Stop' }}
            </button>
          </div>
        </div>
      </div>
    </div>

    <DiagnosticsModal v-if="ws" v-model="showDiag" :ws="ws" />
    <WorkspaceFilesModal v-if="ws && ws.status === 'running'" v-model="showFiles" :ws="ws" />
    <ProotAppsModal v-if="ws && ws.workspace_type === 'desktop'" v-model="showApps" :ws="ws" />
    <SystemInfoModal v-if="ws" v-model="showSysInfo" :ws="ws" :extending="extending" @extend="handleExtend" />

    <DocsModal v-model="showHelp" initial="__quick" />
    <!-- Mounted on first use: the wizard loads images, zones and profiles. -->
    <LaunchWizard v-if="launchMounted" v-model="showLaunch" :route-prefix="inAppRoute ? '/app' : ''" />

    <!-- Stopped takeover for a per-workspace PWA: it's a single-purpose app, so
         on stop there's nowhere to go back to — just confirm it's safe to close. -->
    <div v-if="showHalted" class="overlay-state halted">
      <PowerOff class="halt-icon" :size="56" />
      <p class="boot-text">WORKSPACE STOPPED</p>
      <p class="boot-sub">{{ ws?.name ? `“${ws.name}” has stopped.` : 'The workspace has stopped.' }} It’s safe to close this app now.</p>
    </div>

    <div v-else-if="isBooting" class="overlay-state">
      <img class="boot-icon" src="/favicon.svg" alt="" />
      <p class="boot-text">{{ bootTitle }}<span class="ellipsis" /></p>
      <p class="boot-sub">{{ bootSub }}</p>
      <div v-if="pullPct !== null" class="boot-progress" role="progressbar" :aria-valuenow="pullPct" aria-valuemin="0" aria-valuemax="100">
        <div class="boot-progress-fill" :style="{ width: pullPct + '%' }" />
      </div>
      <p v-if="ws?.pull_progress" class="boot-hint">The first start of an image downloads it; later starts only fetch updates.</p>
    </div>

    <div v-else-if="bootError" class="overlay-state error">
      <p class="error-text">⚠ {{ bootError }}</p>
      <NeonButton variant="secondary" :loading="booting" @click="retryBoot">RETRY</NeonButton>
    </div>

    <!-- Admin opening ANOTHER user's node in subpath mode: the stream is framed
         same-origin with this app, so whatever runs inside that workspace can
         script against this page with the admin's session. Make it a deliberate
         choice rather than a click-through. Subdomain mode has no such exposure. -->
    <div v-else-if="foreignStreamPending" class="overlay-state error">
      <p class="error-text">⚠ This workspace belongs to another user</p>
      <p class="boot-sub">
        In subpath routing mode its desktop shares this app's origin. Opening it lets code
        running in that workspace act with your admin session. Prefer subdomain routing
        (COVE_WORKSPACE_DOMAIN) for multi-user installs.
      </p>
      <div class="foreign-actions">
        <NeonButton variant="secondary" @click="router.push('/app')">BACK</NeonButton>
        <NeonButton variant="primary" @click="acceptForeignStream">OPEN ANYWAY</NeonButton>
      </div>
    </div>

    <!-- Another browser or thin client opened this workspace: Selkies serves one
         controlling screen and disconnected this one. Say where it went instead
         of leaving a dead stream on screen. -->
    <div v-else-if="movedTo" class="overlay-state moved">
      <MonitorUp class="halt-icon" :size="56" />
      <p class="boot-text">SESSION MOVED</p>
      <p class="boot-sub">
        “{{ ws?.name }}” is now open on <strong>{{ movedTo.label || 'another screen' }}</strong>{{ movedSince ? ` since ${movedSince}` : '' }}.
        A workspace streams to one screen at a time, so this one was disconnected.
      </p>
      <div class="foreign-actions">
        <NeonButton v-if="!lockedToWorkspace" variant="secondary" @click="router.push('/app')">← BACK</NeonButton>
        <NeonButton variant="primary" :loading="connecting" @click="takeBack">TAKE IT BACK HERE</NeonButton>
      </div>
    </div>

    <!-- About to open a stream that's open on another screen right now:
         opening it here disconnects that one, so say so and let the user
         choose rather than silently taking it. -->
    <div v-else-if="takeoverFrom" class="overlay-state moved takeover">
      <MonitorUp class="halt-icon" :size="56" />
      <p class="boot-text">ALREADY IN USE</p>
      <p class="boot-sub">
        “{{ ws?.name }}” is open on <strong>{{ takeoverFrom.label || 'another screen' }}</strong>{{ takeoverSince ? ` since ${takeoverSince}` : '' }}.
        A workspace streams to one screen at a time: opening it here takes it over and disconnects that one.
      </p>
      <div class="foreign-actions">
        <NeonButton v-if="!lockedToWorkspace" variant="secondary" @click="router.push('/app')">← BACK</NeonButton>
        <NeonButton variant="warn" :loading="connecting" @click="acceptTakeover">TAKE OVER HERE</NeonButton>
      </div>
    </div>

    <div class="frame-wrap" v-else-if="ws?.status === 'running' && streamUrl" ref="frameWrap">
      <iframe
        ref="streamFrame"
        :src="streamUrl"
        class="workspace-frame"
        allow="autoplay; clipboard-read; clipboard-write; fullscreen; camera; microphone; screen-wake-lock"
        allowfullscreen
      />
      <!-- CRT scanline / flicker overlay (pointer-events:none so the stream stays
           interactive). Toggled per-user from the top bar. -->
      <div v-if="ui.crt" class="crt-overlay" aria-hidden="true" />
      <!-- Drop files onto the stream. A page can't see a drag over a
           cross-origin iframe, so the overlay goes up as soon as a file drag
           shows up anywhere we can see it (the top bar, the page edges, or the
           stream itself when it's same-origin) and then catches the drop. -->
      <div
        v-if="dropActive"
        class="drop-overlay"
        @dragover.prevent="onOverlayDragOver"
        @dragleave="onOverlayDragLeave"
        @drop.prevent="onStreamDrop"
      >
        <div class="drop-card">
          <Upload :size="28" />
          <p>Drop to copy into <strong>~/{{ dropFolder }}</strong></p>
          <p class="drop-sub">{{ ws?.ephemeral ? 'This workspace is ephemeral: files are gone when it stops.' : 'Kept with the workspace\'s home folder.' }}</p>
        </div>
      </div>
      <div v-if="ws && streamTransfers.length && !showFiles" class="drop-progress">
        <WsTransferList :ws-id="ws.id" source="stream" />
      </div>
    </div>

    <!-- Node is up but the route isn't live yet (or stream-auth failed): hold
         here instead of dropping the user on a raw 404. -->
    <div v-else-if="ws?.status === 'running' && streamError" class="overlay-state error">
      <p class="error-text">⚠ {{ streamError }}</p>
      <div class="foreign-actions">
        <NeonButton variant="secondary" @click="showDiag = true">LOGS</NeonButton>
        <NeonButton variant="secondary" :loading="connecting" @click="retryStream">RETRY</NeonButton>
      </div>
    </div>

    <div v-else-if="ws?.status === 'running'" class="overlay-state">
      <img class="boot-icon" src="/favicon.svg" alt="" />
      <p class="boot-text">CONNECTING<span class="ellipsis" /></p>
      <p class="boot-sub">Opening the stream — one moment…</p>
    </div>

    <div v-else-if="ws?.status === 'error'" class="overlay-state error">
      <p class="error-text">⚠ {{ ws.error_message || 'The workspace failed to start' }}</p>
      <div class="foreign-actions">
        <NeonButton v-if="!lockedToWorkspace" variant="secondary" @click="router.push('/app')">← BACK</NeonButton>
        <NeonButton variant="secondary" @click="showDiag = true">LOGS</NeonButton>
        <NeonButton variant="success" :loading="booting" @click="restartFromError">RESTART</NeonButton>
      </div>
    </div>

    <!-- Stopped (from another tab, an admin, or the max-runtime limit) while
         this page was open: say so instead of a blank screen. -->
    <div v-else-if="ws && (ws.status === 'stopped' || ws.status === 'stopping' || ws.status === 'migrating')" class="overlay-state halted">
      <PowerOff class="halt-icon" :size="56" />
      <p class="boot-text">WORKSPACE {{ statusLabel(ws.status).toUpperCase() }}</p>
      <p class="boot-sub">“{{ ws.name }}” is not running.</p>
      <div class="foreign-actions">
        <NeonButton v-if="!lockedToWorkspace" variant="secondary" @click="router.push('/app')">← BACK</NeonButton>
        <NeonButton v-if="ws.status === 'stopped'" variant="success" :loading="booting" @click="restartFromError">START</NeonButton>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted, watch } from 'vue'
import { useRoute, useRouter, RouterLink } from 'vue-router'
import { workspacesApi } from '@/api/workspaces'
import { leaseTime, useStreamLease } from '@/composables/useStreamLease'
import { useWorkspacesStore } from '@/stores/workspaces'
import { useUiStore } from '@/stores/ui'
import { useAuthStore } from '@/stores/auth'
import { useThinClientStore } from '@/stores/thinClient'
import StatusBadge from '@/components/StatusBadge.vue'
import ThinClientControls from '@/components/ThinClientControls.vue'
import NeonButton from '@/components/NeonButton.vue'
import DiagnosticsModal from '@/components/DiagnosticsModal.vue'
import ProotAppsModal from '@/components/ProotAppsModal.vue'
import SystemInfoModal from '@/components/SystemInfoModal.vue'
import DocsModal from '@/components/DocsModal.vue'
import LaunchWizard from '@/components/LaunchWizard.vue'
import type { WorkspaceLimits } from '@/types'
import { promptInstall, isStandalone } from '@/pwa'
import { workspaceIconUrl, type IconSource } from '@/utils/workspaceIcon'
import { ScanLine, Maximize, Minimize, ChevronDown, MonitorUp, Power, PowerOff, Square, Download, Lock, Network, Activity, Gauge, Menu, HelpCircle, Package, Timer, FolderOpen, Upload, Plus } from 'lucide-vue-next'
import WorkspaceFilesModal from '@/components/WorkspaceFilesModal.vue'
import WsTransferList from '@/components/WsTransferList.vue'
import { useWsTransfersStore } from '@/stores/wsTransfers'
import { dropFolderFor, filesFromDrop, isFileDrag } from '@/utils/wsDrop'
import { autoStopAt, displayStatus, fmtDuration, pullPercent, startingDetail, statusLabel } from '@/utils/workspaceStatus'
import { useNow } from '@/composables/useNow'

const route = useRoute()
const router = useRouter()
const store = useWorkspacesStore()
const auth = useAuthStore()
const ui = useUiStore()
// Is this page running on a thin client? (Asked once per page load; a 404 on
// an ordinary browser.) Decides whether the top bar gets its controls.
const thinClient = useThinClientStore()
thinClient.load()
const tcControls = ref<{ close: () => void } | null>(null)

const wsId = computed(() => Number(route.params.id))
const ws = computed(() => store.items.find(w => w.id === wsId.value))
// The site's favicon for a browser node pinned to one site, else the image logo.
const iconUrl = computed(() => (ws.value ? workspaceIconUrl(ws.value) : null))
const pullPct = computed(() => (ws.value ? pullPercent(ws.value) : null))
const bootTitle = computed(() => {
  if (!ws.value) return 'LOADING'
  if (pullPct.value !== null) return `DOWNLOADING IMAGE ${pullPct.value}%`
  if (ws.value.status === 'running') return ws.value.workspace_type === 'desktop' ? 'STARTING DESKTOP' : 'STARTING'
  return 'STARTING WORKSPACE'
})
const bootSub = computed(() => (ws.value ? startingDetail(ws.value) : null) ?? 'Waiting for the container to start…')

// Max-runtime auto-stop countdown (only surfaced in the last hour).
const now = useNow()
const stopIn = computed(() => {
  const at = ws.value ? autoStopAt(ws.value, store.maxRuntimeHours) : null
  return at === null ? null : Math.max(0, at - now.value)
})
const extending = ref(false)
async function handleExtend() {
  extending.value = true
  try {
    await store.extend(wsId.value)
    ui.toast(`Extended by ${store.maxRuntimeHours} h`, 'success')
  } catch (e: any) {
    ui.toast(e.message || 'Could not extend', 'error')
  } finally {
    extending.value = false
  }
}
const stopping = ref(false)
const showDiag = ref(false)
const showApps = ref(false)
const showHelp = ref(false)
const showSysInfo = ref(false)
const showFiles = ref(false)

// ── Drop files onto the stream ──
const transfers = useWsTransfersStore()
const streamFrame = ref<HTMLIFrameElement | null>(null)
const dropActive = ref(false)
const dropFolder = computed(() => (ws.value ? dropFolderFor(ws.value) : 'Desktop'))
// The progress strip only shows uploads started by a drop on the stream; the
// Files dialog shows its own.
const streamTransfers = computed(() =>
  ws.value ? transfers.items.filter(t => t.wsId === ws.value!.id && t.source === 'stream') : [],
)
let dropHideTimer: ReturnType<typeof setTimeout> | null = null

function canDrop() {
  return ws.value?.status === 'running' && !showFiles.value
}
function armDrop(e: DragEvent) {
  if (!canDrop() || !isFileDrag(e)) return
  e.preventDefault()
  dropActive.value = true
  if (dropHideTimer) { clearTimeout(dropHideTimer); dropHideTimer = null }
}
function onOverlayDragOver(e: DragEvent) {
  if (e.dataTransfer) e.dataTransfer.dropEffect = 'copy'
  if (dropHideTimer) { clearTimeout(dropHideTimer); dropHideTimer = null }
}
// dragleave also fires when moving between the overlay's own children, so
// wait a moment for a following dragover before taking the overlay down.
function onOverlayDragLeave() {
  if (dropHideTimer) clearTimeout(dropHideTimer)
  dropHideTimer = setTimeout(() => { dropActive.value = false }, 120)
}
function onStreamDrop(e: DragEvent) {
  dropActive.value = false
  if (!ws.value) return
  const { files, folders } = filesFromDrop(e.dataTransfer)
  if (folders) ui.toast(`Skipped ${folders} folder${folders === 1 ? '' : 's'} — drop the files inside instead`, 'info')
  if (files.length) transfers.enqueue(ws.value.id, dropFolder.value, files, 'stream')
}
// A drop that misses the overlay (released over the top bar) must not make
// the browser navigate to the file.
function swallowDrop(e: DragEvent) {
  if (isFileDrag(e)) e.preventDefault()
  dropActive.value = false
}
function endDrag() { dropActive.value = false }
// Same-origin stream (subpath mode): listen inside the iframe too, so a drag
// that enters straight over the stream still raises the overlay.
let frameDoc: Document | null = null
function hookFrame() {
  unhookFrame()
  try {
    const doc = streamFrame.value?.contentDocument
    if (!doc) return
    doc.addEventListener('dragenter', armDrop as EventListener, true)
    doc.addEventListener('dragover', armDrop as EventListener, true)
    frameDoc = doc
  } catch {
    // Cross-origin (subdomain mode): the page-level listeners are all we get.
  }
}
function unhookFrame() {
  frameDoc?.removeEventListener('dragenter', armDrop as EventListener, true)
  frameDoc?.removeEventListener('dragover', armDrop as EventListener, true)
  frameDoc = null
}
watch(streamFrame, el => { if (el) el.addEventListener('load', hookFrame); hookFrame() })
window.addEventListener('dragenter', armDrop)
window.addEventListener('dragover', armDrop)
window.addEventListener('drop', swallowDrop)
window.addEventListener('dragend', endDrag)
onUnmounted(() => {
  window.removeEventListener('dragenter', armDrop)
  window.removeEventListener('dragover', armDrop)
  window.removeEventListener('drop', swallowDrop)
  window.removeEventListener('dragend', endDrag)
  unhookFrame()
  if (dropHideTimer) clearTimeout(dropHideTimer)
})
// The corner strip says where each dropped file went; failures also toast.
// Once the last one finishes cleanly, the strip clears itself.
let stripTimer: ReturnType<typeof setTimeout> | null = null
const offTransfer = transfers.onFinished(t => {
  if (!ws.value || t.wsId !== ws.value.id || t.source !== 'stream') return
  if (t.status === 'error') ui.toast(`${t.name}: ${t.error}`, 'error')
  if (stripTimer) clearTimeout(stripTimer)
  const busy = streamTransfers.value.some(x => x.status === 'queued' || x.status === 'uploading')
  if (!busy) stripTimer = setTimeout(() => ws.value && transfers.clearDone(ws.value.id, 'stream'), 6000)
})
onUnmounted(() => { offTransfer(); if (stripTimer) clearTimeout(stripTimer) })
const sysInfoTitle = computed(() => {
  const w = ws.value
  if (!w) return 'System info'
  const route = w.use_gluetun
    ? `VPN connected${w.routing_profile_name ? ` (${w.routing_profile_name})` : ''}`
    : w.use_tailscale
      ? `Tailscale connected${w.routing_profile_name ? ` (${w.routing_profile_name})` : ''}${w.ts_exit_node ? ` · exit node ${w.ts_exit_node}` : ''}`
      : 'Direct'
  return `System info · ${route}`
})
const streamUrl = ref<string | null>(null)
// A same-origin (subpath) stream URL for a node the current user does not own,
// held back until the admin explicitly accepts the exposure (see loadStreamUrl).
const foreignStreamPending = ref<string | null>(null)
// Set while we poll for Traefik to publish the node's route (see loadStreamUrl);
// streamError holds a message if the route never came up or stream-auth failed.
const connecting = ref(false)
const streamError = ref<string | null>(null)
const frameWrap = ref<HTMLElement | null>(null)
const isFullscreen = ref(false)
let pollTimer: ReturnType<typeof setInterval> | null = null

// Quick-switch dropdown: jump between nodes (and boot stopped ones) without
// going via the grid. Running nodes first, then booting, then the rest.
const menuOpen = ref(false)
const switchable = computed(() => {
  const rank = (s: string) => (s === 'running' ? 0 : s === 'creating' || s === 'stopping' ? 1 : 2)
  return [...store.items].sort(
    (a, b) => rank(a.status) - rank(b.status) || a.name.localeCompare(b.name),
  )
})
function closeMenu() { menuOpen.value = false }

// "New workspace…" at the bottom of the menu: the dashboard's launch wizard,
// without leaving this stream. It goes to the new workspace's stream once
// launched. The account's total cap is re-read each time the menu opens, as
// on the dashboard (the API refuses past it anyway).
const showLaunch = ref(false)
const launchMounted = ref(false)
const limits = ref<WorkspaceLimits | null>(null)
const atTotalCap = computed(() => !!limits.value?.max_workspaces && store.items.length >= limits.value.max_workspaces)
function openLaunch() {
  menuOpen.value = false
  launchMounted.value = true
  showLaunch.value = true
}

async function selectNode(w: { id: number; name: string; status: string }) {
  menuOpen.value = false
  if (w.id === wsId.value) return  // already viewing it
  if (w.status !== 'running') {
    try {
      await store.start(w.id)
      ui.toast(`Starting ${w.name}…`, 'info')
    } catch (e: any) {
      ui.toast(e.message || 'Failed to start', 'error')
      return
    }
  }
  // Stay in the current context: inside the dashboard app keep the /app prefix;
  // from a standalone per-workspace entry switch to the sibling node's entry.
  router.push(`${inAppRoute.value ? '/app' : ''}/workspace/${w.id}`)
}
watch(menuOpen, (open) => {
  if (open) document.addEventListener('click', closeMenu)
  else document.removeEventListener('click', closeMenu)
  if (open) workspacesApi.limits().then(l => { limits.value = l }).catch(() => {})
  if (open) tcControls.value?.close()
})

// Top-bar actions hamburger (CRT / Fullscreen / Logs / Halt).
const actionsMenuOpen = ref(false)
function closeActionsMenu() { actionsMenuOpen.value = false }
watch(actionsMenuOpen, (open) => {
  if (open) document.addEventListener('click', closeActionsMenu)
  else document.removeEventListener('click', closeActionsMenu)
  if (open) tcControls.value?.close()
})
// Close the menu, then run the chosen action.
function runAction(fn: () => void) {
  actionsMenuOpen.value = false
  fn()
}
// The router reuses this component instance across /workspace/:id changes, so
// onMounted doesn't re-run. Re-initialise for the new node: drop the previous
// node's stream URL (forcing the iframe to reload), restart polling if it's
// booting, and mint a fresh stream URL if it's already running.
watch(wsId, async () => {
  menuOpen.value = false
  streamUrl.value = null
  dismissMoved()
  resetTakeover()
  foreignStreamPending.value = null
  streamError.value = null
  connecting.value = false
  if (pollTimer) { clearInterval(pollTimer); pollTimer = null }
  if (!ws.value) await store.fetch()
  if (!ws.value) return notFound()
  startPollIfNeeded()
  await loadStreamUrl()
})

// Fullscreen the whole frame wrapper (iframe + CRT overlay + branding), not
// just the iframe, so the overlay stays in sync.
function toggleFullscreen() {
  if (document.fullscreenElement) {
    document.exitFullscreen?.()
  } else {
    frameWrap.value?.requestFullscreen?.().catch(() => {})
  }
}
function onFullscreenChange() {
  isFullscreen.value = document.fullscreenElement === frameWrap.value
}

function sleep(ms: number) {
  return new Promise(resolve => setTimeout(resolve, ms))
}

// A node reports "running" the instant its container answers, but Traefik still
// has to publish the route — instant for local nodes, up to one HTTP-provider
// poll (~10s) for remote-zone ones. Until then the stream URL 404s (nothing
// matched, so the 502-504 error page can't apply either). Poll the readiness
// probe so we only load the iframe once the route is actually live.
async function waitForStreamReady(id: number): Promise<boolean> {
  const deadline = Date.now() + 25000
  let probes = 0
  while (Date.now() < deadline) {
    if (id !== wsId.value) return false  // switched workspaces mid-wait
    if (ws.value?.status !== 'running') return false  // left running (stopped/errored)
    try {
      const { ready } = await workspacesApi.streamReady(id)
      if (ready) return true
    } catch {
      // Transient (e.g. a blip talking to the control plane) — keep polling.
    }
    // A route that won't come up usually means the container died. Re-read the
    // workspace every other miss so its real state (error + reason) replaces
    // the spinner within seconds, rather than a generic timeout after 25s.
    if (++probes % 2 === 0) {
      try {
        if (!(await store.refreshOne(id))) return false
      } catch {
        // transient — the next probe will retry
      }
      if (ws.value?.status !== 'running') return false
    }
    await sleep(1500)
  }
  return false
}

async function loadStreamUrl() {
  // Gate on Traefik routing, then mint the authenticated iframe URL. In subdomain
  // mode that URL carries a one-time token that bootstraps a per-workspace stream
  // cookie; in subpath mode it is the plain same-origin path. Never reuse the SPA
  // session cookie cross-origin.
  if (!ws.value?.connectable || streamUrl.value || connecting.value || takeoverFrom.value) return
  const id = wsId.value
  connecting.value = true
  streamError.value = null
  try {
    const ready = await waitForStreamReady(id)
    if (id !== wsId.value) return
    if (!ready) {
      // Left "running" (crashed, stopped elsewhere): the status overlay explains
      // it. Only a still-running workspace gets the slow-route message.
      if (ws.value?.status === 'running') {
        streamError.value = 'The stream is taking longer than usual to come up. Check the logs, or retry.'
      }
      return
    }
    // Open on another screen right now? Ask before taking it over (unless the
    // user already chose to, here or with "Take it back").
    if (!takeoverOk) {
      try {
        const lease = await workspacesApi.peekStream(id, viewerId)
        if (id !== wsId.value) return
        if (!lease.holder) {
          takeoverFrom.value = { label: lease.label, since: lease.since }
          return
        }
      } catch {
        // Can't tell (older server, blip): open it as before.
      }
    }
    const { url, consent_required } = await workspacesApi.streamAuth(id)
    if (id !== wsId.value) return
    const sameOrigin = url.startsWith('/') && !url.startsWith('//')
    if (consent_required || (sameOrigin && auth.user && ws.value && ws.value.user_id !== auth.user.id)) {
      foreignStreamPending.value = url
      return
    }
    streamUrl.value = url
  } catch (e: any) {
    if (id === wsId.value) streamError.value = e.message || 'Failed to open the stream'
  } finally {
    if (id === wsId.value) connecting.value = false
  }
}

// Manual "RETRY" from the connection-error overlay: drop any stale URL and run
// the readiness-gated load again from scratch.
async function acceptForeignStream() {
  // The server enforces the choice: it records the consent, and ForwardAuth
  // refuses the stream without it.
  if (!foreignStreamPending.value) return
  const id = wsId.value
  foreignStreamPending.value = null
  connecting.value = true
  try {
    const { url } = await workspacesApi.streamAuth(id, true)
    if (id === wsId.value) streamUrl.value = url
  } catch (e: any) {
    if (id === wsId.value) streamError.value = e.message || 'Failed to open the stream'
  } finally {
    if (id === wsId.value) connecting.value = false
  }
}

function retryStream() {
  streamError.value = null
  streamUrl.value = null
  foreignStreamPending.value = null
  loadStreamUrl()
}

// ── Stream hand-off ──────────────────────────────────────────────────────
// Opening this workspace on another screen disconnects this page's stream
// (Selkies serves one); useStreamLease notices and says where it went.
const { viewerId, movedTo, movedSince, dismissMoved } = useStreamLease(wsId, streamUrl)

// Set when the stream is open on another screen as this page is about to
// open it (see loadStreamUrl); takeoverOk once the user chose to take it.
// Both are per workspace: switching nodes resets them.
const takeoverFrom = ref<{ label: string | null; since: string | null } | null>(null)
const takeoverSince = computed(() => leaseTime(takeoverFrom.value?.since))
let takeoverOk = false
function resetTakeover() {
  takeoverFrom.value = null
  takeoverOk = false
}
function acceptTakeover() {
  takeoverOk = true
  takeoverFrom.value = null
  streamError.value = null
  loadStreamUrl()
}

// "Take it back here": open the stream again; claiming it moves the other screen
// to this same message. Choosing that is the warning, so no second one.
function takeBack() {
  dismissMoved()
  takeoverOk = true
  streamError.value = null
  loadStreamUrl()
}

onMounted(async () => {
  document.addEventListener('fullscreenchange', onFullscreenChange)
  // Keep the whole list fresh too (quick-switch menu, and noticing this
  // workspace being stopped/deleted elsewhere while you're on it).
  store.startPolling()
  if (!ws.value) await store.fetch()
  if (!ws.value) {
    notFound()
    return
  }
  await ensureRunningIfLocked()
  startPollIfNeeded()
  await loadStreamUrl()
})
onUnmounted(() => {
  store.stopPolling()
  document.removeEventListener('fullscreenchange', onFullscreenChange)
  document.removeEventListener('click', closeMenu)
  document.removeEventListener('click', closeActionsMenu)
  if (pollTimer) clearInterval(pollTimer)
})

watch(() => [ws.value?.status, ws.value?.connectable] as const, ([s, connectable]) => {
  // Leaving running (stopped/crashed elsewhere) tears the dead stream down so
  // the matching status overlay shows instead of a frozen frame.
  if (s !== 'running') {
    streamUrl.value = null
    streamError.value = null
    dismissMoved()
    resetTakeover()
  }
  if ((s === 'running' && connectable) || s === 'error' || s === 'stopped') {
    if (pollTimer) { clearInterval(pollTimer); pollTimer = null }
    booting.value = false
  }
  if (s === 'running' && !movedTo.value) {
    if (connectable) loadStreamUrl()
    else startPollIfNeeded()
  }
})

// The workspace is gone (deleted elsewhere, or a stale link): don't spin.
function notFound() {
  if (pollTimer) { clearInterval(pollTimer); pollTimer = null }
  ui.toast('That workspace no longer exists', 'error')
  if (!lockedToWorkspace.value) router.replace('/app')
}

// Fast (2s) poll of just this workspace while it's starting, on top of the
// store's list poll, so the stream opens as soon as the first frame exists.
function startPollIfNeeded() {
  const waiting = ws.value?.status === 'creating' || (ws.value?.status === 'running' && !ws.value.connectable)
  if (waiting && !pollTimer) {
    pollTimer = setInterval(async () => {
      let fresh
      try {
        fresh = await store.refreshOne(wsId.value)
      } catch {
        return  // transient: try again on the next tick
      }
      if (!fresh) return notFound()
      if (fresh.status !== 'creating' && (fresh.status !== 'running' || fresh.connectable)) {
        clearInterval(pollTimer!)
        pollTimer = null
      }
    }, 2000)
  }
}

// Restart from the error / stopped overlay without going back to the grid.
async function restartFromError() {
  booting.value = true
  bootError.value = null
  streamUrl.value = null
  streamError.value = null
  try {
    await store.start(wsId.value)
    startPollIfNeeded()
  } catch (e: any) {
    ui.toast(e.message || 'Failed to start workspace', 'error')
    booting.value = false
  }
}

// --- Per-workspace PWA identity ---------------------------------------------
// While viewing a workspace, swap the app's manifest/title/icon to that node's
// so the browser's "Install" / "Add to Home Screen" creates an app that looks
// like the workspace (e.g. a Brave icon named "Brave") and launches straight
// into it. Restored to the Cove defaults when leaving the page.
const standalone = ref(isStandalone())

// True when viewing inside the dashboard app (/app/workspace/:id) rather than at
// the standalone per-workspace entry (/workspace/:id). Only the standalone entry
// carries the per-workspace PWA identity + is installable as its own app.
const inAppRoute = computed(() => route.path.startsWith('/app/'))

// A standalone per-workspace app (its own icon, launched at /workspace/:id) is
// locked to this single node — no switcher. The dashboard PWA (/app/...) keeps
// switching, since browsing across nodes is its whole purpose.
const lockedToWorkspace = computed(() => standalone.value && !inAppRoute.value)

// Set when the user halts from inside the per-workspace PWA: there's nowhere to
// go back to, so we show a "safe to close" takeover instead of navigating.
const halted = ref(false)
// Set while auto-booting an offline node on PWA launch.
const booting = ref(false)
// Set when the PWA auto-boot is refused (e.g. the single VPN connection is
// already in use by another workspace) — shown instead of a blank screen.
const bootError = ref<string | null>(null)
const showHalted = computed(() => lockedToWorkspace.value && halted.value)
// Booting covers a running node whose stream hasn't rendered its first frame
// yet: connecting then leaves a dead stream that only a reload recovers.
const isBooting = computed(
  () =>
    !showHalted.value &&
    !bootError.value &&
    (booting.value ||
      !ws.value ||
      ws.value.status === 'creating' ||
      (ws.value.status === 'running' && !ws.value.connectable)),
)

// A per-workspace PWA opened while its node is offline boots it automatically and
// shows the booting screen — the app is for that one node, so there's nothing to
// do but bring it up. Not in the dashboard/browser, where the user starts nodes
// explicitly from the grid.
async function ensureRunningIfLocked() {
  if (!lockedToWorkspace.value || halted.value) return
  if (ws.value?.status !== 'stopped') return
  booting.value = true
  bootError.value = null
  try {
    await store.start(wsId.value)
  } catch (e: any) {
    // Most likely the single VPN connection is already taken by another node
    // (409). Surface it in place — there's no grid to fall back to in a PWA.
    bootError.value = e.message || 'Failed to start workspace'
    booting.value = false
    return
  }
  startPollIfNeeded()
}

function retryBoot() {
  bootError.value = null
  ensureRunningIfLocked()
}

function isIos(): boolean {
  const ua = navigator.userAgent || ''
  return (
    /iP(hone|ad|od)/.test(ua) ||
    // iPadOS reports as desktop Safari but has touch points.
    (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1)
  )
}

let savedManifestHref: string | null = null
let savedManifestCrossOrigin: string | null = null
let savedTitle: string | null = null
let savedAppleTitle: string | null = null
let savedAppleIcon: string | null = null

function headLink(rel: string): HTMLLinkElement {
  let el = document.head.querySelector<HTMLLinkElement>(`link[rel="${rel}"]`)
  if (!el) {
    el = document.createElement('link')
    el.rel = rel
    document.head.appendChild(el)
  }
  return el
}
function headMeta(name: string): HTMLMetaElement {
  let el = document.head.querySelector<HTMLMetaElement>(`meta[name="${name}"]`)
  if (!el) {
    el = document.createElement('meta')
    el.name = name
    document.head.appendChild(el)
  }
  return el
}

function applyAppIdentity(w: IconSource & { name: string }) {
  const manifest = headLink('manifest')
  if (savedManifestHref === null) {
    savedManifestHref = manifest.getAttribute('href') ?? ''
    savedManifestCrossOrigin = manifest.getAttribute('crossorigin')
  }
  // use-credentials so the browser sends the session cookie when fetching this
  // authenticated, same-origin manifest.
  manifest.setAttribute('crossorigin', 'use-credentials')
  manifest.setAttribute('href', `/api/workspaces/${w.id}/manifest.webmanifest`)

  if (savedTitle === null) savedTitle = document.title
  document.title = w.name

  const appleTitle = headMeta('apple-mobile-web-app-title')
  if (savedAppleTitle === null) savedAppleTitle = appleTitle.getAttribute('content')
  appleTitle.setAttribute('content', w.name)

  // iOS uses apple-touch-icon (not manifest icons) for the home-screen icon, so
  // it needs the same site-favicon-then-logo choice the manifest makes.
  const appleIcon = headLink('apple-touch-icon')
  if (savedAppleIcon === null) savedAppleIcon = appleIcon.getAttribute('href')
  appleIcon.setAttribute('href', workspaceIconUrl(w) || '/apple-touch-icon.png')
}

function restoreAppIdentity() {
  const manifest = document.head.querySelector<HTMLLinkElement>('link[rel="manifest"]')
  if (manifest && savedManifestHref !== null) {
    manifest.setAttribute('href', savedManifestHref)
    if (savedManifestCrossOrigin === null) manifest.removeAttribute('crossorigin')
    else manifest.setAttribute('crossorigin', savedManifestCrossOrigin)
  }
  if (savedTitle !== null) document.title = savedTitle
  if (savedAppleTitle !== null) {
    const el = document.head.querySelector<HTMLMetaElement>('meta[name="apple-mobile-web-app-title"]')
    if (el) el.setAttribute('content', savedAppleTitle)
  }
  if (savedAppleIcon !== null) {
    const el = document.head.querySelector<HTMLLinkElement>('link[rel="apple-touch-icon"]')
    if (el) el.setAttribute('href', savedAppleIcon)
  }
  savedManifestHref = savedTitle = savedAppleTitle = savedAppleIcon = null
  savedManifestCrossOrigin = null
}

// Swap in the per-workspace identity only on the standalone entry; inside the
// dashboard app keep the Cove identity (and don't make /app/workspace claim the
// workspace manifest).
function syncAppIdentity() {
  if (ws.value && !inAppRoute.value) applyAppIdentity(ws.value)
  else restoreAppIdentity()
}
watch(
  () => [ws.value?.id, ws.value?.name, ws.value?.image_logo, ws.value?.favicon_at, inAppRoute.value] as const,
  syncAppIdentity,
  { immediate: true },
)
onUnmounted(restoreAppIdentity)

async function handleInstall() {
  // Inside the dashboard app the page is within its /app scope, so the browser
  // suppresses installing a second app here. Hop to the standalone entry (its own
  // scope) where the per-workspace app is installable.
  if (inAppRoute.value) {
    window.location.assign(`/workspace/${wsId.value}`)
    return
  }
  const outcome = await promptInstall()
  if (outcome === 'accepted') {
    standalone.value = true
    ui.toast(`Installed ${ws.value?.name ?? 'app'}`, 'success')
    return
  }
  if (outcome === 'dismissed') return
  // 'unavailable' — the browser gave us no install prompt. Why depends on platform.
  if (isIos()) {
    if (isStandalone()) {
      // Inside the installed app there's no Share menu; bounce to Safari where
      // "Add to Home Screen" is available.
      window.open(window.location.href, '_blank')
      ui.toast('Opened in your browser — use Share → Add to Home Screen to install', 'info', 7000)
    } else {
      ui.toast('Tap the Share button, then "Add to Home Screen" to install this app', 'info', 7000)
    }
    return
  }
  // Desktop / Android Chromium (incl. Brave): no programmatic prompt means it's
  // either already installed or the browser is offering it elsewhere. Point at the
  // address-bar install icon.
  ui.toast(
    'Use the install icon in your browser’s address bar to install this workspace as an app.',
    'info',
    7000,
  )
}

async function handleStop() {
  stopping.value = true
  try {
    await store.stop(wsId.value)
    if (lockedToWorkspace.value) {
      // Per-workspace PWA: no grid to return to — show the "safe to close" state.
      halted.value = true
    } else {
      router.push('/app')
    }
  } catch (e: any) {
    ui.toast(e.message, 'error')
  } finally {
    stopping.value = false
  }
}
</script>

<style scoped>
/* Use the dynamic viewport unit so mobile browser chrome (the collapsing URL
   bar) can't push the bottom of the stream out of view; 100vh is the fallback
   for browsers without dvh. overscroll-behavior:none kills iOS rubber-banding. */
.workspace-page {
  display: flex; flex-direction: column;
  height: 100vh;
  height: 100dvh;
  background: #000; overflow: hidden;
  overscroll-behavior: none;
}

.top-bar {
  display: flex; align-items: center; gap: 16px;
  padding: 0 16px;
  /* Sit clear of the iOS notch / status bar (black-translucent makes the page
     draw underneath it). The inset is 0 on devices without a notch. */
  padding-left: max(16px, env(safe-area-inset-left));
  padding-right: max(16px, env(safe-area-inset-right));
  padding-top: env(safe-area-inset-top);
  box-sizing: content-box;
  height: 44px;
  background: var(--surface);
  border-bottom: 1px solid var(--border);
  flex-shrink: 0;
  position: relative;
  z-index: 10;
}
.top-bar::after {
  content: '';
  position: absolute; bottom: -1px; left: 0; right: 0; height: 1px;
  background: linear-gradient(90deg, transparent, var(--accent), transparent);
  opacity: 0.5;
}

.back-link {
  display: inline-flex; align-items: center;
  font-family: var(--font-mono); font-size: 12px; letter-spacing: 1px;
  color: var(--accent); text-decoration: none; flex-shrink: 0;
  padding: 4px 10px;
  border: 1px solid rgba(0, 245, 255, 0.4);
  border-radius: var(--radius-sm);
  text-shadow: var(--glow-sm);
  transition: all 0.15s;
}
.back-link:hover {
  color: #fff;
  border-color: var(--accent);
  background: var(--accent-dim);
  box-shadow: var(--glow-sm);
}

.ws-info { display: flex; align-items: center; gap: 10px; flex: 1; min-width: 0; }
.ws-name { font-family: var(--font-mono); font-size: 12px; letter-spacing: 1px; }
.ws-name-locked { display: inline-flex; align-items: center; gap: 6px; padding: 3px 8px; color: var(--text); }
.ws-icon { width: 16px; height: 16px; border-radius: 3px; object-fit: contain; flex-shrink: 0; }
.drop-overlay {
  position: absolute; inset: 0; z-index: 20; display: flex; align-items: center; justify-content: center;
  background: color-mix(in srgb, var(--bg) 70%, transparent); backdrop-filter: blur(2px);
  outline: 2px dashed var(--accent); outline-offset: -14px;
}
.drop-card {
  display: flex; flex-direction: column; align-items: center; gap: 6px; padding: 22px 30px; pointer-events: none;
  background: var(--surface); border: 1px solid var(--accent); border-radius: var(--radius); color: var(--accent);
  box-shadow: var(--glow-sm);
}
.drop-card p { margin: 0; color: var(--text); font-size: 14px; }
.drop-card .drop-sub { color: var(--text-muted); font-size: 12px; font-family: var(--font-mono); }
.drop-progress { position: absolute; right: 16px; bottom: 16px; z-index: 15; width: min(460px, calc(100% - 32px)); box-shadow: var(--shadow); }
.sys-btn {
  display: inline-flex; align-items: center; gap: 4px; flex-shrink: 0;
  background: none; border: 1px solid var(--border); border-radius: var(--radius-sm);
  color: var(--text-muted); padding: 3px 7px; cursor: pointer; transition: color 0.15s, border-color 0.15s;
}
.sys-btn:hover { color: var(--accent); border-color: var(--accent); }
.sys-btn.vpn .route-glyph { color: var(--green); filter: drop-shadow(0 0 4px rgba(0, 255, 157, 0.5)); }
.sys-btn.ts .route-glyph { color: var(--accent-2); filter: drop-shadow(0 0 4px rgba(255, 0, 170, 0.5)); }

/* Quick-switch dropdown */
.ws-switcher { position: relative; }
.ws-switch-btn {
  display: inline-flex; align-items: center; gap: 6px;
  background: none;
  border: 1px solid transparent;
  border-radius: var(--radius-sm);
  color: var(--text);
  padding: 3px 8px;
  cursor: pointer;
  transition: all 0.15s;
}
.ws-switch-btn:hover, .ws-switch-btn.open {
  border-color: var(--accent);
  background: var(--accent-dim);
}
.ws-switch-btn .chev { color: var(--accent); transition: transform 0.15s; flex-shrink: 0; }
.ws-switch-btn.open .chev { transform: rotate(180deg); }

.switch-menu {
  position: absolute;
  top: calc(100% + 6px);
  left: 0;
  min-width: 240px;
  max-width: calc(100vw - 24px);
  max-height: 60vh;
  overflow-y: auto;
  background: var(--surface);
  border: 1px solid var(--accent);
  border-radius: var(--radius-sm);
  box-shadow: var(--glow-sm), var(--shadow);
  padding: 4px;
  z-index: 30;
}
.switch-item {
  display: flex; align-items: center; gap: 8px;
  width: 100%;
  padding: 7px 8px;
  border: none;
  background: none;
  border-radius: var(--radius-sm);
  text-align: left;
  color: var(--text);
  cursor: pointer;
  transition: background 0.12s;
}
.switch-item:hover { background: var(--accent-dim); }
.switch-item.current { background: rgba(0, 245, 255, 0.06); }
.switch-dot {
  width: 6px; height: 6px; border-radius: 50%; flex-shrink: 0;
  background: var(--text-muted);
}
.switch-dot.running { background: var(--green); box-shadow: 0 0 6px var(--green); }
.switch-dot.creating, .switch-dot.stopping { background: var(--amber); box-shadow: 0 0 6px var(--amber); }
.switch-dot.error { background: var(--red); box-shadow: 0 0 6px var(--red); }
.switch-boot { color: var(--green); flex-shrink: 0; }
.switch-name {
  font-family: var(--font-mono); font-size: 12px; letter-spacing: 0.5px;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.switch-item.current .switch-name { color: var(--accent); }
.switch-img {
  margin-left: auto;
  font-family: var(--font-mono); font-size: 11px; color: var(--text-muted);
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 50%;
}
.switch-new { border-top: 1px solid var(--border); border-radius: 0; margin-top: 4px; padding-top: 9px; }
.switch-new .switch-name, .switch-plus { color: var(--accent); }
.switch-new:disabled { opacity: 0.45; cursor: not-allowed; }
.switch-new:disabled:hover { background: none; }
.switch-empty {
  font-family: var(--font-mono); font-size: 11px; color: var(--text-muted);
  padding: 8px; text-align: center;
}
.top-actions { margin-left: auto; display: flex; align-items: center; gap: 10px; flex-shrink: 0; }

/* Actions hamburger + its right-aligned dropdown. */
.actions-menu-dd { position: relative; }
.menu-trigger { padding: 5px 8px; }
.menu-trigger:hover, .actions-menu-dd.open .menu-trigger {
  color: var(--accent);
  border-color: var(--accent);
}
.actions-menu {
  position: absolute;
  top: calc(100% + 6px);
  right: 0;
  min-width: 200px;
  background: var(--surface);
  border: 1px solid var(--accent);
  border-radius: var(--radius-sm);
  box-shadow: var(--glow-sm), var(--shadow);
  padding: 4px;
  z-index: 30;
  display: flex;
  flex-direction: column;
}
.menu-item {
  display: flex; align-items: center; gap: 9px;
  width: 100%;
  padding: 9px 10px;
  border: none; background: none;
  border-radius: var(--radius-sm);
  text-align: left;
  color: var(--text-muted);
  font-family: var(--font-mono);
  font-size: 12px; letter-spacing: 0.5px;
  cursor: pointer;
  transition: all 0.12s;
}
.menu-item:hover:not(:disabled) { color: var(--text); background: var(--accent-dim); }
.menu-item:disabled { opacity: 0.5; cursor: default; }
.menu-item svg { flex-shrink: 0; }
.menu-item.active { color: var(--accent-2); }
.menu-item.danger { color: var(--amber); }
.menu-item.danger:hover:not(:disabled) { background: color-mix(in srgb, var(--amber) 16%, transparent); }
.menu-state { margin-left: auto; font-size: 11px; color: var(--text-muted); letter-spacing: 1px; }
.menu-item.active .menu-state { color: var(--accent-2); }

/* Help (?) button — content now lives in the shared docs modal. */
.help-btn { padding: 5px 8px; }
.help-btn:hover { color: var(--accent); border-color: var(--accent); }
.frame-wrap { flex: 1; position: relative; overflow: hidden; min-height: 0; }
.workspace-frame { width: 100%; height: 100%; border: none; display: block; }

/* CRT effect over the stream: fine scanlines + a soft vignette + a faint
   flicker. pointer-events:none keeps the underlying iframe fully interactive. */
.crt-overlay {
  position: absolute;
  inset: 0;
  pointer-events: none;
  /* Clip the rolling ::after band — its translateY would otherwise extend past
     the frame and inflate the page's scrollable height (a growing scrollbar that
     resets each animation loop, very visible in Edge). */
  overflow: hidden;
  z-index: 5;
  background:
    radial-gradient(ellipse at center, transparent 60%, rgba(0, 0, 0, 0.35) 100%),
    repeating-linear-gradient(
      0deg,
      rgba(0, 0, 0, 0.18),
      rgba(0, 0, 0, 0.18) 1px,
      transparent 1px,
      transparent 3px
    );
  mix-blend-mode: multiply;
  animation: crt-flicker 6s steps(60) infinite;
}
/* A second, very subtle moving scanline band for the rolling-CRT feel. */
.crt-overlay::after {
  content: '';
  position: absolute;
  inset: 0;
  background: linear-gradient(rgba(0, 245, 255, 0.04), transparent 40%);
  height: 30%;
  animation: crt-roll 8s linear infinite;
}
@keyframes crt-flicker {
  0%, 100% { opacity: 0.85; }
  48% { opacity: 0.9; }
  50% { opacity: 0.78; }
  52% { opacity: 0.9; }
}
@keyframes crt-roll {
  0% { transform: translateY(-100%); }
  100% { transform: translateY(430%); }
}

/* Shared base for the small top-bar toggle buttons (CRT, fullscreen). */
.bar-btn {
  background: none;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  color: var(--text-muted);
  font-size: 11px;
  font-family: var(--font-mono);
  letter-spacing: 1px;
  padding: 4px 8px;
  cursor: pointer;
  transition: all 0.15s;
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

/* CRT — magenta/retro (distinct from the amber Stop). Outlined off, filled on. */
.crt-btn {
  color: var(--accent-2);
  border-color: rgba(255, 0, 170, 0.45);
}
.crt-btn:hover {
  color: #fff;
  border-color: var(--accent-2);
  box-shadow: 0 0 8px rgba(255, 0, 170, 0.5);
}
.crt-btn.active {
  color: #fff;
  background: var(--accent-2);
  border-color: var(--accent-2);
  box-shadow: 0 0 10px rgba(255, 0, 170, 0.6);
}

/* Fullscreen — green. */
.fs-btn {
  color: var(--green);
  border-color: rgba(0, 255, 157, 0.45);
}
.fs-btn:hover {
  color: #fff;
  border-color: var(--green);
  box-shadow: 0 0 8px rgba(0, 255, 157, 0.5);
}

/* COVE logo centered in the top bar. Absolutely positioned so the back-link,
   switcher, and actions keep their natural left/right flow. */
.brand-center {
  position: absolute;
  left: 50%;
  top: 50%;
  transform: translate(-50%, -50%);
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--accent);
  text-decoration: none;
  opacity: 0.85;
  transition: opacity 0.2s;
}
.brand-center:hover { opacity: 1; }
.brand-center img { width: 20px; height: 20px; }
.brand-center span {
  font-family: var(--font-display);
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 4px;
  text-shadow: var(--glow-sm);
}
/* Hide the centered logo on narrow screens so it can't overlap the controls. */
@media (max-width: 700px) {
  .brand-center { display: none; }
}

/* Phone layout: the top bar is the tightest spot — back-link + switcher + status
   + CRT/FULL/HALT must fit ~360px. Collapse text labels to icons, tighten gaps,
   and let the switcher name (the only flexible item) absorb the remaining width. */
@media (max-width: 560px) {
  .top-bar { gap: 8px; padding-left: max(10px, env(safe-area-inset-left)); padding-right: max(10px, env(safe-area-inset-right)); }
  .back-link { padding: 4px 8px; }
  .back-link .bl-label { display: none; }      /* show just the ← arrow */
  .bar-btn { padding: 6px 8px; }                /* keep a comfortable tap target */
  .top-actions { gap: 6px; }
  /* The RUNNING badge is redundant on the stream (you're connected) and is the
     main thing crowding the actions — drop it so the buttons get their space. */
  .ws-status { display: none; }
  .ws-switch-btn .ws-name { max-width: 32vw; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
}

.overlay-state {
  flex: 1; display: flex; flex-direction: column;
  align-items: center; justify-content: center; gap: 20px;
}
.boot-icon {
  width: 64px; height: 64px;
  animation: bootpulse 1.6s ease-in-out infinite;
}
@keyframes bootpulse {
  0%, 100% { opacity: 0.5; transform: scale(0.96); }
  50%      { opacity: 1;   transform: scale(1.04); }
}

.boot-text {
  font-family: var(--font-mono);
  font-size: 12px;
  letter-spacing: 3px;
  color: var(--accent);
  text-shadow: var(--glow-sm);
}
.boot-sub {
  font-family: var(--font-mono);
  font-size: 12px;
  letter-spacing: 1px;
  color: var(--text-muted);
  margin-top: -8px;
}
.ellipsis::after {
  content: '...';
  animation: dots 1.2s steps(4, end) infinite;
}
@keyframes dots {
  0%   { content: ''; }
  25%  { content: '.'; }
  50%  { content: '..'; }
  75%  { content: '...'; }
  100% { content: ''; }
}

.halt-icon { color: var(--amber); filter: drop-shadow(0 0 10px rgba(255, 176, 0, 0.5)); }
.overlay-state.halted .boot-text { color: var(--amber); }
.overlay-state.moved .halt-icon,
.overlay-state.moved .boot-text { color: var(--accent-2); }
.overlay-state.moved .halt-icon { filter: drop-shadow(0 0 10px rgba(255, 0, 170, 0.5)); }
.overlay-state.moved .boot-sub { max-width: 52ch; line-height: 1.6; text-align: center; }
.overlay-state.moved strong { color: var(--text); font-weight: normal; }
.overlay-state.takeover .halt-icon,
.overlay-state.takeover .boot-text { color: var(--amber); }
.overlay-state.takeover .halt-icon { filter: drop-shadow(0 0 10px rgba(255, 170, 0, 0.45)); }
.overlay-state.error { color: var(--red); }
.foreign-actions { display: flex; gap: 12px; margin-top: 18px; }
.error-text { font-family: var(--font-mono); font-size: 13px; max-width: 70ch; text-align: center; padding: 0 16px; }
.boot-progress { width: min(320px, 70vw); height: 4px; background: var(--surface-2); border-radius: 2px; overflow: hidden; }
.boot-progress-fill { height: 100%; background: var(--accent); box-shadow: 0 0 6px rgba(0, 245, 255, 0.4); transition: width 0.4s ease; }
.boot-hint { font-family: var(--font-mono); font-size: 12px; color: var(--text-muted); max-width: 52ch; text-align: center; }
.auto-stop-warn {
  display: inline-flex; align-items: center; gap: 5px; flex-shrink: 0;
  font-family: var(--font-mono); font-size: 12px; color: var(--amber);
}
.link-btn {
  background: none; border: none; padding: 0; margin-left: 2px;
  color: var(--accent); font: inherit; text-decoration: underline; cursor: pointer;
}
.link-btn:disabled { opacity: 0.5; cursor: wait; }
@media (max-width: 560px) { .auto-stop-warn { display: none; } }
</style>
